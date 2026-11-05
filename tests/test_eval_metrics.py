"""自评指标：校准（Brier / AUROC / 风险-覆盖）、实体 F1 与可达上限、有效率漏判重问。全部离线，裁判用桩对象。

运行：python -m unittest discover tests
"""

import contextlib
import csv
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from duozhi.eval import extra, valid
from duozhi.eval.extra import _calibration, _ent_f1, _ent_f1_achievable, _ent_ok, _norm
from duozhi.eval.stats import auroc, brier, risk_coverage, wilson


class StatsTest(unittest.TestCase):
    def test_brier(self):
        self.assertAlmostEqual(brier([0.9, 0.2], [1, 0]), 0.025)
        self.assertEqual(brier([1.0, 0.0], [True, False]), 0.0)
        self.assertEqual(brier([0.5] * 4, [1, 0, 1, 0]), 0.25)
        self.assertIsNone(brier([], []))
        with self.assertRaises(ValueError):
            brier([0.5], [1, 0])

    def test_auroc_ordering(self):
        self.assertEqual(auroc([0.9, 0.8, 0.3, 0.1], [1, 1, 0, 0]), 1.0)
        self.assertEqual(auroc([0.1, 0.3, 0.8, 0.9], [1, 1, 0, 0]), 0.0)

    def test_auroc_ties_count_half(self):
        self.assertEqual(auroc([0.5, 0.5], [1, 0]), 0.5)
        # 正例 {0.9, 0.8}、负例 {0.8, 0.3}：四对中三对正例更高、一对并列 → 3.5 / 4
        self.assertEqual(auroc([0.9, 0.8, 0.8, 0.3], [1, 1, 0, 0]), 0.875)

    def test_auroc_single_class_is_none(self):
        self.assertIsNone(auroc([0.9, 0.4], [1, 1]))
        self.assertIsNone(auroc([0.9, 0.4], [0, 0]))
        self.assertIsNone(auroc([], []))

    def test_risk_coverage(self):
        # 按分数从高到低：0.9(对) 0.5(错) 0.2(错)
        self.assertEqual(
            risk_coverage([0.2, 0.9, 0.5], [0, 1, 0]),
            [[0.333, 1.0], [0.667, 0.5], [1.0, 0.333]],
        )
        # 并列保持输入顺序
        self.assertEqual(risk_coverage([0.5, 0.5], [0, 1]), [[0.5, 0.0], [1.0, 0.5]])
        self.assertEqual(risk_coverage([], []), [])

    def test_calibration_labels(self):
        confs = [
            {"score": 0.9, "label": "一致"},
            {"score": 0.6, "label": "部分一致"},
            {"score": 0.3, "label": "不一致"},
            {"score": 0.8, "label": None},  # 无结论判定：不计入
        ]
        cal = _calibration(confs)
        self.assertEqual((cal["n"], cal["n_unlabeled"], cal["n_positive"]), (3, 1, 1))
        self.assertEqual(cal["auroc"], 1.0)
        self.assertEqual(cal["brier"], round((0.01 + 0.36 + 0.09) / 3, 4))
        self.assertEqual(cal["risk_coverage"][0], [0.333, 1.0])


