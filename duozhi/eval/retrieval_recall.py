"""
实验：仅用 BM25 段落检索，标准证据（支撑+冲突）能被召回多少？
衡量 LLM 研判前的"候选池"上限。

用法：python -m duozhi.eval.retrieval_recall duozhi/samples
"""

from __future__ import annotations

import json
import re
import sys

from duozhi.corpus import TopicCorpus, list_topics

KS = [10, 20, 50, 100, 200]


def sub_queries(question: str):
    """把"A 还是 B"型问题拆成整体 + 两侧立场 + 逗号分句"""
    q = question.strip("？? ")
    parts = [q]
    for sep in ["还是", "，", "、", "是否", "能否"]:
        if sep in q:
            parts += [x for x in re.split(sep, q) if len(x) >= 4]
    return list(dict.fromkeys(parts))


def gold_keys(conclusion: dict, ev_by_id: dict):
    keys = set()
    for side in ("supporting_facts", "conflicting_facts"):
        for f in conclusion[side]:
            pid = f.get("para_id") or ev_by_id.get(f["fact_id"], {}).get("para_id")
            keys.add(pid)
    return keys


def main(root: str):
    rows, tot = [], {("q", k): [0, 0] for k in KS} | {("multi", k): [0, 0] for k in KS}
    for tdir in list_topics(root):
        corpus = TopicCorpus.load(tdir)
        ev = {e["fact_id"]: e for e in json.loads((tdir / "evidence_samples.json").read_text(encoding="utf-8"))}
        cls = json.loads((tdir / "conclusions.json").read_text(encoding="utf-8"))
        n_para = len(corpus.paragraphs)
        for c in cls:
            gold = gold_keys(c, ev)
            rank_q = [h.para.para_id for h in corpus.search(c["question"], max(KS))]
            rank_m = [h.para.para_id for h in corpus.search_multi(sub_queries(c["question"]), max(KS), 200)]
            row = {"topic": tdir.name[:12], "qid": c["question_id"], "gold": len(gold), "paras": n_para}
            for k in KS:
                hq = len(gold & set(rank_q[:k]))
                hm = len(gold & set(rank_m[:k]))
                row[f"q@{k}"] = hq
                row[f"m@{k}"] = hm
                tot[("q", k)][0] += hq
                tot[("q", k)][1] += len(gold)
                tot[("multi", k)][0] += hm
                tot[("multi", k)][1] += len(gold)
            rows.append(row)

    print(f"{'专题':<14}{'题':<6}{'段落':>6}{'金标':>5} | " + " ".join(f"m@{k:<4}" for k in KS))
    for r in rows:
        print(
            f"{r['topic']:<14}{r['qid']:<6}{r['paras']:>6}{r['gold']:>5} | " + " ".join(f"{r[f'm@{k}']:<6}" for k in KS)
        )
    print("\n召回率汇总（金标证据段落被检索命中的比例）")
    for mode, label in (("q", "仅问题原文"), ("multi", "问题拆分+RRF融合")):
        print(f"  {label:<14}" + "  ".join(f"@{k}:{tot[(mode, k)][0] / tot[(mode, k)][1]:.0%}" for k in KS))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "duozhi/samples")
