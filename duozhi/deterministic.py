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
# 结论"高"档分数线 0.85（证据自身的分档仍按 tier() 的 0.8）：本地样例集 7 轮 126 个题次复算，C 在 0.80–0.85 的结论
# 只对 3/7，0.85 以上 39/40；留一专题交叉验证（分数线只用其余专题选）合计 40/41。DUOZHI_CONF_HIGH_THRESHOLD 可调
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
