"""结论置信度：未消解冲突系数 U 单列，不混入审校风险系数 R。

运行：python -m unittest discover tests
"""

import unittest

from duozhi.deterministic import UNRESOLVED_FACTOR, claim_confidence

SUPPORT = [{"confidence": {"score": 0.9}, "cluster": "S1"}, {"confidence": {"score": 0.8}, "cluster": "S2"}]
REVIEW = {"risks": [{"code": "R4", "severity": "medium", "why": "…"}]}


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