class EntityMetricTest(unittest.TestCase):
    def test_norm(self):
        self.assertEqual(_norm("Ｂａｉｄｕ， 百度！"), "baidu百度")
        self.assertEqual(_norm("“吉隆口岸”（西藏）"), "吉隆口岸西藏")
        self.assertEqual(_norm("AI-171"), "ai171")
        self.assertEqual(_norm(None), "")

    def test_f1_partial_credit(self):
        sub, gold = ["吉隆口岸", "泥石流", "无关"], ["吉隆口岸", "高位冰岩崩"]
        self.assertFalse(_ent_ok(sub, gold))  # 旧口径：全有或全无
        self.assertAlmostEqual(_ent_f1(sub, gold), 0.4)  # P = 1/3，R = 1/2

    def test_f1_containment_and_normalization(self):
        self.assertEqual(_ent_f1(["冰岩崩"], ["高位冰岩崩"]), 1.0)
        self.assertEqual(_ent_f1(["ＡＩ１７１ 航班"], ["ai171航班"]), 1.0)
        self.assertEqual(_ent_f1(["吉隆口岸", "吉隆口岸 "], ["吉隆口岸"]), 1.0)  # 规范化后去重

    def test_f1_empty_sets(self):
        self.assertEqual(_ent_f1([], []), 1.0)
        self.assertEqual(_ent_f1(["x"], []), 0.0)
        self.assertEqual(_ent_f1([], ["x"]), 0.0)
        self.assertEqual(_ent_f1(["，"], []), 1.0)  # 只有标点的实体规范化后丢弃

    def test_achievable_drops_gold_not_in_quote(self):
        quote = "泥石流冲击吉隆 口岸，"
        gold = ["吉隆口岸", "中国科学院"]
        self.assertAlmostEqual(_ent_f1(["吉隆口岸"], gold), 2 / 3)
        self.assertEqual(_ent_f1_achievable(["吉隆口岸"], gold, [quote]), (1.0, 2, 1))

    def test_achievable_does_not_penalize_match_to_dropped_gold(self):
        gold = ["吉隆口岸", "成都山地所"]
        # 提交的"成都山地所"只对得上被剔除的标准实体：不算对也不算错
        self.assertEqual(_ent_f1_achievable(["吉隆口岸", "成都山地所"], gold, ["吉隆口岸"]), (1.0, 2, 1))
        # 与任何标准实体都对不上的提交实体照常算错
        f, _, _ = _ent_f1_achievable(["吉隆口岸", "无关词"], gold, ["吉隆口岸"])
        self.assertAlmostEqual(f, 2 / 3)

    def test_achievable_excluded_and_quote_union(self):
        self.assertEqual(_ent_f1_achievable(["a"], ["中国科学院", "成都"], ["吉隆口岸"]), (None, 2, 0))
        # 标准实体在提交证据的 quote 里能找到也算可达
        self.assertEqual(_ent_f1_achievable(["成都"], ["成都"], ["吉隆口岸", "四川成都"]), (1.0, 1, 1))
        # 标准实体本来就为空：不剔除，口径同 entities_f1
        self.assertEqual(_ent_f1_achievable([], [], ["x"]), (1.0, 0, 0))


# ---------- 运行目录夹具与桩裁判 ----------

TOPIC = "专题甲"
Q1, Q2 = "灾害起始时刻以哪个为准？", "冲击口岸用了多久？"


def _ev(fid, doc, para, quote, ents):
    return {
        "fact_id": fid,
        "doc_id": doc,
        "para_id": para,
        "quote": quote,
        "fact_des": quote,
        "argument": {"时间": "2026-08-26", "主体": "冰川", "地点": "吉隆口岸", "数值口径": ""},
        "entities": ents,
    }


P1 = ("fact_001", "doc_001", "doc_001#p1", "8月26日10时52分，冰岩崩冲击吉隆口岸。")
P2 = ("fact_002", "doc_001", "doc_001#p2", "官方通稿称10时30分许发生灾害。")
P3 = ("fact_003", "doc_002", "doc_002#p1", "监控记录显示10时59分泥石流抵达。")


def _fact(p):
    return {"fact_id": p[0], "doc_id": p[1], "para_id": p[2], "quote": p[3]}


def _q(qid, q, sup, con, fact):
    return {
        "question_id": qid,
        "question": q,
        "conclusion_id": "CL" + qid[-1],
        "conclusion": "以10时52分为准。",
        "supporting_facts": [fact(p) for p in sup],
        "conflicting_facts": [fact(p) for p in con],
    }


