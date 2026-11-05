"""
不依赖大模型的确定性模块：同源检测、来源等级权重、置信度公式、结论数字回查。
全部可由评委按公式复算。
"""

from __future__ import annotations

import os
import re
from typing import Dict, Iterable, List, Set

# ---------- 同源检测：字符 5-gram Jaccard，超过阈值并查集合并 ----------


def _shingles(text: str, n: int = 5) -> Set[str]:
    t = re.sub(r"\s+|\[\d+\]", "", text)
    return {t[i : i + n] for i in range(max(1, len(t) - n + 1))}


def same_source_clusters(paras: Dict[str, str], threshold: float = 0.45) -> Dict[str, str]:
    """返回 para_id -> cluster_id。转载通稿的段落文本高度重合，归为同一独立来源。
    每个段落只和各簇的代表段落（簇内第一段）比较，不做传递合并：
    旧版并查集会因"A 转载了 B 的一部分、C 又转载了 A 的另一部分"把不同事实串成一大簇
    （如刘翔专题体育局通报的各段与刘翔自述被并成一簇），导致每簇只留一条时丢掉独立事实。"""
    reps: List[tuple] = []  # (cluster_id, shingles)
    out = {}
    for pid, text in paras.items():
        sa = _shingles(text)
        best, best_sim = None, 0.0
        for cid, sb in reps:
            small = min(len(sa), len(sb)) or 1
            sim = len(sa & sb) / small  # 以较短者为分母，捕捉"节选转载"
            if sim >= threshold and sim > best_sim:
                best, best_sim = cid, sim
        if best is None:
            best = f"S{len(reps) + 1}"
            reps.append((best, sa))
        out[pid] = best
    return out


# ---------- 来源等级 ----------

LEVEL_WEIGHT = {
    "官方程序记录": 1.0,
    "官方表态": 0.9,
    "权威媒体": 0.8,
    "主流媒体": 0.65,
    "当事人自述": 0.55,
    "匿名信源": 0.4,
    "自媒体转述": 0.3,
}
STRENGTH_WEIGHT = {"full": 1.0, "partial": 0.6}


def evidence_confidence(source_credibility: float | None, source_level: str, strength: str) -> Dict:
    """单条证据置信度 = 0.4×信源可信度 + 0.4×来源等级权重 + 0.2×陈述完整度"""
    try:  # 语料里偶尔把信源可信度写成字符串（"0.9"），统一转成数值
        c = float(source_credibility) if source_credibility not in (None, "") else 0.5
    except (TypeError, ValueError):
        c = 0.5
    lw = LEVEL_WEIGHT.get(source_level, 0.5)
    sw = STRENGTH_WEIGHT.get(strength, 0.6)
    score = 0.4 * c + 0.4 * lw + 0.2 * sw
    return {
        "score": round(score, 3),
        "tier": tier(score),
        "formula": "0.4×source_credibility + 0.4×level_weight + 0.2×strength_weight",
        "terms": {
            "source_credibility": c,
            "level_weight": lw,
            "source_level": source_level,
            "strength_weight": sw,
            "strength": strength,
        },
        "calc": f"0.4×{c} + 0.4×{lw} + 0.2×{sw} = {score:.3f}",
    }


