"""
按《多智能体可信研判与证据链溯源系统 评分标准》复现客观分（50 分）中可程序化的部分。

匹配：第一阶段精确匹配 doc_id + para_id；judge 不为 None 时，剩余条目再交大模型做第二阶段语义判定（一对一）。
已实现的评分项与汇总口径（团队提分方案所记官方口径："证据 F1 和冲突按全量计数，支撑逐条结论计算后按标准规模加权"）：
  2.2.1 证据条目 P/R/F1（7 分）：全专题全量计数
  2.4   支撑证据完整性/准确率（12 分）：逐题（逐条结论）算 P/R，再按该题标准证据规模加权
  2.5   冲突证据完整性/准确率（13 分）：全量计数，跨该专题所有题 P = Σ命中/Σ提交，R = Σ命中/Σ标准。
        旧口径（逐题 P/R × 该题标准条数加权）放在返回值 conflicting_weighted_legacy 里便于对比：
        旧口径下标准冲突为 0 条的题权重为 0，该题多交的冲突证据不进精确率分母，精确率虚高。
未实现（需大模型判定）：2.2.2 字段准确率、2.3 结论一致性。

计数口径（官方按条目还是按段计数，待向赛方确认）。标准答案里同一段落会以多个 fact_id 重复列出，两种口径都报，见返回值 counting：
  by_para （默认，用于得分）：按 (doc_id, para_id) 去重后计数，一段只算一条。
  by_entry：按条目计数，不去重。
    召回：每个标准条目单独算，其 (doc_id, para_id) 被命中即召回一条；分母 = 标准条目数。
    精确率：每个提交条目单独算，其 (doc_id, para_id) 被命中即算正确一条；分母 = 提交条目数
            （同一段重复提交会同时进分子和分母）。
  两种口径共用同一次按段的两阶段匹配，只是计数方式不同；支撑侧加权的"标准规模"随口径取该题标准段数 / 标准条目数。

用法：python -m duozhi.eval.scorer <标准答案专题目录> <提交目录> [--semantic]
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


# 一组计数：(提交侧命中数, 提交数, 标准侧命中数, 标准数)
Counts = Tuple[int, int, int, int]
MODES = ("by_para", "by_entry")


def _mkey(it: dict) -> Key:
    """与 _match 相同的条目键"""
    return (it["doc_id"], it.get("para_id"))


def _tally(pred: List[dict], gold: List[dict], hit_p: Set[Key], hit_g: Set[Key]) -> Dict[str, Counts]:
    """单题单侧在两种口径下的计数；by_para 与旧实现逐题计数完全相同"""
    return {
        "by_para": (len(hit_p), len(_keys(pred)), len(hit_g), len(_keys(gold))),
        "by_entry": (
            sum(_mkey(x) in hit_p for x in pred),
            len(pred),
            sum(_mkey(x) in hit_g for x in gold),
            len(gold),
        ),
    }


def _sum4(rows: List[Counts]) -> Counts:
    return tuple(sum(c) for c in zip(*rows, strict=True)) or (0, 0, 0, 0)


def _weighted(rows: List[Counts]) -> Tuple[float, float]:
    """逐题 P/R，按各题标准数加权（标准为 0 条的题权重为 0）"""
    wp = wr = wsum = 0.0
    for hp, n_pred, hg, n_gold in rows:
        qp, qr, _ = _prf_counts(hp, n_pred, hg, n_gold)
        wp += qp * n_gold
        wr += qr * n_gold
        wsum += n_gold
    return (wp / wsum, wr / wsum) if wsum else (0.0, 0.0)


def _pooled(rows: List[Counts]) -> Tuple[float, float]:
    """全量计数：Σ命中/Σ提交、Σ命中/Σ标准"""
    p, r, _ = _prf_counts(*_sum4(rows))
    return p, r


def _ev_points(p: float, r: float, f: float) -> float:
    return 7 if (f >= 0.85 and p >= 0.8 and r >= 0.8) else tier(f, [(0.75, 5), (0.65, 3)])


def _sup_points(p: float, r: float) -> float:
    return tier(r, [(0.85, 6), (0.70, 4), (0.55, 2)]) + tier(p, [(0.90, 6), (0.80, 4), (0.70, 2)])


def _conf_points(p: float, r: float) -> float:
    return tier(r, [(0.80, 7), (0.65, 5), (0.50, 3)]) + tier(p, [(0.85, 6), (0.70, 4), (0.55, 2)])


def _r3(d: Dict) -> Dict:
    return {k: round(v, 3) if isinstance(v, float) else v for k, v in d.items()}


def score(gold_dir: Path, sub_dir: Path, judge=None) -> Dict:
    """对一个专题打客观分。judge=None 时只做精确匹配（零 API）。

    返回值（P/R 均保留 3 位小数；得分一律按 by_para 口径、用未取整的值分档）：
      evidence      {P, R, F1, points_of_7}                 2.2.1，全量计数
      supporting    {P, R, points_of_12, per_question}      2.4，逐题加权
      conflicting   {P, R, points_of_13, per_question, counts}
                    2.5，全量计数；counts = {hit_pred, pred, hit_gold, gold} 为跨题合计（按段去重）
      conflicting_weighted_legacy {P, R, points_of_13}      2.5 旧口径（逐题 P/R × 标准条数加权），仅供对比
      counting      {by_para: {...}, by_entry: {...}}       两种计数口径（官方口径待向赛方确认），
                    各含 evidence{P,R,F1,points_of_7}、supporting{P,R,points_of_12}、conflicting{P,R,points_of_13}
      exact_match_points_of_32  = evidence + supporting + conflicting 三项得分
      matching / note
    per_question 明细为按段去重口径：{question_id, P, R, pred, gold, hit}。
    只按标准答案里的题目逐题匹配；提交中标准没有的 question_id 不计入。
    """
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
    ev_counts = {
        "by_para": (len(hit_p_all & set(s_all)), len(s_all), len(hit_g_all & set(g_all)), len(g_all)),
        "by_entry": (
            sum(_mkey(e) in hit_p_all for e in s_ev),
            len(s_ev),
            sum(_mkey(e) in hit_g_all for e in g_ev),
            len(g_ev),
        ),
    }

    # 2.4 / 2.5：逐题匹配（每题每侧只匹配一次，两种口径、新旧汇总共用同一匹配结果）
    sub_by_q = {q["question_id"]: q for q in s_cl}
    rows = {side: {m: [] for m in MODES} for side in ("supporting_facts", "conflicting_facts")}
    per_q = {side: [] for side in rows}
    for side in rows:
        for gq in g_cl:
            gold = gq.get(side, [])
            pred = sub_by_q.get(gq["question_id"], {}).get(side, [])
            hp, hg = _match(pred, gold, judge, texts)
            t = _tally(pred, gold, hp, hg)
            for m in MODES:
                rows[side][m].append(t[m])
            n_hit_p, n_pred, n_hit_g, n_gold = t["by_para"]
            qp, qr, _ = _prf_counts(n_hit_p, n_pred, n_hit_g, n_gold)
            per_q[side].append(
                {
                    "question_id": gq["question_id"],
                    "P": round(qp, 3),
                    "R": round(qr, 3),
                    "pred": n_pred,
                    "gold": n_gold,
                    "hit": n_hit_g,
                }
            )

    # 汇总：证据、冲突全量计数；支撑逐题加权（未取整，用于分档）
    raw = {}
    for m in MODES:
        p, r, f = _prf_counts(*ev_counts[m])
        sp, sr = _weighted(rows["supporting_facts"][m])
        cp, cr = _pooled(rows["conflicting_facts"][m])
        raw[m] = {
            "evidence": {"P": p, "R": r, "F1": f, "points_of_7": _ev_points(p, r, f)},
            "supporting": {"P": sp, "R": sr, "points_of_12": _sup_points(sp, sr)},
            "conflicting": {"P": cp, "R": cr, "points_of_13": _conf_points(cp, cr)},
        }
    top = raw["by_para"]
    lp, lr = _weighted(rows["conflicting_facts"]["by_para"])
    c_hp, c_pred, c_hg, c_gold = _sum4(rows["conflicting_facts"]["by_para"])
    ev_pts = top["evidence"]["points_of_7"]
    sup_pts = top["supporting"]["points_of_12"]
    conf_pts = top["conflicting"]["points_of_13"]

    return {
        "evidence": _r3(top["evidence"]),
        "supporting": {**_r3(top["supporting"]), "per_question": per_q["supporting_facts"]},
        "conflicting": {
            **_r3(top["conflicting"]),
            "per_question": per_q["conflicting_facts"],
            "counts": {"hit_pred": c_hp, "pred": c_pred, "hit_gold": c_hg, "gold": c_gold},
        },
        "conflicting_weighted_legacy": {"P": round(lp, 3), "R": round(lr, 3), "points_of_13": _conf_points(lp, lr)},
        "counting": {m: {k: _r3(v) for k, v in raw[m].items()} for m in MODES},
        "exact_match_points_of_32": ev_pts + sup_pts + conf_pts,
        "matching": "精确+语义" if judge is not None else "仅精确",
        "note": "字段准确率(3)、结论一致性(15)未计入；冲突为全量计数（旧逐题加权见 conflicting_weighted_legacy）；"
        "得分按段去重计数，按条目计数见 counting.by_entry，官方口径待向赛方确认",
    }


if __name__ == "__main__":
    use_sem = "--semantic" in sys.argv
    args = [a for a in sys.argv[1:] if a != "--semantic"]
    judge = None
    if use_sem:
        from duozhi.llm import get_llm

        judge = get_llm("judge")
    print(json.dumps(score(Path(args[0]), Path(args[1]), judge), ensure_ascii=False, indent=2))
