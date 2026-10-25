"""输出被截断时自动拆批重做的离线测试"""

import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = sorted((ROOT / "data").glob("样例集*"))


@unittest.skipUnless(SAMPLES, "缺少 data/样例集*")
class TruncationSplitTest(unittest.TestCase):
    def test_screen_and_extract_split_until_small_enough(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ.update(DUOZHI_LLM_FAKE="1", DUOZHI_CACHE_DIR=str(Path(tmp) / "cache"))
            from duozhi.fake_llm import FakeLLM
            from duozhi.llm import OutputTruncated
            from duozhi.pipeline import TopicRun, load_questions

            orig = FakeLLM.json
            seen = {"screen": [], "extract": []}

            def json(self, task, system, user, **kw):
                n = user.count("【doc_")
                if task in seen:
                    seen[task].append(n)
                    if n > 2:  # 段落多于 2 段就"截断"
                        raise OutputTruncated(f"[{task}] 输出连续 2 次被截断")
                return orig(self, task, system, user, **kw)

            FakeLLM.json = json
            try:
                topic = min(
                    (p for p in SAMPLES[0].iterdir() if (p / "raw_documents.json").exists()),
                    key=lambda p: (p / "raw_documents.json").stat().st_size,
                )
                run = TopicRun(topic, load_questions(topic))
                run.run(Path(tmp) / "out")
            finally:
                FakeLLM.json = orig
            self.assertTrue(any(n <= 2 for n in seen["screen"]) and max(seen["screen"]) > 2)
            self.assertTrue(seen["extract"] and any(n <= 2 for n in seen["extract"]))
            self.assertFalse(run.trace.get("skipped_batches"))
            self.assertTrue(run.evidence)


if __name__ == "__main__":
    unittest.main()