RISK_FACTOR = {"high": 0.6, "medium": 0.85, "low": 0.95}
W = {"S_src": 0.35, "S_indep": 0.25, "S_consist": 0.20, "S_chain": 0.20}
# 存在未消解冲突组（并列/不可判定）时结论整体打折，避免未定论题因支撑证据多而进入高档（qzp-v28 第 8 节）；
# DUOZHI_CONF_UNRESOLVED_CAP=0 关闭
UNRESOLVED_FACTOR = 0.85 if os.getenv("DUOZHI_CONF_UNRESOLVED_CAP", "1") != "0" else 1.0
# 结论"高"档分数线 0.85（证据自身的分档仍按 tier() 的 0.8）：本地样例集 7 轮 126 个题次按现行代码逐条重算，C 在
# 0.80–0.85 的结论只对 4/7（0.70–0.80 段为 23/27），≥0.85 且独立来源 ≥2 的为 36/38（0.80 线下为 40/45）；
# 留一专题交叉验证（分数线只用其余专题选）合计 37/39。见 tools/conf_offline_eval.py。DUOZHI_CONF_HIGH_THRESHOLD 可调
HIGH_THRESHOLD = float(os.getenv("DUOZHI_CONF_HIGH_THRESHOLD", "0.85"))
# "高"档另需至少 2 个独立来源：S_consist、S_chain 在没有并列时几乎恒为 1，单条"官方程序记录"证据即可算到 0.875；
# 与因果"强"档的独立来源要求一致。审校高风险（×0.6）已使 C ≤ 0.6，不必另设条件。DUOZHI_CONF_HIGH_MIN_INDEP=0 关闭
HIGH_MIN_INDEP = int(os.getenv("DUOZHI_CONF_HIGH_MIN_INDEP", "2"))
TIER_RULE = f"高：C ≥ {HIGH_THRESHOLD:g} 且独立来源 ≥ {HIGH_MIN_INDEP}（来源不足时降为中）；中：0.5–{HIGH_THRESHOLD:g}；低：< 0.5"


def unresolved_groups(decisions: List[Dict]) -> int:
    """未消解冲突口径组数：裁决为并列（两个及以上说法并列、不可判定）的口径组个数，组内并列几个说法都只算一组"""
    return sum(1 for d in decisions if len(d.get("parallel") or []) > 1)


def chain_coverage(decisions: List[Dict], support: List[Dict]) -> tuple:
    """推理链：环节 = 各口径组的中间结论 + 最终结论。某口径组有支撑证据主张（asserts/context）其采信或并列说法、
    或否定（refutes）其被排除说法，该环节记为有证据；否定采信说法的证据不算。返回 (环节总数, 有证据的环节数)"""
    with_ev = 0
    for d in decisions:
        kept = set(d.get("adopted") or []) | set(d.get("parallel") or [])
        rejected = {r.get("claim_id") for r in d.get("rejected") or [] if isinstance(r, dict)}
        if any(
            (lk.get("claim_id") in kept and lk.get("relation") in ("asserts", "context"))
            or (lk.get("claim_id") in rejected and lk.get("relation") == "refutes")
            for e in support
            for lk in e.get("links") or []
        ):
            with_ev += 1
    return len(decisions) + 1, with_ev + (1 if support else 0)


def claim_confidence(
    support: List[Dict],
    conflict_unresolved: int,
    chain_steps: int,
    chain_steps_with_evidence: int,
    review: Dict | None = None,
) -> Dict:
    """
    结论置信度 C = B × R × U
      B（证据基础分）= 0.35×S_src + 0.25×S_indep + 0.20×S_consist + 0.20×S_chain
        S_src     信源可信度：支撑证据置信度最高的 5 条取均值
        S_indep   证据数量：1 - 0.5^n，n 为支撑证据的独立来源（同源簇）数
        S_consist 一致性：1 / (1 + 未消解冲突口径组数)，口径组数见 unresolved_groups
        S_chain   推理链完整度：有证据支撑的推理环节 / 推理环节总数，见 chain_coverage
      R（审校风险系数）= 审校员指出的每项风险相乘：高风险 ×0.6，中风险 ×0.85，低风险 ×0.95；无风险为 1
      U（未消解冲突系数）= 有未消解冲突口径组时 0.85，否则 1
    分档见 claim_tier：高 ≥0.85 且独立来源 ≥2，中 0.5–0.85，低 <0.5。
    """
    if not support:
        return {"score": 0.0, "tier": "低", "formula": "无支撑证据", "terms": {}, "calc": "0"}
    top = sorted((e["confidence"]["score"] for e in support), reverse=True)[:5]
    s_src = sum(top) / len(top)
    n_indep = len({e["cluster"] for e in support})
    s_indep = 1 - 0.5**n_indep
    s_cons = 1 / (1 + conflict_unresolved)
    s_chain = chain_steps_with_evidence / chain_steps if chain_steps else 0.0
    base = W["S_src"] * s_src + W["S_indep"] * s_indep + W["S_consist"] * s_cons + W["S_chain"] * s_chain
    risks = [r for r in (review or {}).get("risks", []) if isinstance(r, dict)]
    r_factor = 1.0
    for r in risks:
        r_factor *= RISK_FACTOR.get(r.get("severity"), 0.85)
    u_factor = UNRESOLVED_FACTOR if conflict_unresolved > 0 else 1.0
    score = base * r_factor * u_factor
    t, capped = claim_tier(round(score, 3), n_indep)
    return {
        "score": round(score, 3),
        "tier": t,
        "tier_rule": TIER_RULE,
        "formula": "C = (0.35×S_src + 0.25×S_indep + 0.20×S_consist + 0.20×S_chain) × R × U",
        "terms": {
            "S_src": round(s_src, 3),
            "S_indep": round(s_indep, 3),
            "n_independent_sources": n_indep,
            "S_consist": round(s_cons, 3),
            "unresolved_conflict_groups": conflict_unresolved,
            "S_chain": round(s_chain, 3),
            "chain_steps": chain_steps,
            "chain_steps_with_evidence": chain_steps_with_evidence,
            "B": round(base, 3),
            "R": round(r_factor, 3),
            "U": round(u_factor, 3),
            "risks": [{k: r.get(k) for k in ("code", "severity", "why")} for r in risks],
            **({"tier_capped": capped} if capped else {}),
        },
        "calc": (
            f"(0.35×{s_src:.3f} + 0.25×{s_indep:.3f} + 0.20×{s_cons:.3f} + 0.20×{s_chain:.3f}) × {r_factor:.3f} × {u_factor:.3f}"
            f" = {base:.3f} × {r_factor:.3f} × {u_factor:.3f} = {score:.3f}"
        ),
    }


