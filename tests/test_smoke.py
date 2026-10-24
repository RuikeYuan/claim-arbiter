"""冒烟测试：用离线假模型跑一个样例专题，检查五个提交文件齐全且通过交卷自检。不需要 API Key。

运行：python -m unittest discover tests
"""

import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = sorted((ROOT / "data").glob("样例集*"))


@unittest.skipUnless(SAMPLES, "缺少 data/样例集*")
class SmokeTest(unittest.TestCase):
    def test_pipeline_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ.update(DUOZHI_LLM_FAKE="1", DUOZHI_CACHE_DIR=str(Path(tmp) / "cache"))
            from duozhi import package
            from duozhi.pipeline import TopicRun, load_questions

            topic = min(
                (p for p in SAMPLES[0].iterdir() if (p / "raw_documents.json").exists()),
                key=lambda p: (p / "raw_documents.json").stat().st_size,
            )
            out = Path(tmp) / topic.name
            TopicRun(topic, load_questions(topic, None)).run(out)
            for f in package.FILES:
                self.assertTrue((out / f).exists(), f)
            errors, _ = package.check_topic(topic, out)
            self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
