import json
import tempfile
import unittest
from pathlib import Path

from duozhi.eval.scorer import score


def _gev(fid, para):
    """标准证据条目；para 形如 d1#p1，doc_id 取 # 前缀"""
    return {"fact_id": fid, "doc_id": para.split("#")[0], "para_id": para, "quote": "", "fact_des": ""}


def _gfact(fid, para):
    """标准结论里的证据引用：只带 fact_id / doc_id，para_id 由 scorer 从 evidence_samples 补齐"""
    return {"fact_id": fid, "doc_id": para.split("#")[0]}


def _sfact(fid, para, qid="q_001"):
    """提交侧证据条目（evidence.json 与 conclusions.json 共用）"""
    return {"fact_id": fid, "doc_id": para.split("#")[0], "para_id": para, "question_id": qid, "quote": ""}


def _q(qid, sup=(), conf=()):
    return {
        "question_id": qid,
        "question": "",
        "conclusion": "",
        "conclusion_id": f"c_{qid}",
        "supporting_facts": list(sup),
        "conflicting_facts": list(conf),
    }


class FakeJudge:
    """语义判定替身：总是把第一条未匹配的 S 与第一条未匹配的 G 配对（零 API）"""

    def json(self, name, system, user):
        return {"pairs": [["S0", "G0"]]}


class ScorerTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, g_ev, g_cl, s_cl, s_ev=None, judge=None, tag="t"):
        gd, sd = self.root / f"gold_{tag}", self.root / f"sub_{tag}"
        gd.mkdir()
        sd.mkdir()
        if s_ev is None:
            s_ev = [f for q in s_cl for side in ("supporting_facts", "conflicting_facts") for f in q[side]]
        for d, name, obj in (
            (gd, "evidence_samples.json", g_ev),
            (gd, "conclusions.json", g_cl),
            (sd, "evidence.json", s_ev),
            (sd, "conclusions.json", s_cl),
        ):
            (d / name).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
        return score(gd, sd, judge)

    def test_extra_conflicts_on_zero_gold_question_lower_pooled_precision(self):
        g_ev = [_gev("g1", "d1#p1"), _gev("g2", "d1#p2"), _gev("g3", "d1#p3")]
        g_cl = [
            _q("q_001", conf=[_gfact("g1", "d1#p1"), _gfact("g2", "d1#p2")]),
            _q("q_002", sup=[_gfact("g3", "d1#p3")]),  # 标准冲突 0 条
        ]
        s_cl = [
            _q("q_001", conf=[_sfact("s1", "d1#p1"), _sfact("s2", "d1#p2")]),
            _q(
                "q_002",
                sup=[_sfact("s3", "d1#p3", "q_002")],
                conf=[_sfact("s4", "d2#p8", "q_002"), _sfact("s5", "d2#p9", "q_002")],
            ),
        ]
        s = self._run(g_ev, g_cl, s_cl)

        conf, legacy = s["conflicting"], s["conflicting_weighted_legacy"]
        self.assertEqual((conf["P"], conf["R"]), (0.5, 1.0))  # 2 / 4 提交，2 / 2 标准
        self.assertEqual(conf["counts"], {"hit_pred": 2, "pred": 4, "hit_gold": 2, "gold": 2})
        self.assertEqual(conf["points_of_13"], 7)  # R ≥ 0.80 得 7，P < 0.55 得 0
        self.assertEqual((legacy["P"], legacy["R"], legacy["points_of_13"]), (1.0, 1.0, 13))  # 旧口径虚高
        q2 = conf["per_question"][1]
        self.assertEqual((q2["question_id"], q2["pred"], q2["gold"], q2["hit"]), ("q_002", 2, 0, 0))
        self.assertEqual(
            s["exact_match_points_of_32"], s["evidence"]["points_of_7"] + s["supporting"]["points_of_12"] + 7
        )

    def test_duplicate_gold_entries_by_para_vs_by_entry(self):
        # 同一段 d20#p1 以 3 个 fact_id 列出（仿柬泰 q_003 冲突侧），另有一段 d23#p2
        g_ev = [_gev("g1", "d20#p1"), _gev("g2", "d20#p1"), _gev("g3", "d20#p1"), _gev("g4", "d23#p2")]
        g_cl = [_q("q_001", conf=[_gfact(f["fact_id"], f["para_id"]) for f in g_ev])]

        s = self._run(g_ev, g_cl, [_q("q_001", conf=[_sfact("s1", "d20#p1")])], tag="a")
        bp, be = s["counting"]["by_para"], s["counting"]["by_entry"]
        self.assertEqual((bp["conflicting"]["P"], bp["conflicting"]["R"]), (1.0, 0.5))
        self.assertEqual((be["conflicting"]["P"], be["conflicting"]["R"]), (1.0, 0.75))
        self.assertEqual((bp["evidence"]["R"], be["evidence"]["R"]), (0.5, 0.75))
        # 得分用按段口径
        self.assertEqual((s["conflicting"]["P"], s["conflicting"]["R"]), (1.0, 0.5))
        self.assertEqual(s["conflicting"]["points_of_13"], bp["conflicting"]["points_of_13"])

        s = self._run(g_ev, g_cl, [_q("q_001", conf=[_sfact("s1", "d23#p2")])], tag="b")
        self.assertEqual(s["counting"]["by_para"]["conflicting"]["R"], 0.5)
        self.assertEqual(s["counting"]["by_entry"]["conflicting"]["R"], 0.25)

        # 提交侧同段重复：按段 P = 1/2，按条目 P = 2/3
        sub = [_q("q_001", conf=[_sfact("s1", "d20#p1"), _sfact("s2", "d20#p1"), _sfact("s3", "d9#p9")])]
        s = self._run(g_ev, g_cl, sub, tag="c")
        self.assertEqual(s["counting"]["by_para"]["conflicting"]["P"], 0.5)
        self.assertEqual(s["counting"]["by_entry"]["conflicting"]["P"], 0.667)
        self.assertEqual(s["counting"]["by_para"]["evidence"]["P"], 0.5)
        self.assertEqual(s["counting"]["by_entry"]["evidence"]["P"], 0.667)

    def test_supporting_unchanged_from_legacy_weighting(self):
        g_ev = [
            _gev("a1", "d1#p1"),
            _gev("a2", "d1#p2"),
            _gev("a3", "d1#p3"),
            _gev("a4", "d1#p4"),
            _gev("a5", "d1#p4"),  # 与 a4 同段
            _gev("c1", "d2#p1"),
        ]
        g_cl = [
            _q(
                "q_001",
                sup=[_gfact(f, f"d1#p{i}") for i, f in ((1, "a1"), (2, "a2"), (3, "a3"))],
                conf=[_gfact("c1", "d2#p1")],
            ),
            _q("q_002", sup=[_gfact("a4", "d1#p4"), _gfact("a5", "d1#p4")]),
            _q("q_003"),
        ]
        s_cl = [
            _q(
                "q_001",
                sup=[_sfact("s1", "d1#p1"), _sfact("s2", "d1#p2"), _sfact("s3", "d9#p1"), _sfact("s4", "d9#p2")],
            ),
            _q("q_002", sup=[_sfact("s5", "d1#p4", "q_002")]),
            _q("q_003", sup=[_sfact("s6", "d1#p5", "q_003")]),
        ]
        s = self._run(g_ev, g_cl, s_cl)

        # 旧实现：逐题 P/R 按标准段数加权 —— q1 (0.5, 2/3, w=3)，q2 (1, 1, w=1)，q3 (0, 0, w=0)
        sup = s["supporting"]
        self.assertEqual((sup["P"], sup["R"]), (0.625, 0.75))
        self.assertEqual(sup["points_of_12"], 4)  # R ≥ 0.70 得 4，P < 0.70 得 0
        self.assertEqual(
            [(q["question_id"], q["P"], q["R"], q["pred"], q["gold"], q["hit"]) for q in sup["per_question"]],
            [("q_001", 0.5, 0.667, 4, 3, 2), ("q_002", 1.0, 1.0, 1, 1, 1), ("q_003", 0.0, 0.0, 1, 0, 0)],
        )
        self.assertEqual(s["counting"]["by_para"]["supporting"], {"P": 0.625, "R": 0.75, "points_of_12": 4})
        # 按条目：q2 标准 2 条全召回、权重 2 —— P = (1.5 + 2) / 5，R = (2 + 2) / 5
        be = s["counting"]["by_entry"]["supporting"]
        self.assertEqual((be["P"], be["R"]), (0.7, 0.8))

    def test_semantic_path_uses_pooled_conflicts(self):
        g_ev = [_gev("g1", "d1#p1"), _gev("g2", "d1#p2")]
        g_cl = [_q("q_001", conf=[_gfact("g1", "d1#p1")]), _q("q_002", sup=[_gfact("g2", "d1#p2")])]
        s_cl = [
            _q("q_001", conf=[_sfact("s1", "d5#p5")]),  # 与 g1 不同段，由语义判定配上
            _q("q_002", conf=[_sfact("s2", "d6#p6", "q_002"), _sfact("s3", "d6#p7", "q_002")]),
        ]
        s = self._run(g_ev, g_cl, s_cl, judge=FakeJudge())
        self.assertEqual(s["matching"], "精确+语义")
        self.assertEqual((s["conflicting"]["P"], s["conflicting"]["R"]), (0.333, 1.0))
        self.assertEqual(s["conflicting_weighted_legacy"]["P"], 1.0)

    def test_return_keys_used_by_valid_and_new_keys(self):
        g_ev = [_gev("g1", "d1#p1")]
        s = self._run(g_ev, [_q("q_001", sup=[_gfact("g1", "d1#p1")])], [_q("q_001", sup=[_sfact("s1", "d1#p1")])])
        self.assertTrue({"P", "R", "F1", "points_of_7"} <= set(s["evidence"]))
        for k in ("supporting", "conflicting"):
            self.assertTrue({"P", "R"} <= set(s[k]))
        self.assertIn("points_of_12", s["supporting"])
        self.assertIn("points_of_13", s["conflicting"])
        self.assertIn("per_question", s["conflicting"])
        self.assertIn("exact_match_points_of_32", s)
        self.assertEqual(s["matching"], "仅精确")
        self.assertTrue({"P", "R", "points_of_13"} <= set(s["conflicting_weighted_legacy"]))
        self.assertEqual(set(s["counting"]), {"by_para", "by_entry"})
        for mode in s["counting"].values():
            self.assertTrue({"P", "R", "F1"} <= set(mode["evidence"]))
            for k in ("supporting", "conflicting"):
                self.assertTrue({"P", "R"} <= set(mode[k]))


if __name__ == "__main__":
    unittest.main()