# ---------- 结论置信度 v2（DUOZHI_CONF_V2=1 开启，默认 0 = 上面的现行公式，行为不变） ----------
# 说明见 docs/dev/置信度v2说明.md。所有函数都按参数计算，不读环境变量，便于单测与离线复算。

# 反方证据按被排除说法的消解类型折算：时效性更新、来源优先级排除的旧说法对结论威胁小，语义可信度、其他类排除的威胁大；
# 否定采信/并列说法的证据按 1.0
OPP_LAMBDA = {"Most_Recent": 0.3, "Source_Priority": 0.5, "Majority_Vote": 0.7, "Credibility": 0.8, "Other": 1.0}
R_FLOOR_V2 = 0.5  # 审校系数下限
V2_PARTS = ("pool", "directness", "consist", "chain", "risk")  # v2 的五项改动，见 claim_confidence_v2


def conf_v2_enabled() -> bool:
    """调用时读取开关（不在导入时固定），DUOZHI_CONF_V2 默认 "0"""
    return os.getenv("DUOZHI_CONF_V2", "0") != "0"


def evidence_score_v2(e: Dict, directness: str | None) -> float:
    """v2 证据分：陈述完整度按证据挑选员的 directness 重算（direct→full，inferred→partial），没有 directness 时用原 strength"""
    strength = {"direct": "full", "inferred": "partial"}.get(directness or "", e.get("strength", ""))
    return evidence_confidence(e.get("source_credibility"), e.get("source_level", ""), strength)["score"]


def support_pool_v2(candidates: List[Dict], selector_items: List[Dict] | None, submitted: List[Dict]) -> List[Dict]:
    """v2 支撑池：本题候选中证据挑选员标为 support/both 的全部证据（截断前），与交卷支撑条数上限无关；
    没有挑选员判定（或挑选员未判出任何支撑）时退回交卷的支撑列表"""
    labels = {it.get("para_id"): it.get("label") for it in selector_items or [] if isinstance(it, dict)}
    pool = [e for e in candidates if labels.get(e["para_id"]) in ("support", "both")]
    return pool or list(submitted)


def _cluster_of(e: Dict) -> str:
    """同源簇编号；没有聚类结果的证据自成一簇"""
    return e.get("cluster") or e["para_id"]


def _cluster_best(evs: List[Dict], scores: Dict[str, float]) -> Dict[str, Dict]:
    """每个同源簇取分数最高的一条：cluster -> {para_id, score}（同分取先出现的）"""
    best: Dict[str, Dict] = {}
    for e in evs:
        s, cl = scores[e["para_id"]], _cluster_of(e)
        if cl not in best or s > best[cl]["score"]:
            best[cl] = {"para_id": e["para_id"], "score": s}
    return best


