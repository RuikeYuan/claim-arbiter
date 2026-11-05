"""因果证据分：DUOZHI_CAUSAL_V2 关闭时与现行公式逐字一致；开启时去掉来源等级重复计权，并校验原文因果表述。

运行：python -m unittest discover tests
"""

import json
import os
import unittest
from unittest.mock import patch

from duozhi.deterministic import LEVEL_WEIGHT
from duozhi.pipeline import TopicRun


def legacy_causal(evidence, qid, c):
    """884276e 上 TopicRun._causal 的逐字副本（v1 对照基准），改动后开关关闭时必须与它完全一致"""
    by_pid = {e["para_id"]: e for e in evidence[qid]}
    evs = [by_pid[p] for p in c.get("evidence", []) if p in by_pid]
    details, parts, weighted = [], [], 0.0
    for e in evs:
        level = e.get("source_level") or "主流媒体"
        lw = LEVEL_WEIGHT.get(level, 0.5)
        cs = e["confidence"]["score"]
        weighted += lw * cs
        parts.append(f"{lw}({level})×{cs:.3f}")
        details.append(
            {
                "para_id": e["para_id"],
                "fact_des": e["fact_des"],
                "source_level": level,
                "level_weight": lw,
                "confidence": cs,
            }
        )
    n_indep = len({e.get("cluster", e["para_id"]) for e in evs})
    bonus = round(min(0.15, 0.05 * max(0, n_indep - 1)), 3)
    score = round(min(1.0, (weighted / len(evs) if evs else 0.0) + bonus), 3)
    calc = f"mean({' + '.join(parts)}) + 独立来源加成 {bonus} = {score:.3f}" if parts else "0"
    if c.get("type") == "仅相关" or not evs:
        grade = "弱"
    elif score >= 0.72 and n_indep >= 2:
        grade = "强"
    elif score >= 0.52:
        grade = "中"
    else:
        grade = "弱"
    return {
        "question_id": qid,
        "cause": c.get("cause", ""),
        "effect": c.get("effect", ""),
        "type": c.get("type", ""),
        "why": c.get("why", ""),
        "evidence": [e["para_id"] for e in evs],
        "evidence_detail": details,
        "independent_sources": n_indep,
        "causal_confidence_score": score,
        "causal_score_calc": calc,
        "evidence_grade": grade,
        "grade_rule": "因果证据分 = 各证据（来源等级权重 × 证据置信度）的均值 + 独立来源加成（每多一个独立来源 +0.05，最多 +0.15）；"
        "强：分数 ≥0.72 且独立来源 ≥2；中：分数 ≥0.52；弱：其余或类型为仅相关。"
        "来源等级权重：官方程序记录 1.0 / 官方表态 0.9 / 权威媒体 0.8 / 主流媒体 0.65 / 当事人自述 0.55 / 匿名信源 0.4 / 自媒体转述 0.3",
    }


def ev(pid, level, score, cluster=None, quote="", fact_des="事实"):
    e = {"para_id": pid, "fact_des": fact_des, "source_level": level, "confidence": {"score": score}, "quote": quote}
    if cluster is not None:
        e["cluster"] = cluster
    return e


CAUSE_Q = "监测显示，冰崩导致泥石流冲击口岸。"
PLAIN_Q = "双方同意建立人工智能对话，下次对话将于今年11月举行。"

EVIDENCE = {
    "q_001": [
        # 存档 qzp-v28-C 吉隆专题 q_001 的真实数值：3 条权威媒体，v1 = 0.8×mean(0.888, 0.88, 0.808) + 0.1 = 0.787
        ev("d1#p1", "权威媒体", 0.888, "S1", CAUSE_Q),
        ev("d2#p1", "权威媒体", 0.88, "S2", PLAIN_Q),
        ev("d3#p1", "权威媒体", 0.808, "S3", PLAIN_Q),
        ev("d4#p1", "主流媒体", 0.78, "S4", PLAIN_Q),
        ev("d5#p1", "", 0.6, None, PLAIN_Q),  # 缺来源等级 → 按主流媒体；缺 cluster → 按段落自成一簇
        ev("d6#p1", "未知等级", 0.5, "S6", PLAIN_Q),
        ev("d7#p1", "当事人自述", 0.7, "S1", PLAIN_Q),  # 与 d1 同簇
        ev("d8#p1", "官方程序记录", 1.0, "S8", PLAIN_Q),
        ev("d9#p1", "官方程序记录", 1.0, "S9", PLAIN_Q),
    ]
}
CASES = [
    {"cause": "冰岩崩", "effect": "泥石流", "type": "直接因果", "why": "w", "evidence": ["d1#p1", "d2#p1", "d3#p1"]},
    {"cause": "a", "effect": "b", "type": "间接传导", "why": "w", "evidence": ["d4#p1", "d5#p1"]},
    {"cause": "a", "effect": "b", "type": "直接因果", "evidence": ["d6#p1"]},
    {"cause": "a", "effect": "b", "type": "仅相关", "evidence": ["d1#p1", "d8#p1"]},
    {"cause": "a", "effect": "b", "type": "直接因果", "evidence": ["d1#p1", "d7#p1"]},
    {"cause": "a", "effect": "b", "type": "直接因果", "evidence": ["d8#p1", "d9#p1"]},
    {"cause": "a", "effect": "b", "type": "直接因果", "evidence": ["不存在#p1"]},
    {"cause": "a", "effect": "b", "evidence": []},
]