def _make_dirs(base: Path):
    """最小运行目录：样例根目录/专题/{evidence_samples,conclusions}.json，输出根目录/专题/{evidence,conclusions,confidence}.json"""
    root, out = base / "样例", base / "运行"

    def w(p: Path, obj):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")

    gold_fact = lambda p: {"fact_id": p[0], "doc_id": p[1]}  # noqa: E731
    # 标准实体："中国科学院"与"监控摄像头"在原文里找不到
    w(
        root / TOPIC / "evidence_samples.json",
        [_ev(*P1, ["吉隆口岸", "冰岩崩", "中国科学院"]), _ev(*P2, ["官方通稿"]), _ev(*P3, ["监控摄像头"])],
    )
    w(
        root / TOPIC / "conclusions.json",
        [_q("q_001", Q1, [P1, P3], [P2], gold_fact), _q("q_002", Q2, [P1], [], gold_fact)],
    )
    w(out / TOPIC / "evidence.json", [_ev(*P1, ["吉隆口岸", "冰岩崩"]), _ev(*P2, ["官方通稿"]), _ev(*P3, ["泥石流"])])
    # 提交：q_001 的 S1=fact_001、S2=fact_003、C1=fact_002；q_002 的 S1=fact_001
    w(out / TOPIC / "conclusions.json", [_q("q_001", Q1, [P1, P3], [P2], _fact), _q("q_002", Q2, [P1], [], _fact)])
    w(
        out / TOPIC / "confidence.json",
        [
            {"question_id": "q_001", "conclusion_confidence": {"score": 0.9, "terms": {"n_independent_sources": 3}}},
            {"question_id": "q_002", "conclusion_confidence": {"score": 0.4, "terms": {"n_independent_sources": 1}}},
        ],
    )
    w(
        out / "conclusion_judge.json",
        [
            {"topic": TOPIC, "question_id": "q_001", "label": "一致"},
            {"topic": TOPIC, "question_id": "q_002", "label": "不一致"},
        ],
    )
    return root, out


class StubJudge:
    """桩裁判：.json(task, system, user) 按任务返回固定结果并记录每次调用（pmap 多线程调用，加锁）"""

    def __init__(self, retry_raises=False, empty=False):
        self.calls, self.lock = [], threading.Lock()
        self.retry_raises, self.empty = retry_raises, empty

    def json(self, task, system, user, **kw):
        with self.lock:
            self.calls.append((task, user))
        if task == "semjudge":
            return {"pairs": []}
        if task == "concljudge":
            return {"label": "一致", "why": "桩"}
        if task == "fieldjudge":
            return {"时间": True, "主体": False, "地点": True, "数值口径": True, "why": "桩"}
        if task == "supjudge":
            return {"label": "yes", "why": "桩"}
        if task == "validjudge":
            if self.empty:
                return {"items": []}
            if Q1 in user:  # 首轮漏掉 S2，C1 的 verdict 乱填（视同漏判）；S1 的大写 verdict 应被规范化
                return {"items": [{"id": "S1", "verdict": "Valid", "why": "首轮"}, {"id": "C1", "verdict": "不确定"}]}
            return {"items": [{"id": "s1", "verdict": "valid", "why": "首轮"}]}
        if task == "validjudge-retry":
            if self.retry_raises:
                raise RuntimeError("桩：重问失败")
            if self.empty:
                return {}
            # 补上 S2，C1 仍缺；顺带多判了已判过的 S1，应被忽略
            return {"items": [{"id": "S2", "verdict": "partial", "why": "重问"}, {"id": "S1", "verdict": "invalid"}]}
        raise AssertionError(f"未预期的裁判任务：{task}")


