"""
按《多智能体可信研判与证据链溯源系统 评分标准》复现客观分（50 分）中可程序化的部分。

已实现：第一阶段精确匹配（doc_id + para_id）下的
  2.2.1 证据条目 P/R/F1（7 分）
  2.4   支撑证据完整性/准确率（12 分）
  2.5   冲突证据完整性/准确率（13 分）
未实现（需大模型判定，预留 semantic_judge 钩子）：第二阶段语义匹配、2.2.2 字段准确率、2.3 结论一致性。

用法：python -m duozhi.scorer <标准答案专题目录> <提交目录>
提交目录内需有 evidence.json、conclusions.json，结构与样例同构。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Set, Tuple

Key = Tuple[str, str]


def _keys(items: Iterable[dict]) -> Set[Key]:
    out = set()
    for it in items:
        pid = it.get("para_id")
        if pid is None and "fact_id" in it:
            pid = it.get("_para_id")
        out.add((it["doc_id"], pid))
    return out


def prf(pred: Set[Key], gold: Set[Key]):
    hit = len(pred & gold)
    p = hit / len(pred) if pred else 0.0
    r = hit / len(gold) if gold else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return p, r, f


def tier(v: float, table: List[Tuple[float, float]]) -> float:
    for th, pts in table:
        if v >= th:
            return pts
    return 0.0


def _resolve_fact_paras(conclusions: List[dict], evidence: List[dict]) -> None:
    """标准答案的 supporting/conflicting_facts 只带 fact_id/doc_id，这里补上 para_id"""
    by_id = {e["fact_id"]: e for e in evidence if "fact_id" in e}
    for q in conclusions:
        for side in ("supporting_facts", "conflicting_facts"):
            for f in q.get(side, []):
                if "para_id" not in f and f.get("fact_id") in by_id:
                    f["para_id"] = by_id[f["fact_id"]]["para_id"]


def score(gold_dir: Path, sub_dir: Path) -> Dict:
    g_ev = json.loads((gold_dir / "evidence_samples.json").read_text(encoding="utf-8"))
    g_cl = json.loads((gold_dir / "conclusions.json").read_text(encoding="utf-8"))
    s_ev = json.loads((sub_dir / "evidence.json").read_text(encoding="utf-8"))
    s_cl = json.loads((sub_dir / "conclusions.json").read_text(encoding="utf-8"))
    _resolve_fact_paras(g_cl, g_ev)
    _resolve_fact_paras(s_cl, s_ev)

    # 2.2.1
    p, r, f = prf(_keys(s_ev), _keys(g_ev))
    ev_pts = 7 if (f >= 0.85 and p >= 0.8 and r >= 0.8) else tier(f, [(0.75, 5), (0.65, 3)])

    # 2.4 / 2.5：逐题计算，按标准答案规模加权
    sub_by_q = {q["question_id"]: q for q in s_cl}
    agg = {}
    for side in ("supporting_facts", "conflicting_facts"):
        wp = wr = wsum = 0.0
        per_q = []
        for gq in g_cl:
            gold = _keys(gq.get(side, []))
            pred = _keys(sub_by_q.get(gq["question_id"], {}).get(side, []))
            qp, qr, _ = prf(pred, gold)
            w = len(gold)
            wp += qp * w; wr += qr * w; wsum += w
            per_q.append({"question_id": gq["question_id"], "P": round(qp, 3), "R": round(qr, 3),
                          "pred": len(pred), "gold": len(gold)})
        agg[side] = {"P": wp / wsum if wsum else 0, "R": wr / wsum if wsum else 0, "per_question": per_q}

    sup, conf = agg["supporting_facts"], agg["conflicting_facts"]
    sup_pts = tier(sup["R"], [(0.85, 6), (0.70, 4), (0.55, 2)]) + tier(sup["P"], [(0.90, 6), (0.80, 4), (0.70, 2)])
    conf_pts = tier(conf["R"], [(0.80, 7), (0.65, 5), (0.50, 3)]) + tier(conf["P"], [(0.85, 6), (0.70, 4), (0.55, 2)])

    return {
        "evidence": {"P": round(p, 3), "R": round(r, 3), "F1": round(f, 3), "points_of_7": ev_pts},
        "supporting": {"P": round(sup["P"], 3), "R": round(sup["R"], 3), "points_of_12": sup_pts,
                       "per_question": sup["per_question"]},
        "conflicting": {"P": round(conf["P"], 3), "R": round(conf["R"], 3), "points_of_13": conf_pts,
                        "per_question": conf["per_question"]},
        "exact_match_points_of_32": ev_pts + sup_pts + conf_pts,
        "note": "仅第一阶段精确匹配；字段准确率(3)、结论一致性(15)需接入大模型评判",
    }


if __name__ == "__main__":
    print(json.dumps(score(Path(sys.argv[1]), Path(sys.argv[2])), ensure_ascii=False, indent=2))
