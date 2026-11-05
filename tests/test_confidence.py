"""结论置信度：未消解冲突系数 U 单列，不混入审校风险系数 R。

运行：python -m unittest discover tests
"""

import os
import unittest
from unittest import mock

from duozhi.deterministic import (
    HIGH_MIN_INDEP,
    HIGH_THRESHOLD,
    UNRESOLVED_FACTOR,
    chain_coverage,
    claim_confidence,
    claim_confidence_v2,
    claim_tier,
    conf_v2_enabled,
    evidence_score_v2,
    number_coverage,
    opposition_v2,
    review_factor_v2,
    support_pool_v2,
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


def _ev(pid, cluster, level="官方表态", cred=0.9, strength="full", links=(), quote=""):
    e = {"para_id": pid, "cluster": cluster, "source_level": level, "source_credibility": cred, "strength": strength}
    e |= {"links": [{"claim_id": c, "relation": r} for c, r in links], "quote": quote}
    e["confidence"] = {"score": evidence_score_v2(e, None)}
    return e


DEC_V2 = [
    {
        "group_id": "G1",
        "adopted": ["A"],
        "parallel": [],
        "rejected": [
            {"claim_id": "B", "resolution_type": "Most_Recent"},
            {"claim_id": "C", "resolution_type": "Credibility"},
        ],
    }
]


class ConfV2Test(unittest.TestCase):
    """置信度 v2（DUOZHI_CONF_V2=1）：各函数直接传参调用，不依赖进程级环境变量"""

    def test_switch_default_off(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DUOZHI_CONF_V2", None)
            self.assertFalse(conf_v2_enabled())
            os.environ["DUOZHI_CONF_V2"] = "1"
            self.assertTrue(conf_v2_enabled())
            os.environ["DUOZHI_CONF_V2"] = "0"
            self.assertFalse(conf_v2_enabled())

    def test_directness_rescores_strength(self):
        e = _ev("p1", "S1", strength="partial")
        self.assertEqual(evidence_score_v2(e, "direct"), 0.92)  # 0.4×0.9 + 0.4×0.9 + 0.2×1.0
        self.assertEqual(evidence_score_v2(e, "inferred"), 0.84)  # 0.2×0.6
        self.assertEqual(evidence_score_v2(e, None), 0.84)  # 没有 directness 用原 strength

    def test_pool_uses_selector_and_falls_back(self):
        cands = [_ev("p1", "S1"), _ev("p2", "S2"), _ev("p3", "S3"), _ev("p4", "S4")]
        sel = [
            {"para_id": "p1", "label": "support"},
            {"para_id": "p2", "label": "both"},
            {"para_id": "p3", "label": "conflict"},
            {"para_id": "p4", "label": "none"},
        ]
        self.assertEqual([e["para_id"] for e in support_pool_v2(cands, sel, [cands[3]])], ["p1", "p2"])
        self.assertEqual([e["para_id"] for e in support_pool_v2(cands, [], [cands[3]])], ["p4"])  # 无挑选员判定
        none_sup = [{"para_id": "p1", "label": "none"}]
        self.assertEqual([e["para_id"] for e in support_pool_v2(cands, none_sup, [cands[3]])], ["p4"])

    def test_invariant_to_submission_cap(self):
        """改交卷支撑上限（交卷 1 条 vs 3 条）时 v2 分数不变"""
        cands = [_ev(f"p{i}", f"S{i}", cred=0.6 + 0.1 * i) for i in range(1, 4)]
        sel = [{"para_id": e["para_id"], "label": "support", "directness": "direct"} for e in cands]
        a = claim_confidence_v2(cands, sel, cands[:1], [], "结论", "问题")
        b = claim_confidence_v2(cands, sel, cands, [], "结论", "问题")
        self.assertEqual(a["score"], b["score"])
        self.assertEqual(a["terms"]["pool_size"], 3)
        self.assertEqual(a["terms"]["formula_version"], "v2")

    def test_cluster_best_and_top5(self):
        cands = [_ev("a1", "S1", cred=1.0), _ev("a2", "S1", cred=0.2)] + [_ev(f"b{i}", f"T{i}") for i in range(5)]
        sel = [{"para_id": e["para_id"], "label": "support"} for e in cands]
        t = claim_confidence_v2(cands, sel, [], [], "", "")["terms"]
        self.assertEqual(t["n_independent_sources"], 6)  # 簇数，不是条数
        self.assertEqual(t["S_src"], 0.928)  # 6 个簇最佳分（S1 取 0.96，T 簇各 0.92）里最高 5 个：(0.96 + 4×0.92) / 5
        self.assertAlmostEqual(t["M_sup"], 0.96 + 5 * 0.92, places=3)

    def test_opposition_lambda(self):
        sup = _ev("s1", "S1", links=[("A", "asserts")])
        o1 = _ev("o1", "O1", links=[("B", "asserts")])  # 时效性排除的旧说法：λ 0.3
        o2 = _ev("o2", "O1", cred=0.5, links=[("C", "asserts")])  # 同簇另一条命中 Credibility：簇取 λ 0.8
        o3 = _ev("o3", "O2", links=[("A", "refutes")])  # 否定采信说法：λ 1.0
        o4 = _ev("o4", "O3", links=[("A", "asserts")])  # 主张采信说法：不是反方
        cands = [sup, o1, o2, o3, o4]
        opp = opposition_v2(cands, {"s1"}, DEC_V2)
        self.assertEqual(
            [(e["para_id"], rt, lam) for e, rt, lam in opp],
            [("o1", "Most_Recent", 0.3), ("o2", "Credibility", 0.8), ("o3", "Refutes_Adopted", 1.0)],
        )
        t = claim_confidence_v2(cands, [{"para_id": "s1", "label": "support"}], [], DEC_V2, "", "")["terms"]
        self.assertEqual(
            t["M_opp_by_type"], {"Credibility": 0.92, "Refutes_Adopted": 0.92}
        )  # O1 簇最佳分 0.92、λ 取 0.8
        self.assertAlmostEqual(t["S_consist"], round(0.92 / (0.92 + 0.8 * 0.92 + 1.0 * 0.92), 3), places=3)
        self.assertEqual(t["unresolved_conflict_groups"], 0)  # 反方不进 U，并列才进

    def test_number_coverage(self):
        got = number_coverage("10时52分冲击，27处建筑，5人", ["10时52分15秒", "2025年"], "是10时30分还是？")
        self.assertEqual(got, (1, 3, ["52"], ["27", "5"]))  # 10 在问题里不计；"5" 不算出现在 "2025" 里
        cands = [_ev("p1", "S1", quote="10时52分15秒", links=[("A", "asserts")])]
        t = claim_confidence_v2(cands, [{"para_id": "p1", "label": "support"}], [], DEC_V2, "52分，27处", "")["terms"]
        self.assertEqual(t["numbers_covered"], "1/2")
        self.assertEqual((t["chain_steps"], t["chain_steps_with_evidence"]), (2, 2))
        self.assertAlmostEqual(t["S_chain"], (2 + 1) / (2 + 2), places=3)

    def test_review_dedup_and_floor(self):
        risks_in = [
            {"code": "R4", "severity": "medium"},
            {"code": "R4", "severity": "high"},
            {"code": "R3", "severity": "low"},
        ]
        r, risks = review_factor_v2({"risks": risks_in})
        self.assertAlmostEqual(r, 0.6 * 0.95)
        self.assertEqual(sorted((x["code"], x["severity"]) for x in risks), [("R3", "low"), ("R4", "high")])
        r, _ = review_factor_v2({"risks": [{"code": "R1", "severity": "high"}, {"code": "R2", "severity": "high"}]})
        self.assertEqual(r, 0.5)  # 0.36 → 下限 0.5
        self.assertEqual(review_factor_v2(None)[0], 1.0)

    def test_all_parts_off_equals_current(self):
        """五项全关时与现行公式相同（离线评估的一致性校验同一口径）"""
        cands = [
            _ev("p1", "S1", links=[("A", "asserts")]),
            _ev("p2", "S1", cred=0.5),
            _ev("p3", "S2", level="权威媒体", strength="partial"),
        ]
        dec = [{"group_id": "G1", "adopted": [], "parallel": ["A", "B"], "rejected": []}]
        v1 = claim_confidence(cands, unresolved_groups(dec), *chain_coverage(dec, cands), REVIEW)
        v0 = claim_confidence_v2(cands, [{"para_id": "p1", "label": "support"}], cands, dec, "", "", REVIEW, parts=())
        self.assertEqual(v0["score"], v1["score"])
        self.assertEqual(v0["tier"], v1["tier"])


if __name__ == "__main__":
    unittest.main()
