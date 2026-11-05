"""各智能体输出的离线接口测试：假模型给出 both / 未知标签、审校员报风险触发结论校准时，流水线不出错，
提交文件仍通过交卷自检；校准记录、改写后的结论与复审结果都写进 trace。不需要 API Key。

运行：python -m unittest discover tests
"""

import json
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = sorted((ROOT / "data").glob("样例集*"))


@unittest.skipUnless(SAMPLES, "缺少 data/样例集*")
class AgentsOfflineTest(unittest.TestCase):
    def test_calibration_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ.update(DUOZHI_LLM_FAKE="1", DUOZHI_CACHE_DIR=str(Path(tmp) / "cache"), DUOZHI_FAKE_RISK="1")
            try:
                from duozhi import package
                from duozhi.pipeline import TopicRun, load_questions

                topic = min(
                    (p for p in SAMPLES[0].iterdir() if (p / "raw_documents.json").exists()),
                    key=lambda p: (p / "raw_documents.json").stat().st_size,
                )
                out = Path(tmp) / topic.name
                TopicRun(topic, load_questions(topic, None)).run(out)
                errors, _ = package.check_topic(topic, out)
                self.assertEqual(errors, [])
                trace = json.loads((out / "trace.json").read_text(encoding="utf-8"))["deliberation"]
                arbs = [q["arbiter"] for q in (trace if isinstance(trace, list) else trace.values())]
                self.assertTrue(arbs)
                for a in arbs:
                    self.assertIn("before", a["calibration"])  # 每题都被校准
                    self.assertIn("fake 校准", a["conclusion"])
                    self.assertEqual(a["review"]["risks"], [])  # 复审基于改写后的结论
                    self.assertTrue(a["review_before_calibration"]["risks"])
                concl = json.loads((out / "conclusions.json").read_text(encoding="utf-8"))
                self.assertTrue(all("fake 校准" in q["conclusion"] for q in concl))
            finally:
                os.environ.pop("DUOZHI_FAKE_RISK", None)


if __name__ == "__main__":
    unittest.main()