def opposition_v2(candidates: List[Dict], pool_ids: Set[str], decisions: List[Dict]) -> List[tuple]:
    """反方证据：不在支撑池中、主张（asserts）某个被排除说法或否定（refutes）某个采信/并列说法的候选。
    返回 [(证据, 消解类型, λ)]，一条证据命中多个类型时取 λ 最大的类型"""
    kept: Set[str] = set()
    rej_type: Dict[str, str] = {}
    for d in decisions:
        kept |= set(d.get("adopted") or []) | set(d.get("parallel") or [])
    for d in decisions:
        for r in d.get("rejected") or []:
            if not isinstance(r, dict) or r.get("claim_id") in kept:  # 同一说法在别组被采信时不算"被排除"
                continue
            rt = r.get("resolution_type") or "Other"
            old = rej_type.get(r.get("claim_id"))
            if old is None or OPP_LAMBDA.get(rt, 1.0) > OPP_LAMBDA.get(old, 1.0):
                rej_type[r.get("claim_id")] = rt
    out = []
    for e in candidates:
        if e["para_id"] in pool_ids:
            continue
        hit = None  # (λ, 类型)
        for lk in e.get("links") or []:
            cid, rel = lk.get("claim_id"), lk.get("relation")
            if rel == "asserts" and cid in rej_type:
                rt = rej_type[cid] if rej_type[cid] in OPP_LAMBDA else "Other"
                cand = (OPP_LAMBDA[rt], rt)
            elif rel == "refutes" and cid in kept:
                cand = (1.0, "Refutes_Adopted")
            else:
                continue
            if hit is None or cand[0] > hit[0]:
                hit = cand
        if hit:
            out.append((e, hit[1], hit[0]))
    return out


_NUM_RE_ASCII = re.compile(r"[0-9]+(?:\.[0-9]+)?")  # 只认半角数字，与面板 JS 的 \d 一致


def number_coverage(conclusion: str, evidence_texts: Iterable[str], question: str = "") -> tuple:
    """结论数字覆盖：结论里的数字（去重，去掉问题原文出现过的）中，有多少在支撑证据原文里出现（按整数字匹配，
    "5" 不算出现在 "2025" 里，与 unsupported_numbers 同一口径）。返回 (已覆盖, 总数, 覆盖列表, 未覆盖列表)"""
    q_nums = set(_NUM_RE_ASCII.findall(question or ""))
    nums = [n for n in dict.fromkeys(_NUM_RE_ASCII.findall(conclusion or "")) if n not in q_nums]
    pool = set(_NUM_RE_ASCII.findall(" ".join(evidence_texts)))
    hit = [n for n in nums if n in pool]
    return len(hit), len(nums), hit, [n for n in nums if n not in pool]


def review_factor_v2(review: Dict | None) -> tuple:
    """v2 审校系数：按风险 code 去重，每个 code 取最高严重度（系数最小者），再连乘，下限 R_FLOOR_V2。返回 (R, 去重后的风险)"""
    by_code: Dict[str, Dict] = {}
    for i, r in enumerate((review or {}).get("risks", []) or []):
        if not isinstance(r, dict):
            continue
        k = r.get("code") or f"_{i}"
        if k not in by_code or RISK_FACTOR.get(r.get("severity"), 0.85) < RISK_FACTOR.get(
            by_code[k].get("severity"), 0.85
        ):
            by_code[k] = r
    risks = list(by_code.values())
    prod = 1.0
    for r in risks:
        prod *= RISK_FACTOR.get(r.get("severity"), 0.85)
    return max(R_FLOOR_V2, prod), risks


