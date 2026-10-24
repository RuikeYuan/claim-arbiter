"""
专题语料加载与段落级检索（替代 BettaFish 原有的联网搜索）

- 读取赛方格式的 raw_documents.json
- 以 para_id 为最小检索单元，段落原文严格按 content[char_start:char_end] 截取，
  保证后续证据 quote 可在原文逐字定位
- 中文用 jieba 分词，英文按单词小写，BM25 打分
"""

from __future__ import annotations

import ast
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import jieba
from rank_bm25 import BM25Okapi

jieba.setLogLevel(logging.WARNING)

_STOP = set(
    "的 了 是 在 和 与 及 或 为 对 将 被 把 也 都 而 并 等 其 该 这 那 有 中 上 下 以 于 之 就 还 又 从 到 由 向 让 给 着 过 吗 呢 吧 啊 "
    "应 应以 为准 还是 是否 哪 哪一 哪方 哪一方 什么 怎么 如何 能否 到底 真的 说法 所称 称 "
    "the a an of to in on and or is are was were be by for with as at from that this it".split()
)
_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9\-\.]*|\d+(?:\.\d+)?|[一-鿿]+")


def tokenize(text: str) -> List[str]:
    out: List[str] = []
    for chunk in _TOKEN_RE.findall(text):
        if re.match(r"[A-Za-z]", chunk):
            w = chunk.lower().strip(".-")
            if w and w not in _STOP:
                out.append(w)
        elif chunk[0].isdigit():
            out.append(chunk)
        else:
            for w in jieba.cut_for_search(chunk):
                if w not in _STOP and len(w) > 1:
                    out.append(w)
    return out


@dataclass
class Paragraph:
    doc_id: str
    para_id: str
    char_start: int
    char_end: int
    text: str
    title: str
    publish_time: str
    source_credibility: Optional[float]
    url: str


@dataclass
class Hit:
    para: Paragraph
    score: float


@dataclass
class TopicCorpus:
    name: str
    docs: Dict[str, dict]
    paragraphs: List[Paragraph]
    _bm25: Optional[BM25Okapi] = field(default=None, repr=False)

    @classmethod
    def load(cls, topic_dir: str | Path, min_chars: int = 8) -> "TopicCorpus":
        topic_dir = Path(topic_dir)
        raw = json.loads((topic_dir / "raw_documents.json").read_text(encoding="utf-8"))
        docs, paras = {}, []
        for d in raw:
            docs[d["doc_id"]] = d
            plist = d["paragraphs"]
            if isinstance(plist, str):
                plist = ast.literal_eval(plist)
            for p in plist:
                text = d["content"][p["char_start"] : p["char_end"]]
                if len(text.strip()) < min_chars:
                    continue
                paras.append(
                    Paragraph(
                        d["doc_id"],
                        p["para_id"],
                        p["char_start"],
                        p["char_end"],
                        text,
                        d.get("title", ""),
                        d.get("publish_time", ""),
                        d.get("source_credibility"),
                        d.get("content_url", ""),
                    )
                )
        c = cls(topic_dir.name, docs, paras)
        c._bm25 = BM25Okapi([tokenize(p.title + " " + p.text) for p in paras])
        return c

    def search(self, query: str, top_k: int = 20) -> List[Hit]:
        scores = self._bm25.get_scores(tokenize(query))
        order = sorted(range(len(scores)), key=lambda i: -scores[i])[:top_k]
        return [Hit(self.paragraphs[i], float(scores[i])) for i in order if scores[i] > 0]

    def search_multi(self, queries: List[str], top_k: int = 50, per_query: int = 50) -> List[Hit]:
        """多个子查询召回后按倒数排名融合（RRF）"""
        fused: Dict[str, float] = {}
        best: Dict[str, Hit] = {}
        for q in queries:
            for rank, h in enumerate(self.search(q, per_query)):
                fused[h.para.para_id] = fused.get(h.para.para_id, 0.0) + 1.0 / (60 + rank)
                best.setdefault(h.para.para_id, h)
        order = sorted(fused, key=lambda k: -fused[k])[:top_k]
        return [Hit(best[k].para, fused[k]) for k in order]

    def get_paragraph(self, para_id: str) -> Optional[Paragraph]:
        for p in self.paragraphs:
            if p.para_id == para_id:
                return p
        return None


def list_topics(root: str | Path) -> List[Path]:
    return sorted(p for p in Path(root).iterdir() if (p / "raw_documents.json").exists())
