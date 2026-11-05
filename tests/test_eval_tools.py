"""离线测试：五级证据漏斗（duozhi.eval.funnel）与裁判一致性（duozhi.eval.judge_agreement）"""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from duozhi.eval import funnel as F
from duozhi.eval import judge_agreement as J


def _w(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _p(i: int) -> str:
    return f"doc_001#p{i}"


class FunnelTest(unittest.TestCase):
    """一题内造齐 ①~⑥ 各关，外加重复标准条目"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.gold, self.run = root / "gold", root / "run"
        ev = [{"fact_id": f"f{i}", "doc_id": "doc_001", "para_id": _p(i)} for i in range(1, 11)]
        ev.append({"fact_id": "f11", "doc_id": "doc_001", "para_id": _p(1)})  # 与 f1 同段
        sup = [{"fact_id": f"f{i}", "doc_id": "doc_001"} for i in (1, 2, 3, 4, 5, 6, 7, 8)]
        sup += [{"fact_id": "f1", "doc_id": "doc_001"}, {"fact_id": "f11", "doc_id": "doc_001"}]  # 2 条重复
        conf = [{"fact_id": "f9", "doc_id": "doc_001"}, {"fact_id": "f10", "doc_id": "doc_001"}]
        _w(self.gold / "T" / "evidence_samples.json", ev)
        _w(
            self.gold / "T" / "conclusions.json",
            [{"question_id": "q_001", "supporting_facts": sup, "conflicting_facts": conf}],
        )
        labels = {1: "support", 4: "none", 5: "conflict", 6: "support", 7: "support", 9: "both", 10: "both"}
        _w(
            self.run / "T" / "trace.json",
            {
                "screen_hits": [{"question_id": "q_001", "para_id": _p(i)} for i in (1, 3, 4, 5, 6, 7, 8, 9, 10)],
                "deliberation": {
                    "q_001": {
                        "arbiter": {"selector_items": [{"para_id": _p(i), "label": v} for i, v in labels.items()]}
                    }
                },
            },
        )
        _w(
            self.run / "T" / "evidence_candidates.json",
            [{"question_id": "q_001", "doc_id": "doc_001", "para_id": _p(i)} for i in (1, 4, 5, 6, 7, 8, 9, 10)],
        )
        _w(
            self.run / "T" / "conclusions.json",
            [
                {
                    "question_id": "q_001",
                    "supporting_facts": [{"doc_id": "doc_001", "para_id": _p(i)} for i in (1, 10)],
                    "conflicting_facts": [{"doc_id": "doc_001", "para_id": _p(i)} for i in (5, 7, 9)],
                }
            ],
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_stages_and_dedup(self):
        rep = F.funnel(self.gold, self.run)
        stage = {(it["side"], it["para_id"]): it["stage"] for it in rep["items"]}
        expect_sup = {1: F.S6, 2: F.S1, 3: F.S2, 4: F.S3N, 5: F.S3O, 6: F.S4, 7: F.S5, 8: F.S3M}
        for i, s in expect_sup.items():
            self.assertEqual(stage[("support", _p(i))], s, f"支撑 p{i}")
        self.assertEqual(stage[("conflict", _p(9))], F.S6)  # both 标签算两侧都对
        self.assertEqual(stage[("conflict", _p(10))], F.S5)  # both 但只交到了支撑侧
        sup = rep["totals"]["support"]
        self.assertEqual(sup["标准"], 8)
        self.assertEqual(sup[F.NOTE_3O], 1)
        self.assertEqual(sup["累计"], {"标准": 8, "过初筛": 7, "进候选": 6, "挑选员标对": 3, "命中": 1})
        self.assertEqual(rep["totals"]["conflict"]["标准"], 2)
        self.assertEqual(rep["dedup"]["removed"], 2)
        f1 = next(it for it in rep["items"] if it["side"] == "support" and it["para_id"] == _p(1))
        self.assertEqual(f1["fact_ids"], ["f1", "f1", "f11"])
        self.assertEqual(rep["anomalies"], {})

    def test_para_key_and_cli_out(self):
        self.assertEqual(F.para_key("doc_002", "p3"), "doc_002#p3")
        self.assertEqual(F.para_key("doc_002", "doc_002#p3"), "doc_002#p3")
        self.assertIsNone(F.para_key("doc_002", None))
        out = Path(self.tmp.name) / "elsewhere" / "f.json"
        out.parent.mkdir()
        with redirect_stdout(io.StringIO()):
            F.main([str(self.gold), str(self.run), "--out", str(out)])
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["totals"]["support"]["⑥命中"], 1)
        self.assertFalse((self.run / "funnel.json").exists())


class KappaTest(unittest.TestCase):
    def test_known_values(self):
        self.assertAlmostEqual(J.kappa([[20, 5], [10, 15]]), 0.4)
        pairs = [("一致", "一致"), ("部分一致", "部分一致"), ("不一致", "不一致"), ("一致", "一致")]
        rep = J.agreement(pairs)
        self.assertEqual(rep["kappa"], 1.0)
        self.assertEqual(rep["agreement"], 1.0)
        self.assertEqual(rep["labels"], ["一致", "部分一致", "不一致"])
        self.assertIsNone(J.kappa([[5]]))  # 双方只用一个类别：不可定义
        # 3 类：po = 0.6，pe = (4*3 + 3*4 + 3*3)/100 = 0.33，κ = 0.27/0.67
        three = [("a", "a")] * 2 + [("a", "b")] * 2 + [("b", "b")] * 2 + [("b", "c")] + [("c", "c")] * 2 + [("c", "a")]
        self.assertAlmostEqual(J.kappa(J.confusion(three, ["a", "b", "c"])), 0.27 / 0.67)

    def test_compare_json_and_human(self):
        with tempfile.TemporaryDirectory() as d:
            a, b, c = Path(d) / "a.json", Path(d) / "b.json", Path(d) / "s.csv"
            _w(
                a,
                [
                    {"topic": "T", "question_id": "q_001", "label": "一致"},
                    {"topic": "T", "question_id": "q_002", "label": "部分一致"},
                    {"topic": "T", "question_id": "q_003", "label": "一致"},
                ],
            )
            _w(
                b,
                [
                    {"topic": "T", "question_id": "q_002", "label": "一致"},
                    {"topic": "T", "question_id": "q_001", "label": "一致"},
                    {"topic": "U", "question_id": "q_001", "label": "一致"},
                ],
            )
            rep = J.compare_json(a, b)
            self.assertEqual((rep["n"], rep["agree"]), (2, 1))
            self.assertEqual(rep["only_in_a"], [["T", "q_003"]])
            self.assertEqual(rep["only_in_b"], [["U", "q_001"]])
            self.assertEqual(rep["disagreements"][0]["question_id"], "q_002")
            c.write_text(
                "专题,题号,类别,fact_id,原文,模型判定,理由,人工判定\n"
                "T,q_001,支撑,f1,x,valid,r,valid\n"
                "T,q_001,冲突,f2,x,invalid,r,valid\n"
                "T,q_002,支撑,f3,x,valid,r,\n"
                "T,q_002,支撑,f4,x,partial,r, partial \n",
                encoding="utf-8-sig",
            )
            h = J.compare_human(c)
            self.assertEqual((h["rows_total"], h["n"], h["agree"]), (4, 3, 2))
            self.assertEqual(h["by_category"], {"冲突": {"n": 1, "agree": 0}, "支撑": {"n": 2, "agree": 2}})
            with redirect_stdout(io.StringIO()):
                J.main(["--human", str(c)])
                J.main([str(a), str(b), "--out", str(Path(d) / "o.json")])
            self.assertTrue((Path(d) / "o.json").exists())


if __name__ == "__main__":
    unittest.main()