def claim_confidence_v2(
    candidates: List[Dict],
    selector_items: List[Dict] | None,
    submitted_support: List[Dict],
    decisions: List[Dict],
    conclusion: str,
    question: str = "",
    review: Dict | None = None,
    parts: Iterable[str] | None = None,
) -> Dict:
    """
    结论置信度 v2：C = (0.35×S_src + 0.25×S_indep + 0.20×S_consist + 0.20×S_chain) × R × U
      支撑池   挑选员标为 support/both 的全部候选（见 support_pool_v2），证据分按 directness 重算（evidence_score_v2），
               每个同源簇只取最高分一条
      S_src    簇最佳分里最高 5 个的均值；S_indep = 1 − 0.5^n，n = 支撑池簇数
      S_consist M_sup / (M_sup + Σ λ×M_opp)：M_sup = 支撑池各簇最佳分之和，M_opp = 反方证据各簇最佳分（见 opposition_v2）
      S_chain  (有证据的环节数 + 被支撑池原文覆盖的结论数字数) / (环节总数 + 结论数字总数)
      R        按风险 code 去重取最高严重度后连乘，下限 0.5；U 同现行公式（有未消解冲突组时 UNRESOLVED_FACTOR）
    分档仍用 claim_tier（n = 支撑池簇数）。
    parts：启用哪几项改动（默认全部 V2_PARTS），去掉的项退回现行公式的算法，供离线消融评估用：
      pool 截断前全量支撑池 + 每簇取最佳；directness 完整度按挑选员重算；consist 反方强度进一致性；
      chain 推理链含结论数字；risk 审校风险按 code 去重、下限 0.5
    """
    parts = set(V2_PARTS if parts is None else parts)
    pool = (
        support_pool_v2(candidates, selector_items, submitted_support) if "pool" in parts else list(submitted_support)
    )
    if not pool:
        return {"score": 0.0, "tier": "低", "formula": "无支撑证据", "terms": {"formula_version": "v2"}, "calc": "0"}
    directness = (
        {it.get("para_id"): it.get("directness") for it in selector_items or [] if isinstance(it, dict)}
        if "directness" in parts
        else {}
    )
    pool_ids = {e["para_id"] for e in pool}
    opp = opposition_v2(candidates, pool_ids, decisions) if "consist" in parts else []
    scores = {e["para_id"]: evidence_score_v2(e, directness.get(e["para_id"])) for e in pool + [o[0] for o in opp]}

    sup_best = _cluster_best(pool, scores)
    # pool 项：各簇最佳分取最高 5 个；去掉该项时同现行公式，交卷支撑逐条取最高 5 条
    src = [b["score"] for b in sup_best.values()] if "pool" in parts else [scores[e["para_id"]] for e in pool]
    top = sorted(src, reverse=True)[:5]
    s_src = sum(top) / len(top)
    n_indep = len(sup_best)
    s_indep = 1 - 0.5**n_indep
    m_sup = sum(b["score"] for b in sup_best.values())

    # 反方：每簇取最高分一条，λ 取该簇各证据中最大的
    opp_best: Dict[str, Dict] = {}
    for e, rt, lam in opp:
        s, b = scores[e["para_id"]], opp_best.get(_cluster_of(e))
        if b is None:
            opp_best[_cluster_of(e)] = {"para_id": e["para_id"], "score": s, "type": rt, "lambda": lam}
            continue
        if s > b["score"]:
            b["para_id"], b["score"] = e["para_id"], s
        if lam > b["lambda"]:
            b["type"], b["lambda"] = rt, lam
    m_opp: Dict[str, float] = {}
    for b in opp_best.values():
        m_opp[b["type"]] = m_opp.get(b["type"], 0.0) + b["score"]
    lam_of = {b["type"]: b["lambda"] for b in opp_best.values()}
    opp_w = sum(lam_of[t] * m for t, m in m_opp.items())
    unresolved = unresolved_groups(decisions)
    if "consist" in parts:
        s_cons = m_sup / (m_sup + opp_w)
        opp_expr = " + ".join(f"{lam_of[k]:g}×{v:.3f}" for k, v in sorted(m_opp.items())) or "0"
        cons_calc = f"S_consist = {m_sup:.3f} / ({m_sup:.3f} + {opp_expr}) = {s_cons:.3f}"
    else:  # 现行：1 / (1 + 未消解组数)
        s_cons = 1 / (1 + unresolved)
        cons_calc = f"S_consist = 1 / (1 + {unresolved}) = {s_cons:.3f}"

    steps, with_ev = chain_coverage(decisions, pool)
    n_hit, n_num, hit, miss = (
        number_coverage(conclusion, (e.get("quote", "") for e in pool), question)
        if "chain" in parts
        else (0, 0, [], [])
    )
    s_chain = (with_ev + n_hit) / (steps + n_num) if steps + n_num else 0.0

    base = W["S_src"] * s_src + W["S_indep"] * s_indep + W["S_consist"] * s_cons + W["S_chain"] * s_chain
    if "risk" in parts:
        r_factor, risks = review_factor_v2(review)
    else:  # 现行：每项风险连乘
        risks = [r for r in (review or {}).get("risks", []) if isinstance(r, dict)]
        r_factor = 1.0
        for r in risks:
            r_factor *= RISK_FACTOR.get(r.get("severity"), 0.85)
    u_factor = UNRESOLVED_FACTOR if unresolved > 0 else 1.0
    score = base * r_factor * u_factor
    t, capped = claim_tier(round(score, 3), n_indep)
    return {
        "score": round(score, 3),
        "tier": t,
        "tier_rule": TIER_RULE,
        "formula": "C = (0.35×S_src + 0.25×S_indep + 0.20×S_consist + 0.20×S_chain) × R × U（v2）",
        "terms": {
            "formula_version": "v2",
            "S_src": round(s_src, 3),
            "S_indep": round(s_indep, 3),
            "n_independent_sources": n_indep,
            "pool_size": len(pool),
            "pool_clusters": n_indep,
            "M_sup": round(m_sup, 3),
            "M_opp_by_type": {k: round(v, 3) for k, v in sorted(m_opp.items())},
            "lambda_by_type": {k: lam_of[k] for k in sorted(m_opp)},
            "M_opp_weighted": round(opp_w, 3),
            "opp_size": len(opp),
            "opp_clusters": len(opp_best),
            "S_consist": round(s_cons, 3),
            "unresolved_conflict_groups": unresolved,
            "S_chain": round(s_chain, 3),
            "chain_steps": steps,
            "chain_steps_with_evidence": with_ev,
            "numbers_covered": f"{n_hit}/{n_num}",
            "numbers_hit": hit,
            "numbers_miss": miss,
            "B": round(base, 3),
            "R": round(r_factor, 3),
            "U": round(u_factor, 3),
            "risks": [{k: r.get(k) for k in ("code", "severity", "why")} for r in risks],
            "sup_cluster_best": sorted(
                ({"cluster": c, **b} for c, b in sup_best.items()), key=lambda x: (-x["score"], x["cluster"])
            ),
            "opp_cluster_best": sorted(
                ({"cluster": c, **b} for c, b in opp_best.items()), key=lambda x: (-x["score"], x["cluster"])
            ),
            **({"tier_capped": capped} if capped else {}),
            **({"v2_parts": sorted(parts)} if parts != set(V2_PARTS) else {}),
        },
        "calc": (
            f"S_src = 前{len(top)}{'簇' if 'pool' in parts else '条'}均值 {s_src:.3f}；S_indep = 1 − 0.5^{n_indep} = {s_indep:.3f}；"
            f"{cons_calc}；"
            f"S_chain = ({with_ev} + {n_hit}) / ({steps} + {n_num}) = {s_chain:.3f}；"
            f"(0.35×{s_src:.3f} + 0.25×{s_indep:.3f} + 0.20×{s_cons:.3f} + 0.20×{s_chain:.3f}) × {r_factor:.3f} × {u_factor:.3f}"
            f" = {base:.3f} × {r_factor:.3f} × {u_factor:.3f} = {score:.3f}"
        ),
    }


