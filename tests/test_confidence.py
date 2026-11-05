"""结论置信度：未消解冲突系数 U 单列，不混入审校风险系数 R。

运行：python -m unittest discover tests
"""

import unittest

from duozhi.deterministic import (
    HIGH_MIN_INDEP,
    HIGH_THRESHOLD,
    UNRESOLVED_FACTOR,
    chain_coverage,
    claim_confidence,
    claim_tier,
    unresolved_groups,
)
from duozhi.eval.stats import wilson

SUPPORT = [{"confidence": {"score": 0.9}, "cluster": "S1"}, {"confidence": {"score": 0.8}, "cluster": "S2"}]
REVIEW = {"risks": [{"code": "R4", "severity": "medium", "why": "…"}]}
OFFICIAL = {"confidence": {"score": 0.92}}  # 官方表态 + 完整陈述：0.4×0.9 + 0.4×0.9 + 0.2×1.0
RECORD = {"confidence": {"score": 1.0}}  # 官方程序记录 + 完整陈述，可信度 1.0


class TierGateTest(unittest.TestCase):
    """结论高档：C ≥ 0.85 且独立来源 ≥2；单条官方程序记录算到 0.875 也只能是中档"""

    def test_single_source_capped(self):
        c = claim_confidence([RECORD | {"cluster": "S1"}], 0, 2, 2, None)
        self.assertEqual(c["score"], 0.875)
        self.assertEqual(c["tier"], "中" if HIGH_MIN_INDEP >= 2 else "高")
        if HIGH_MIN_INDEP >= 2:
            self.assertIn("独立来源 1 个", c["terms"]["tier_capped"])

    def test_two_sources_high(self):
        c = claim_confidence([OFFICIAL | {"cluster": "S1"}, OFFICIAL | {"cluster": "S2"}], 0, 2, 2, None)  # ≈0.909
        self.assertGreaterEqual(c["score"], HIGH_THRESHOLD)
        self.assertEqual(c["tier"], "高")
        self.assertNotIn("tier_capped", c["terms"])

    def test_threshold_band(self):
        """0.80–0.85 之间的结论为中档，且不是"降档"（没有 tier_capped）"""
        self.assertEqual(claim_tier(0.83, 5), ("中", "") if HIGH_THRESHOLD > 0.83 else ("高", ""))
        self.assertEqual(claim_tier(HIGH_THRESHOLD, 2), ("高", ""))
        c = claim_confidence([OFFICIAL | {"cluster": "S1"}], 0, 2, 2, None)  # 0.847
        self.assertNotIn("tier_capped", c["terms"])

    def test_gate_only_lowers_high(self):
        self.assertEqual(claim_tier(0.6, 1), ("中", ""))
        self.assertEqual(claim_tier(0.4, 5), ("低", ""))


class CountingTest(unittest.TestCase):
    def test_unresolved_counts_groups_not_claims(self):
        decisions = [
            {"group_id": "G1", "adopted": [], "parallel": ["A", "B", "C"], "rejected": []},
            {"group_id": "G2", "adopted": ["D"], "parallel": ["D"], "rejected": []},  # 单个"并列"等于采信
            {"group_id": "G3", "adopted": ["E"], "parallel": [], "rejected": [{"claim_id": "F"}]},
        ]
        self.assertEqual(unresolved_groups(decisions), 1)

    def test_chain_ignores_refuting_adopted_claim(self):
        decisions = [{"group_id": "G1", "adopted": ["A"], "parallel": [], "rejected": [{"claim_id": "B"}]}]
        refutes_adopted = [{"links": [{"claim_id": "A", "relation": "refutes"}]}]
        self.assertEqual(chain_coverage(decisions, refutes_adopted), (2, 1))  # 只剩"最终结论"一环有证据
        refutes_rejected = [{"links": [{"claim_id": "B", "relation": "refutes"}]}]
        self.assertEqual(chain_coverage(decisions, refutes_rejected), (2, 2))
        asserts_adopted = [{"links": [{"claim_id": "A", "relation": "asserts"}]}]
        self.assertEqual(chain_coverage(decisions, asserts_adopted), (2, 2))


class WilsonTest(unittest.TestCase):
    def test_values(self):
        self.assertEqual(wilson(7, 8), [0.529, 0.978])
        self.assertEqual(wilson(6, 8), [0.409, 0.929])
        self.assertIsNone(wilson(0, 0))


class ConfidenceTest(unittest.TestCase):
    def test_unresolved_factor_separate_from_r(self):
        c = claim_confidence(SUPPORT, 1, 2, 2, REVIEW)
        t = c["terms"]
        self.assertEqual(t["R"], 0.85)  # 只含审校风险
        self.assertEqual(t["U"], UNRESOLVED_FACTOR)
        self.assertAlmostEqual(c["score"], round(t["B"] * t["R"] * t["U"], 3), places=2)

    def test_no_unresolved_u_is_one(self):
        c = claim_confidence(SUPPORT, 0, 2, 2, None)
        self.assertEqual(c["terms"]["U"], 1.0)
        self.assertEqual(c["terms"]["R"], 1.0)
        self.assertAlmostEqual(c["score"], c["terms"]["B"], places=3)


if __name__ == "__main__":
    unittest.main()
