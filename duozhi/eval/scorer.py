"""
按《多智能体可信研判与证据链溯源系统 评分标准》复现客观分（50 分）中可程序化的部分。

已实现：第一阶段精确匹配（doc_id + para_id）下的
  2.2.1 证据条目 P/R/F1（7 分）
  2.4   支撑证据完整性/准确率（12 分）
  2.5   冲突证据完整性/准确率（13 分）
未实现（需大模型判定，预留 semantic_judge 钩子）：第二阶段语义匹配、2.2.2 字段准确率、2.3 结论一致性。

用法：python -m duozhi.eval.scorer <标准答案专题目录> <提交目录>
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


SEMANTIC_JUDGE = """你是评测程序中的"同一事实判定器"。给你两组证据：S（选手提交）与 G（标准答案）。
判定哪些 (S, G) 陈述的是**同一事实**：必须主体、时点、数值、统计口径四项一致才算同一事实；同一事件的不同方面、不同口径的数字、不同时点的通报都不算。
一条 S 最多匹配一条 G，一条 G 最多匹配一条 S。没有匹配时输出空列表。
输出 {"pairs":[[S编号, G编号], ...]}"""


def _text(item: dict, by_key: Dict[Key, dict]) -> str:
    src = by_key.get((item["doc_id"], item.get("para_id")), item)
    des = src.get("fact_des") or item.get("fact_des") or ""
    quote = (src.get("quote") or item.get("quote") or "")[:300]
    return f"{des}｜原文：{quote}"


def _match(pred: List[dict], gold: List[dict], judge, texts: Dict[Key, dict], chunk: int = 30):
    """两阶段匹配：精确匹配 doc_id+para_id，剩余交由大模型做语义判定（一对一）。返回 (命中的提交键, 命中的标准键)"""
    pk = {(x["doc_id"], x.get("para_id")): x for x in pred}
    gk = {(x["doc_id"], x.get("para_id")): x for x in gold}
    hit_p = set(pk) & set(gk)
    hit_g = set(hit_p)
    if judge is None:
        return hit_p, hit_g
    rest_g = [k for k in gk if k not in hit_g]
    rest_p = [k for k in pk if k not in hit_p]
    for i in range(0, len(rest_p), chunk):
        cand_g = [k for k in rest_g if k not in hit_g]
        part = rest_p[i : i + chunk]
        if not cand_g or not part:
            break
        user = (
            "===S===\n"
            + "\n".join(f"S{j}: {_text(pk[k], texts)}" for j, k in enumerate(part))
            + "\n\n===G===\n"
            + "\n".join(f"G{j}: {_text(gk[k], texts)}" for j, k in enumerate(cand_g))
        )
        try:
            pairs = judge.json("semjudge", SEMANTIC_JUDGE, user).get("pairs", [])
        except Exception:  # noqa: BLE001
            pairs = []
        for pr in pairs:
            try:
                si = int(str(pr[0]).lstrip("Ss"))
                gi = int(str(pr[1]).lstrip("Gg"))
            except (ValueError, IndexError, TypeError):
                continue
            if 0 <= si < len(part) and 0 <= gi < len(cand_g) and part[si] not in hit_p and cand_g[gi] not in hit_g:
                hit_p.add(part[si])
                hit_g.add(cand_g[gi])
    return hit_p, hit_g


def _prf_counts(n_hit_p, n_pred, n_hit_g, n_gold):
    p = n_hit_p / n_pred if n_pred else 0.0
    r = n_hit_g / n_gold if n_gold else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return p, r, f


def score(gold_dir: Path, sub_dir: Path, judge=None) -> Dict:
    g_ev = json.loads((gold_dir / "evidence_samples.json").read_text(encoding="utf-8"))
    g_cl = json.loads((gold_dir / "conclusions.json").read_text(encoding="utf-8"))
    s_ev = json.loads((sub_dir / "evidence.json").read_text(encoding="utf-8"))
    s_cl = json.loads((sub_dir / "conclusions.json").read_text(encoding="utf-8"))
    _resolve_fact_paras(g_cl, g_ev)
    _resolve_fact_paras(s_cl, s_ev)
    texts = {(e["doc_id"], e.get("para_id")): e for e in g_ev + s_ev}

    # 2.2.1：按题分桶做两阶段匹配（标准证据按其所属结论归题），再在全专题去重统计
    g_q = {}
    for gq in g_cl:
        for side in ("supporting_facts", "conflicting_facts"):
            for fct in gq.get(side, []):
                g_q.setdefault(gq["question_id"], {})[(fct["doc_id"], fct.get("para_id"))] = fct
    g_all = {(e["doc_id"], e.get("para_id")): e for e in g_ev}
    s_all = {(e["doc_id"], e.get("para_id")): e for e in s_ev}
    hit_p_all, hit_g_all = set(_keys(s_ev)) & set(g_all), set(_keys(s_ev)) & set(g_all)
    if judge is not None:
        for qid, gd in g_q.items():
            sp = [e for e in s_ev if e.get("question_id") == qid] or s_ev
            hp, hg = _match(sp, [g_all.get(k, v) for k, v in gd.items()], judge, texts)
            hit_p_all |= hp
            hit_g_all |= hg
    p, r, f = _prf_counts(len(hit_p_all & set(s_all)), len(s_all), len(hit_g_all & set(g_all)), len(g_all))
    ev_pts = 7 if (f >= 0.85 and p >= 0.8 and r >= 0.8) else tier(f, [(0.75, 5), (0.65, 3)])

    # 2.4 / 2.5：逐题计算，按标准答案规模加权
    sub_by_q = {q["question_id"]: q for q in s_cl}
    agg = {}
    for side in ("supporting_facts", "conflicting_facts"):
        wp = wr = wsum = 0.0
        per_q = []
        for gq in g_cl:
            gold = gq.get(side, [])
            pred = sub_by_q.get(gq["question_id"], {}).get(side, [])
            hp, hg = _match(pred, gold, judge, texts)
            n_pred, n_gold = len(_keys(pred)), len(_keys(gold))
            qp, qr, _ = _prf_counts(len(hp), n_pred, len(hg), n_gold)
            w = n_gold
            wp += qp * w
            wr += qr * w
            wsum += w
            per_q.append(
                {
                    "question_id": gq["question_id"],
                    "P": round(qp, 3),
                    "R": round(qr, 3),
                    "pred": n_pred,
                    "gold": n_gold,
                    "hit": len(hg),
                }
            )
        agg[side] = {"P": wp / wsum if wsum else 0, "R": wr / wsum if wsum else 0, "per_question": per_q}

    sup, conf = agg["supporting_facts"], agg["conflicting_facts"]
    sup_pts = tier(sup["R"], [(0.85, 6), (0.70, 4), (0.55, 2)]) + tier(sup["P"], [(0.90, 6), (0.80, 4), (0.70, 2)])
    conf_pts = tier(conf["R"], [(0.80, 7), (0.65, 5), (0.50, 3)]) + tier(conf["P"], [(0.85, 6), (0.70, 4), (0.55, 2)])

    return {
        "evidence": {"P": round(p, 3), "R": round(r, 3), "F1": round(f, 3), "points_of_7": ev_pts},
        "supporting": {
            "P": round(sup["P"], 3),
            "R": round(sup["R"], 3),
            "points_of_12": sup_pts,
            "per_question": sup["per_question"],
        },
        "conflicting": {
            "P": round(conf["P"], 3),
            "R": round(conf["R"], 3),
            "points_of_13": conf_pts,
            "per_question": conf["per_question"],
        },
        "exact_match_points_of_32": ev_pts + sup_pts + conf_pts,
        "matching": "精确+语义" if judge is not None else "仅精确",
        "note": "字段准确率(3)、结论一致性(15)未计入",
    }


if __name__ == "__main__":
    use_sem = "--semantic" in sys.argv
    args = [a for a in sys.argv[1:] if a != "--semantic"]
    judge = None
    if use_sem:
        from duozhi.llm import get_llm

        judge = get_llm("judge")
    print(json.dumps(score(Path(args[0]), Path(args[1]), judge), ensure_ascii=False, indent=2))