def tier(score: float) -> str:
    return "高" if score >= 0.8 else ("中" if score >= 0.5 else "低")


def claim_tier(score: float, n_indep: int) -> tuple:
    """结论分档：分数 ≥ HIGH_THRESHOLD 且独立来源 ≥ HIGH_MIN_INDEP 才是"高"，来源不足降为"中"；
    低档线与证据分档相同（0.5）。返回 (档位, 降档原因)"""
    if score >= HIGH_THRESHOLD:
        if n_indep < HIGH_MIN_INDEP:
            return "中", f"C={score:.3f} ≥ {HIGH_THRESHOLD:g}，但独立来源 {n_indep} 个 < {HIGH_MIN_INDEP}，降为中"
        return "高", ""
    return ("中" if score >= 0.5 else "低"), ""


# ---------- 结论数字回查 ----------

_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def unsupported_numbers(conclusion: str, evidence_texts: Iterable[str], question: str = "") -> List[str]:
    """结论中出现、但在证据原文和问题中都找不到的数字"""
    pool = " ".join(evidence_texts) + " " + question
    pool_nums = set(_NUM_RE.findall(pool))
    bad = []
    for n in _NUM_RE.findall(conclusion):
        if n not in pool_nums and n not in bad:
            bad.append(n)
    return bad


