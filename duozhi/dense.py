"""
本地向量检索（可选组件，需 GPU 或耐心的 CPU）：用中文向量模型给段落编码，按语义召回候选证据，
补足 BM25 关键词对不上（同一事实不同说法）时的漏召回。

依赖：pip install -r requirements-local.txt（torch + sentence-transformers）
环境变量：
  DUOZHI_EMBED_MODEL    向量模型，默认 BAAI/bge-m3（多语言、长文本，约 2.2GB）
  DUOZHI_EMBED_DEVICE   cuda / cpu，默认有 GPU 用 GPU
  HF_ENDPOINT           国内下载模型可设 https://hf-mirror.com（未设置时自动使用）
段落向量按 (模型, 段落文本) 缓存到 DUOZHI_CACHE_DIR，重复运行不重复编码。
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Dict, List

import numpy as np

from duozhi.corpus import TopicCorpus

MODEL_NAME = os.getenv("DUOZHI_EMBED_MODEL", "BAAI/bge-m3")
CACHE_DIR = Path(os.getenv("DUOZHI_CACHE_DIR", Path(__file__).parent / ".cache"))
PARA_MAX_CHARS = 1200  # 段落编码长度上限（bge-m3 支持 8192 token，截断只为速度）
_MODEL = None


def model():
    global _MODEL
    if _MODEL is None:
        os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
        import torch
        from sentence_transformers import SentenceTransformer

        device = os.getenv("DUOZHI_EMBED_DEVICE") or ("cuda" if torch.cuda.is_available() else "cpu")
        _MODEL = SentenceTransformer(MODEL_NAME, device=device)
        if device == "cuda":
            _MODEL.half()
    return _MODEL


def encode(texts: List[str], batch_size: int = 16) -> np.ndarray:
    return model().encode(texts, batch_size=batch_size, normalize_embeddings=True, show_progress_bar=False)


class DenseIndex:
    def __init__(self, corpus: TopicCorpus):
        self.corpus = corpus
        texts = [f"{p.title}\n{p.text[:PARA_MAX_CHARS]}" for p in corpus.paragraphs]
        h = hashlib.sha256(("\n\x00".join([MODEL_NAME] + texts)).encode("utf-8")).hexdigest()[:24]
        cp = CACHE_DIR / f"embed-{h}.npy"
        if cp.exists():
            self.emb = np.load(cp)
        else:
            # 先编码短段落，批内长度接近，速度快很多；再按原顺序放回
            order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
            emb = encode([texts[i] for i in order])
            self.emb = np.empty_like(emb)
            self.emb[order] = emb
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            np.save(cp, self.emb)

    def rank(self, query: str) -> List[int]:
        scores = self.emb @ encode([query])[0]
        return list(np.argsort(-scores))

    def search_multi(self, queries: List[str], top_k: int = 200) -> List[str]:
        """多个子查询按 RRF 融合，返回 para_id 列表"""
        return rrf([[self.corpus.paragraphs[i].para_id for i in self.rank(q)[: top_k * 2]] for q in queries])[:top_k]


def rrf(rankings: List[List[str]], k: int = 60) -> List[str]:
    score: Dict[str, float] = {}
    for r in rankings:
        for i, pid in enumerate(r):
            score[pid] = score.get(pid, 0.0) + 1.0 / (k + i + 1)
    return sorted(score, key=lambda p: -score[p])
