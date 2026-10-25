"""
实验：本地向量检索 / 向量 + BM25 混合检索能召回多少标准证据（不调用大模型，与 retrieval_recall 的 BM25 结果对照）

用法：python -m duozhi.eval.dense_recall <样例集目录> [运行输出目录]
给出运行输出目录时，额外用该次运行问题解析得到的各"说法"作为查询（与流水线初筛时的信息一致）。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from duozhi.corpus import TopicCorpus, list_topics
from duozhi.dense import DenseIndex, rrf
from duozhi.eval.retrieval_recall import KS, gold_keys, sub_queries


def main(root: str, run_dir: str | None = None):
    modes = ("bm25", "dense", "hybrid")
    tot = {(m, k): [0, 0] for m in modes for k in KS}
    print(f"{'专题':<14}{'题':<6}{'段落':>6}{'金标':>5} | " + " ".join(f"{m}@200" for m in modes))
    for tdir in list_topics(root):
        corpus = TopicCorpus.load(tdir)
        t0 = time.time()
        index = DenseIndex(corpus)
        secs = time.time() - t0
        ev = {e["fact_id"]: e for e in json.loads((tdir / "evidence_samples.json").read_text(encoding="utf-8"))}
        claims = {}
        if run_dir and (Path(run_dir) / tdir.name / "trace.json").exists():
            tr = json.loads((Path(run_dir) / tdir.name / "trace.json").read_text(encoding="utf-8"))
            claims = {q["question_id"]: [c["text"] for c in q.get("claims", [])] for q in tr.get("parse", [])}
        for c in json.loads((tdir / "conclusions.json").read_text(encoding="utf-8")):
            gold = gold_keys(c, ev)
            qs = list(dict.fromkeys(sub_queries(c["question"]) + claims.get(c["question_id"], [])))
            rk = {
                "bm25": [h.para.para_id for h in corpus.search_multi(qs, max(KS), 200)],
                "dense": index.search_multi(qs, max(KS)),
            }
            rk["hybrid"] = rrf([rk["bm25"], rk["dense"]])
            for m in modes:
                for k in KS:
                    tot[(m, k)][0] += len(gold & set(rk[m][:k]))
                    tot[(m, k)][1] += len(gold)
            print(
                f"{tdir.name[:12]:<14}{c['question_id']:<6}{len(corpus.paragraphs):>6}{len(gold):>5} | "
                + " ".join(f"{len(gold & set(rk[m][:200])):<10}" for m in modes)
            )
        print(f"    （{tdir.name[:12]} 段落编码 {secs:.0f}s）")
    print("\n召回率汇总（金标证据段落进入前 K 的比例）")
    for m, label in (("bm25", "BM25"), ("dense", "向量"), ("hybrid", "向量+BM25 融合")):
        print(f"  {label:<14}" + "  ".join(f"@{k}:{tot[(m, k)][0] / tot[(m, k)][1]:.0%}" for k in KS))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
