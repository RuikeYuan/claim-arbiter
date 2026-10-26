"""混合挑选（冲突证据改用另一模型挑选）的离线测试"""

import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = sorted((ROOT / "data").glob("样例集*"))


@unittest.skipUnless(SAMPLES, "缺少 data/样例集*")
class HybridSelectorTest(unittest.TestCase):
    def test_conflict_selector_runs_and_outputs_pass_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ.update(
                DUOZHI_LLM_FAKE="1", DUOZHI_CACHE_DIR=str(Path(tmp) / "cache"), DUOZHI_CONFLICT_SELECTOR_MODEL="x"
            )
            try:
                from duozhi import package
                from duozhi.pipeline import TopicRun, load_questions

                topic = min(
                    (p for p in SAMPLES[0].iterdir() if (p / "raw_documents.json").exists()),
                    key=lambda p: (p / "raw_documents.json").stat().st_size,
                )
                run = TopicRun(topic, load_questions(topic))
                run.run(Path(tmp) / "out")
            finally:
                os.environ.pop("DUOZHI_CONFLICT_SELECTOR_MODEL")
            self.assertIn("conflict_selector", run.usage())
            self.assertGreater(run.usage()["conflict_selector"]["calls"], 0)
            self.assertEqual(package.check_topic(topic, Path(tmp) / "out")[0], [])


if __name__ == "__main__":
    unittest.main()