class _TmpRun(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root, self.out = _make_dirs(Path(self._tmp.name))

    def tearDown(self):
        self._tmp.cleanup()


class ValidRetryTest(_TmpRun):
    def _run_main(self, judge):
        with patch("duozhi.eval.valid.get_llm", return_value=judge), contextlib.redirect_stdout(io.StringIO()):
            valid.main(str(self.root), str(self.out))
        return json.loads((self.out / "eval_valid.json").read_text(encoding="utf-8"))

    def test_retry_only_missing_ids_and_missing_reported_separately(self):
        judge = StubJudge()
        rep = self._run_main(judge)
        retries = [u for t, u in judge.calls if t == "validjudge-retry"]
        self.assertEqual(len(retries), 1)  # 只有 q_001 漏判；q_002 首轮判齐（小写 id 也认），不重问
        self.assertIn(Q1, retries[0])
        self.assertIn(valid.RETRY_NOTE, retries[0])
        self.assertIn("S2【fact_003】", retries[0])
        self.assertIn("C1【fact_002】", retries[0])
        self.assertNotIn("S1【", retries[0])  # 只问漏判的编号

        t = rep["topics"][TOPIC]
        self.assertEqual(t["validity"], {"valid": 2, "partial": 1, "invalid": 0})
        self.assertEqual((t["missing"], t["retried"]), (1, 2))
        self.assertEqual(t["missing_by_side"], {"支撑": 0, "冲突": 1})
        self.assertEqual(t["valid_rate"], 0.667)  # 旧逻辑把 C1 记 invalid，会是 2/4 = 0.5

        s = rep["summary"]
        self.assertEqual((s["missing"], s["retried"], s["n"]["证据条数"]), (1, 2, 3))
        self.assertEqual(s["有效率"], 0.667)
        self.assertEqual(s["95CI"]["有效率"], wilson(2, 3))
        self.assertIsNone(s["95CI"]["冲突有效率"])  # 唯一一条冲突证据漏判，分母为 0

        with open(self.out / "抽查表.csv", encoding="utf-8-sig") as fh:
            rows = {(r["题号"], r["fact_id"]): r for r in csv.DictReader(fh)}
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[("q_001", "fact_002")]["模型判定"], "missing")
        self.assertEqual(rows[("q_001", "fact_002")]["理由"], valid.MISSING_WHY)
        self.assertEqual(rows[("q_001", "fact_003")]["模型判定"], "partial")
        self.assertEqual(rows[("q_001", "fact_001")]["模型判定"], "valid")  # 重问里多判的 S1 不覆盖首轮

    def test_retry_failure_leaves_items_missing(self):
        r = valid._work_topic(self.root / TOPIC, self.out, StubJudge(retry_raises=True))
        self.assertEqual((r["entry"]["missing"], r["entry"]["retried"]), (2, 2))
        self.assertEqual(r["entry"]["validity"], {"valid": 2, "partial": 0, "invalid": 0})
        self.assertEqual(r["entry"]["valid_rate"], 1.0)

    def test_all_missing_does_not_crash(self):
        rep = self._run_main(StubJudge(empty=True))
        self.assertIsNone(rep["topics"][TOPIC]["valid_rate"])
        self.assertEqual((rep["summary"]["missing"], rep["summary"]["n"]["证据条数"]), (4, 0))
        self.assertIsNone(rep["summary"]["有效率"])


class ExtraReportTest(_TmpRun):
    def test_entity_and_calibration_fields(self):
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            extra.main(str(self.root), str(self.out), judge=StubJudge())
        rep = json.loads((self.out / "eval_extra.json").read_text(encoding="utf-8"))
        f = rep["fields"]
        # 三条精确命中：fact_001 F1 0.8（可达 1.0）、fact_002 1.0、fact_003 0（标准实体原文里找不到，可达口径剔除）
        self.assertEqual(f["entities"], 0.333)  # 旧口径保留
        self.assertEqual(f["entities_f1"], 0.6)
        self.assertEqual(f["entities_f1_achievable"], 1.0)
        self.assertEqual((f["entities_f1_achievable_n"], f["entities_f1_achievable_excluded"]), (2, 1))
        self.assertEqual(f["entities_gold_in_quote_rate"], 0.6)
        self.assertEqual(f["Field_acc"], 0.667)  # 仍只按 4 字段 + 旧实体通过率平均
        cal = rep["calibration"]
        self.assertEqual(cal["n"], 2)
        self.assertEqual(cal["auroc"], 1.0)
        self.assertEqual(cal["brier"], 0.085)
        self.assertEqual(cal["risk_coverage"], [[0.5, 1.0], [1.0, 0.5]])
        self.assertIn("AUROC=1.0", buf.getvalue())
