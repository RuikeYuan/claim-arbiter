"""自评统计工具：比率的置信区间，以及置信度校准指标（Brier、AUROC、风险-覆盖曲线）。
样例集只有 18 题、高置信档常不足 10 题，一题就是 5–12 个百分点，
所以比率都要带区间报告，两组配置的差异落在区间内时不能据此下结论。"""

from __future__ import annotations

import math
from typing import List, Optional, Sequence


def wilson(k: int, n: int, z: float = 1.96) -> Optional[List[float]]:
    """k/n 的 Wilson 置信区间（默认 95%），小样本、比率接近 0 或 1 时比正态近似可靠；n=0 返回 None。
    例：7/8 → [0.529, 0.978]，6/8 → [0.409, 0.929]"""
    if n <= 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, c - h), 3), round(min(1.0, c + h), 3)]


def fmt_ci(ci: Optional[List[float]]) -> str:
    return f"[{ci[0]:.1%}, {ci[1]:.1%}]" if ci else "–"


def _check(xs: Sequence, ys: Sequence) -> None:
    if len(xs) != len(ys):
        raise ValueError(f"分数与标签条数不一致：{len(xs)} vs {len(ys)}")


def brier(probs: Sequence[float], labels: Sequence[int]) -> Optional[float]:
    """Brier 分数：mean((p - y)^2)，y 取 0/1。越低越好；全猜 0.5 为 0.25。空输入返回 None。
    例：[0.9, 0.2] 对 [1, 0] → (0.01 + 0.04) / 2 = 0.025"""
    _check(probs, labels)
    if not probs:
        return None
    sq = [(float(p) - (1.0 if y else 0.0)) ** 2 for p, y in zip(probs, labels, strict=True)]
    return round(sum(sq) / len(sq), 4)


def auroc(scores: Sequence[float], labels: Sequence[int]) -> Optional[float]:
    """AUROC：随机抽一个正例、一个负例，正例分数更高的概率（并列算 0.5）。
    只有一类（全对或全错）时无法区分，返回 None。0.5 = 分数与对错无关，1.0 = 完美排序。"""
    _check(scores, labels)
    pos = [float(s) for s, y in zip(scores, labels, strict=True) if y]
    neg = [float(s) for s, y in zip(scores, labels, strict=True) if not y]
    if not pos or not neg:
        return None
    win = sum(1.0 if p > n else 0.5 if p == n else 0.0 for p in pos for n in neg)
    return round(win / (len(pos) * len(neg)), 4)


def risk_coverage(scores: Sequence[float], labels: Sequence[int]) -> List[List[float]]:
    """风险-覆盖曲线：按分数从高到低逐题累计，第 i 个点为 [覆盖率 i/n, 前 i 题的正确率]。
    分数并列时保持输入顺序（稳定排序）。曲线越靠上越好：只答高分题时正确率应更高。"""
    _check(scores, labels)
    n = len(scores)
    order = sorted(range(n), key=lambda i: -float(scores[i]))
    out, k = [], 0
    for i, j in enumerate(order, 1):
        k += 1 if labels[j] else 0
        out.append([round(i / n, 3), round(k / i, 3)])
    return out
