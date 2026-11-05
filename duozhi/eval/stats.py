"""自评统计工具：比率的置信区间。样例集只有 18 题、高置信档常不足 10 题，一题就是 5–12 个百分点，
所以比率都要带区间报告，两组配置的差异落在区间内时不能据此下结论。"""

from __future__ import annotations

import math
from typing import List, Optional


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