# ---------- 时间字段规范化 ----------

# 英文月份（英文报道常见 "June 12, 2025" / "July 2025"）
_EN_MONTHS = {
    "january": "01", "jan": "01", "february": "02", "feb": "02", "march": "03", "mar": "03",
    "april": "04", "apr": "04", "may": "05", "june": "06", "jun": "06", "july": "07", "jul": "07",
    "august": "08", "aug": "08", "september": "09", "sep": "09", "sept": "09",
    "october": "10", "oct": "10", "november": "11", "nov": "11", "december": "12", "dec": "12",
}  # fmt: skip
_EN_MONTH_RE = (
    r"(January|February|March|April|May|June|July|August|September|October|November|December|"
    r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"
)

_DATE_PATTERNS = [
    (re.compile(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?"), lambda m, y, mo: (m[1], m[2], m[3])),
    (re.compile(r"(\d{4})[-/.年](\d{1,2})月?(?![\d日])"), lambda m, y, mo: (m[1], m[2], None)),
    (
        re.compile(r"\b" + _EN_MONTH_RE + r"\.?\s+(\d{1,2}),?\s+(\d{4})\b", re.IGNORECASE),
        lambda m, y, mo: (m[3], _EN_MONTHS[m[1].lower()], m[2]),
    ),
    (
        re.compile(r"\b(\d{1,2})\s+" + _EN_MONTH_RE + r"\.?,?\s+(\d{4})\b", re.IGNORECASE),
        lambda m, y, mo: (m[3], _EN_MONTHS[m[2].lower()], m[1]),
    ),
    (
        re.compile(r"\b" + _EN_MONTH_RE + r"\.?\s+(\d{4})\b", re.IGNORECASE),
        lambda m, y, mo: (m[2], _EN_MONTHS[m[1].lower()], None),
    ),
    (re.compile(r"(?<![\d年])(\d{1,2})月(\d{1,2})日"), lambda m, y, mo: (y, m[1], m[2])),
    (re.compile(r"(?<!\d)(\d{4})年?(?![\d月/.-])"), lambda m, y, mo: (m[1], "", None)),
    (re.compile(r"(?<![\d月年])(\d{1,2})日"), lambda m, y, mo: (y, mo, m[1])),
]


def normalize_dates(value: str, publish_time: str = "") -> str:
    """把抽取出的时间统一成 YYYY-MM-DD（或 YYYY-MM），多个用"；"连接，去掉说明文字；省略的年月按发布时间补全"""
    if not value:
        return ""
    pm = re.match(r"(\d{4})\D(\d{1,2})", publish_time or "")
    y, mo = (pm[1], pm[2]) if pm else (None, None)
    out, taken = [], []
    for pat, conv in _DATE_PATTERNS:
        for m in pat.finditer(value):
            if any(s <= m.start() < e for s, e in taken):
                continue
            yy, mm, dd = conv(m, y, mo)
            if not yy or mm is None:
                continue
            if not all(str(x).isdigit() for x in (yy, mm or "0", dd or "0")):
                continue
            taken.append((m.start(), m.end()))
            d = f"{int(yy):04d}" + (f"-{int(mm):02d}" if mm else "") + (f"-{int(dd):02d}" if dd else "")
            out.append((m.start(), d))
    dates = list(dict.fromkeys(d for _, d in sorted(out)))
    return "；".join(dates) if dates else value.strip()