def make_run():
    run = TopicRun.__new__(TopicRun)
    run.evidence = EVIDENCE
    return run


class LegacyEquivalenceTest(unittest.TestCase):
    """开关关闭（未设置或 =0）时输出与现行 _causal 完全一致，包括键顺序"""

    def test_switch_off_identical(self):
        run = make_run()
        for env in ({}, {"DUOZHI_CAUSAL_V2": "0"}):
            with patch.dict(os.environ, env, clear=False):
                if not env:
                    os.environ.pop("DUOZHI_CAUSAL_V2", None)
                for c in CASES:
                    got, want = run._causal("q_001", c), legacy_causal(EVIDENCE, "q_001", c)
                    self.assertEqual(got, want)
                    self.assertEqual(json.dumps(got, ensure_ascii=False), json.dumps(want, ensure_ascii=False))

    def test_archived_value(self):
        out = TopicRun.causal_evidence([EVIDENCE["q_001"][i] for i in range(3)], "直接因果")
        self.assertEqual(out["causal_confidence_score"], 0.787)
        self.assertEqual(out["evidence_grade"], "强")
        self.assertNotIn("causal_cue", out)


class DoubleCountTest(unittest.TestCase):
    """v2 不再乘 lw：5 个独立主流媒体来源、单条置信度取上限 0.86 时，v1 永远到不了强，v2 可以"""

    EVS = [ev(f"m{i}#p1", "主流媒体", 0.86, f"S{i}", CAUSE_Q if i == 0 else PLAIN_Q) for i in range(5)]

    def test_v1_cannot_reach_strong(self):
        out = TopicRun.causal_evidence(self.EVS, "直接因果")
        self.assertEqual(out["causal_confidence_score"], round(0.65 * 0.86 + 0.15, 3))  # 0.709
        self.assertEqual(out["evidence_grade"], "中")

    def test_v2_mean_of_c(self):
        out = TopicRun.causal_evidence(self.EVS, "直接因果", v2=True)
        self.assertEqual(out["causal_confidence_score"], 1.0)  # min(1.0, 0.86 + 0.15)
        self.assertEqual(out["evidence_grade"], "强")
        self.assertNotIn("×", out["causal_score_calc"])
        self.assertTrue(out["causal_score_calc"].startswith("mean(0.860(主流媒体) + "))
        self.assertEqual({d["level_weight"] for d in out["evidence_detail"]}, {0.65})  # 等级与 lw 照列

    def test_v2_formula_unweighted(self):
        evs = [ev("a#p1", "权威媒体", 0.8, "S1", CAUSE_Q), ev("b#p1", "自媒体转述", 0.5, "S2")]
        out = TopicRun.causal_evidence(evs, "直接因果", v2=True)
        self.assertEqual(out["causal_confidence_score"], round((0.8 + 0.5) / 2 + 0.05, 3))
        self.assertIn("0.4×来源等级权重", out["grade_rule"])


