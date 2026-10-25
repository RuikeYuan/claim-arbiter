"""问题清单格式兼容测试：测试集问题清单的文件名与格式未公布，常见写法都要能读

运行：python -m unittest discover tests
"""

import json
import tempfile
import unittest
from pathlib import Path

from duozhi.pipeline import load_questions, parse_questions

WANT = [{"question_id": "q_001", "question": "问题一？"}, {"question_id": "q_002", "question": "问题二？"}]


class ParseQuestionsTest(unittest.TestCase):
    def check(self, text, suffix=".json", topic="", want=WANT):
        self.assertEqual(parse_questions(text, suffix, topic), want)

    def test_sample_format(self):
        self.check(json.dumps(WANT, ensure_ascii=False))

    def test_wrapped_and_renamed_keys(self):
        self.check(
            json.dumps({"questions": [{"id": "q_001", "text": "问题一？"}, {"qid": "q_002", "问题": "问题二？"}]})
        )

    def test_id_mapping(self):
        self.check(json.dumps({"q_001": "问题一？", "q_002": "问题二？"}, ensure_ascii=False))

    def test_whole_test_set_in_one_file(self):
        self.check(json.dumps({"专题甲": WANT, "专题乙": []}, ensure_ascii=False), topic="专题甲")

    def test_strings_and_text_lines(self):
        self.check(json.dumps(["问题一？", "问题二？"], ensure_ascii=False))
        self.check("﻿1. 问题一？\n\n2、问题二？\n", ".txt")
        self.check("q_001: 问题一？\nq_002：问题二？", ".txt")

    def test_jsonl(self):
        self.check("\n".join(json.dumps(q, ensure_ascii=False) for q in WANT), ".jsonl")

    def test_bad_input_raises(self):
        with self.assertRaises(ValueError):
            parse_questions('{"foo": 1}')
        with self.assertRaises(ValueError):
            parse_questions('[{"question_id": "q_001", "question": "a"}, {"question_id": "q_001", "question": "b"}]')

    def test_file_discovery_prefers_question_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            (td / "conclusions.json").write_text(json.dumps([{"question_id": "x", "question": "旧"}]), encoding="utf-8")
            self.assertEqual(load_questions(td)[0]["question_id"], "x")
            (td / "测试集问题.json").write_text(json.dumps(WANT, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(load_questions(td), WANT)
            (td / "questions.json").write_text(json.dumps(WANT[:1], ensure_ascii=False), encoding="utf-8")
            self.assertEqual(load_questions(td), WANT[:1])


if __name__ == "__main__":
    unittest.main()
