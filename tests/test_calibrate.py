"""结论校准员：审校员指出越界风险时改写结论；没有相关风险、或改写引入原文没有的数字时保留原结论。

运行：python -m unittest discover tests
"""

import unittest

from duozhi.pipeline import TopicRun


class _LLM:
    def __init__(self, out):
        self.out, self.calls = out, 0

    def json(self, task, system, user, **_):
        self.calls += 1
        return self.out


def _run(cal_out, risks):
    tr = TopicRun.__new__(TopicRun)
    tr.llms = {"calibrator": _LLM(cal_out)}
    tr.evidence = {"q_001": [{"quote": "官方通报死亡 26 人，另有媒体称 39 人"}]}
    tr.review = lambda q, head, arb: {"risks": [], "re_reviewed": True}
    arb = {"conclusion": "以 26 人为准，39 人不属实", "decisions": [], "review": {"risks": risks}}
    tr.calibrate({"question_id": "q_001", "question": "死亡多少人？"}, "head", "ev", arb)
    return tr, arb


class CalibrateTest(unittest.TestCase):
    def test_rewrite_on_risk(self):
        tr, arb = _run(
            {"conclusion": "26 人与 39 人口径并存，不可判定", "changes": ["x"]}, [{"code": "R6", "severity": "medium"}]
        )
        self.assertEqual(arb["conclusion"], "26 人与 39 人口径并存，不可判定")
        self.assertEqual(arb["calibration"]["before"], "以 26 人为准，39 人不属实")
        self.assertTrue(arb["review"].get("re_reviewed"))

    def test_skip_without_relevant_risk(self):
        tr, arb = _run({"conclusion": "x"}, [{"code": "R5", "severity": "high"}, {"code": "R1", "severity": "low"}])
        self.assertEqual(arb["conclusion"], "以 26 人为准，39 人不属实")
        self.assertEqual(tr.llms["calibrator"].calls, 0)

    def test_keep_when_new_numbers(self):
        _, arb = _run({"conclusion": "以 41 人为准"}, [{"code": "R1", "severity": "high"}])
        self.assertEqual(arb["conclusion"], "以 26 人为准，39 人不属实")
        self.assertIn("skipped", arb["calibration"])


if __name__ == "__main__":
    unittest.main()