class CueTest(unittest.TestCase):
    def _strong_pair(self, q1, q2=PLAIN_Q):
        return [ev("a#p1", "官方表态", 0.92, "S1", q1), ev("b#p1", "权威媒体", 0.88, "S2", q2)]  # v2 = 0.95

    def test_cue_allows_strong(self):
        out = TopicRun.causal_evidence(self._strong_pair(PLAIN_Q, CAUSE_Q), "直接因果", v2=True)
        self.assertEqual(out["evidence_grade"], "强")
        self.assertTrue(out["causal_cue"])
        self.assertEqual(out["causal_cue_terms"], ["导致"])
        self.assertEqual(out["causal_cue_evidence"], ["b#p1"])
        self.assertNotIn("grade_capped", out)

    def test_no_cue_capped_to_mid(self):
        out = TopicRun.causal_evidence(self._strong_pair(PLAIN_Q), "直接因果", v2=True)
        self.assertGreaterEqual(out["causal_confidence_score"], TopicRun.CAUSAL_V2_STRONG)
        self.assertEqual(out["evidence_grade"], "中")
        self.assertFalse(out["causal_cue"])
        self.assertEqual(out["causal_cue_terms"], [])
        self.assertIn("强→中", out["grade_capped"])

    def test_no_cue_does_not_touch_mid_or_weak(self):
        mid = TopicRun.causal_evidence([ev("a#p1", "权威媒体", 0.8, "S1", PLAIN_Q)], "直接因果", v2=True)
        self.assertEqual(mid["evidence_grade"], "中")
        self.assertNotIn("grade_capped", mid)
        weak = TopicRun.causal_evidence([ev("a#p1", "自媒体转述", 0.49, "S1", CAUSE_Q)], "直接因果", v2=True)
        self.assertEqual(weak["evidence_grade"], "弱")

    def test_single_source_never_strong(self):
        out = TopicRun.causal_evidence([ev("a#p1", "官方程序记录", 1.0, "S1", CAUSE_Q)], "直接因果", v2=True)
        self.assertEqual(out["evidence_grade"], "中")

    def test_english_and_boundaries(self):
        terms = TopicRun.causal_cue_terms
        self.assertEqual(
            terms("The crash was Caused By a fuel cutoff, because the switch moved."), ["caused by", "because"]
        )
        self.assertEqual(terms("Flights resumed after the causeway reopened."), [])
        self.assertEqual(terms("事故原因调查Due To天气"), ["due to"])
        self.assertEqual(terms("暴雨引发山洪，因此封路，从而造成拥堵"), ["引发", "因此", "从而", "造成"])
        self.assertEqual(terms(""), [])


class CorrelationStaysWeakTest(unittest.TestCase):
    def test_correlation_weak_in_both(self):
        evs = [ev("a#p1", "官方程序记录", 1.0, "S1", CAUSE_Q), ev("b#p1", "官方程序记录", 1.0, "S2", CAUSE_Q)]
        for v2 in (False, True):
            out = TopicRun.causal_evidence(evs, "仅相关", v2=v2)
            self.assertEqual(out["evidence_grade"], "弱")
            self.assertNotIn("grade_capped", out)

    def test_no_evidence_weak(self):
        out = TopicRun.causal_evidence([], "直接因果", v2=True)
        self.assertEqual((out["evidence_grade"], out["causal_score_calc"], out["causal_cue"]), ("弱", "0", False))


class SwitchTest(unittest.TestCase):
    """开关在调用时读取（不依赖导入顺序），v2 的 grade_rule 写出 v2 规则与阈值"""

    def test_env_read_at_call_time(self):
        run, c = make_run(), CASES[0]
        with patch.dict(os.environ, {"DUOZHI_CAUSAL_V2": "1"}):
            out = run._causal("q_001", c)
        self.assertEqual(out["causal_confidence_score"], round((0.888 + 0.88 + 0.808) / 3 + 0.1, 3))
        self.assertEqual(out["evidence_grade"], "强")
        self.assertTrue(out["causal_cue"])
        self.assertIn("v2", out["grade_rule"])
        self.assertIn(f"≥{TopicRun.CAUSAL_V2_STRONG}", out["grade_rule"])
        self.assertIn("原文无因果表述时最高为中", out["grade_rule"])
        with patch.dict(os.environ, {"DUOZHI_CAUSAL_V2": "0"}):
            self.assertEqual(run._causal("q_001", c), legacy_causal(EVIDENCE, "q_001", c))

    def test_threshold_override_only_for_eval(self):
        evs = [ev("a#p1", "权威媒体", 0.8, "S1", CAUSE_Q), ev("b#p1", "权威媒体", 0.8, "S2")]  # v2 = 0.85
        self.assertEqual(TopicRun.causal_evidence(evs, "直接因果", v2=True)["evidence_grade"], "强")
        self.assertEqual(TopicRun.causal_evidence(evs, "直接因果", v2=True, strong=0.9)["evidence_grade"], "中")


if __name__ == "__main__":
    unittest.main()
