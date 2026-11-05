"""
补充自评（样例集）：评分标准 2.2.2 字段准确率、需求书"证据确实支撑率"、"高置信结论正确率"，
另报实体 F1 及其可达上限（标准实体不少在原文里找不到）、置信度校准（Brier / AUROC / 风险-覆盖曲线）。
用法：python -m duozhi.eval.extra <样例集根目录> <运行输出根目录>
需先对该输出跑过 duozhi.eval.conclusion（高置信正确率要用其结论判定）。
"""

from __future__ import annotations

import json
import sys
import unicodedata
from pathlib import Path

from duozhi.deterministic import claim_tier
from duozhi.eval.stats import auroc, brier, risk_coverage, wilson
from duozhi.llm import get_llm, pmap

FIELD_JUDGE = """你是评测员，按评分标准逐字段判断"提交值"是否与"标准值"一致（语义一致即可，不要求文字相同）：
- 时间：与标准值一致；标准值为空（原文无明确时间）而提交填了，判错
- 主体：主体正确，发布方与当事方不可混淆
- 地点：地点层级正确（国别/省份/具体点位不失真）；标准值为空时提交也应为空或无实质地点
- 数值口径：统计型事实必须写明统计主体与范围；标准值为空且提交为空判对；该填未填或填错判错
输出 {"时间":true/false,"主体":true/false,"地点":true/false,"数值口径":true/false,"why":"一句话"}"""

SUPPORT_JUDGE = """你是情报分析师。判断给出的证据段落是否"确实支撑"结论中的断言：
- yes：段落内容直接支持结论的某个核心断言或其依据
- partial：只支撑结论的次要部分，或需要结合其他材料
- no：与结论无关，或与结论相矛盾
输出 {"label":"yes|partial|no","why":"一句话"}"""


def _ent_ok(sub, gold) -> bool:
    """实体集合比对：准确率与召回率均 ≥0.8（包含关系视为同一实体）"""
    s, g = [x for x in sub if x], [x for x in gold if x]
    if not g:
        return not s
    if not s:
        return False
    same = lambda a, b: a == b or a in b or b in a  # noqa: E731
    p = sum(any(same(a, b) for b in g) for a in s) / len(s)
    r = sum(any(same(b, a) for a in s) for b in g) / len(g)
    return p >= 0.8 and r >= 0.8


def _norm(x) -> str:
    """实体/原文规范化：全角转半角、英文小写、去掉空白与标点（Unicode 类别 P*，含中英文常见标点）"""
    out = []
    for ch in str(x or ""):
        o = ord(ch)
        if o == 0x3000:
            continue
        if 0xFF01 <= o <= 0xFF5E:
            ch = chr(o - 0xFEE0)
        if ch.isspace() or unicodedata.category(ch).startswith("P"):
            continue
        out.append(ch.lower())
    return "".join(out)


def _same(a: str, b: str) -> bool:
    return a == b or a in b or b in a


def _f1(s: list, g: list) -> float:
    """已规范化的实体列表算 F1（包含关系视为同一实体，口径同 _ent_ok）；两边都为空算 1，只一边为空算 0"""
    if not g or not s:
        return 1.0 if not g and not s else 0.0
    p = sum(any(_same(a, b) for b in g) for a in s) / len(s)
    r = sum(any(_same(b, a) for a in s) for b in g) / len(g)
    return 2 * p * r / (p + r) if p + r else 0.0


def _ent_f1(sub, gold) -> float:
    """单条证据：提交实体与标准实体的 F1（先规范化，规范化后为空的实体丢弃）"""
    s = list(dict.fromkeys(y for y in map(_norm, sub or []) if y))
    g = list(dict.fromkeys(y for y in map(_norm, gold or []) if y))
    return _f1(s, g)


def _ent_f1_achievable(sub, gold, quotes) -> tuple:
    """单条证据的可达上限：只保留能在原文（quotes 里任一段）中找到的标准实体再算 F1。
    返回 (F1 或 None, 标准实体数, 其中原文可找到数)；标准实体全部找不到时 F1 为 None（该条从分母剔除）。
    只匹配到被剔除标准实体的提交实体同样不计（既不算对也不算错），否则剔除标准实体会反过来压低准确率。"""
    s = list(dict.fromkeys(y for y in map(_norm, sub or []) if y))
    g = list(dict.fromkeys(y for y in map(_norm, gold or []) if y))
    qs = [q for q in map(_norm, quotes) if q]
    keep = [b for b in g if any(b in q for q in qs)]
    drop = [b for b in g if b not in keep]
    if g and not keep:
        return None, len(g), 0
    s = [a for a in s if any(_same(a, b) for b in keep) or not any(_same(a, b) for b in drop)]
    return _f1(s, keep), len(g), len(keep)


def _calibration(confs: list) -> dict:
    """置信度校准：标签 一致=1、其余=0，分数用结论置信度 score；没有结论判定的题不计入"""
    lab = [c for c in confs if c.get("label") is not None]
    sc = [float(c["score"]) for c in lab]
    y = [1 if c["label"] == "一致" else 0 for c in lab]
    return {
        "n": len(lab),
        "n_unlabeled": len(confs) - len(lab),
        "n_positive": sum(y),
        "brier": brier(sc, y),
        "auroc": auroc(sc, y),
        "risk_coverage": risk_coverage(sc, y),
    }


def main(root: str, out: str, judge=None):
    judge = judge or get_llm("judge")
    concl = {
        (r["topic"], r["question_id"]): r
        for r in json.loads((Path(out) / "conclusion_judge.json").read_text(encoding="utf-8"))
    }
    report = {"fields": {}, "support": {}, "confidence": []}
    f_tot = {k: [0, 0] for k in ("时间", "主体", "地点", "数值口径", "entities")}
    # 实体 F1（逐条平均）与可达上限；ent_g = [标准实体总数, 其中原文可找到数]
    ent_f1, ent_ach, ent_excl, ent_g = [], [], 0, [0, 0]
    s_tot = {"yes": 0, "partial": 0, "no": 0}
    for td in sorted(Path(root).iterdir()):
        od = Path(out) / td.name
        if not (od / "evidence.json").exists():
            continue
        gold = {
            (e["doc_id"], e["para_id"]): e
            for e in json.loads((td / "evidence_samples.json").read_text(encoding="utf-8"))
        }
        sub = json.loads((od / "evidence.json").read_text(encoding="utf-8"))
        # 1) 字段准确率：在精确命中的证据上逐字段比对
        pairs = [(s, gold[(s["doc_id"], s["para_id"])]) for s in sub if (s["doc_id"], s["para_id"]) in gold]

        def jf(pr):
            s, g = pr
            ga, sa = g.get("argument", {}), s.get("argument", {})
            u = "\n".join(
                f"{k}：标准值「{ga.get(k, '')}」 提交值「{sa.get(k, '')}」"
                for k in ("时间", "主体", "地点", "数值口径")
            )
            return judge.json("fieldjudge", FIELD_JUDGE, f"证据：{g.get('fact_des', '')}\n{u}")

        res = pmap(jf, pairs)
        for (s, g), r in zip(pairs, res, strict=True):
            for k in ("时间", "主体", "地点", "数值口径"):
                f_tot[k][0] += bool(r.get(k))
                f_tot[k][1] += 1
            f_tot["entities"][0] += _ent_ok(s.get("entities", []), g.get("entities", []))
            f_tot["entities"][1] += 1
            ent_f1.append(_ent_f1(s.get("entities", []), g.get("entities", [])))
            fa, ng, nk = _ent_f1_achievable(
                s.get("entities", []), g.get("entities", []), [g.get("quote") or "", s.get("quote") or ""]
            )
            ent_g[0] += ng
            ent_g[1] += nk
            if fa is None:
                ent_excl += 1
            else:
                ent_ach.append(fa)
        # 2) 证据确实支撑率：结论 × 每条支撑证据
        conc = json.loads((od / "conclusions.json").read_text(encoding="utf-8"))
        by_key = {(e["doc_id"], e["para_id"]): e for e in sub}
        jobs = []
        for q in conc:
            for f in q.get("supporting_facts", []):
                e = by_key.get((f["doc_id"], f.get("para_id") or f.get("_para_id")), f)
                jobs.append((q, e))
        sres = pmap(
            lambda j: judge.json(
                "supjudge",
                SUPPORT_JUDGE,
                f"问题：{j[0]['question']}\n结论：{j[0]['conclusion']}\n\n证据段落：{(j[1].get('quote') or '')[:600]}",
            ),
            jobs,
        )
        for r in sres:
            s_tot[r.get("label", "no")] = s_tot.get(r.get("label", "no"), 0) + 1
        # 3) 高置信结论正确率
        confs = json.loads((od / "confidence.json").read_text(encoding="utf-8"))
        for c in confs:
            lab = concl.get((td.name, c["question_id"]), {}).get("label")
            report["confidence"].append(
                {
                    "topic": td.name,
                    "question_id": c["question_id"],
                    "score": c["conclusion_confidence"]["score"],
                    # 按当前分档规则用分数与独立来源数重算，旧运行结果（门槛上线前）也能直接比较
                    "tier": claim_tier(
                        c["conclusion_confidence"]["score"],
                        (c["conclusion_confidence"].get("terms") or {}).get("n_independent_sources", 0),
                    )[0],
                    "tier_stored": c["conclusion_confidence"].get("tier"),
                    "label": lab,
                }
            )
    n_sup = sum(s_tot.values())
    report["fields"] = {k: round(a / b, 3) if b else None for k, (a, b) in f_tot.items()}
    report["fields"]["n_matched"] = f_tot["时间"][1]
    report["fields"]["Field_acc"] = round(sum(a / b for a, b in f_tot.values() if b) / len(f_tot), 3)
    # 实体：entities 为旧口径通过率（P、R 都 ≥0.8 才算对，保留以便对比，Field_acc 仍用它）；
    # entities_f1 为逐条 F1 平均；_achievable 只保留原文 quote 里找得到的标准实体，标准实体全部找不到的条目剔除
    report["fields"].update(
        {
            "entities_f1": round(sum(ent_f1) / len(ent_f1), 3) if ent_f1 else None,
            "entities_f1_achievable": round(sum(ent_ach) / len(ent_ach), 3) if ent_ach else None,
            "entities_f1_achievable_n": len(ent_ach),
            "entities_f1_achievable_excluded": ent_excl,
            "entities_gold_in_quote_rate": round(ent_g[1] / ent_g[0], 3) if ent_g[0] else None,
        }
    )
    report["support"] = {
        **s_tot,
        "yes_rate": round(s_tot["yes"] / n_sup, 3) if n_sup else None,
        "yes_rate_95CI": wilson(s_tot["yes"], n_sup),
        "yes_or_partial_rate": round((s_tot["yes"] + s_tot["partial"]) / n_sup, 3) if n_sup else None,
    }
    # 高置信正确率附 95% Wilson 区间与覆盖率（进入该档的题占比）：只放 1 题进高档也能 100%，必须同时看覆盖率
    confs_all = report["confidence"]
    n_all = len(confs_all)

    def bucket(hi, lo):
        k_hi = sum(c["label"] == "一致" for c in hi)
        k_lo = sum(c["label"] == "一致" for c in lo)
        return {
            "n_high": len(hi),
            "acc_high": round(k_hi / len(hi), 3) if hi else None,
            "acc_high_95CI": wilson(k_hi, len(hi)),
            "coverage_high": round(len(hi) / n_all, 3) if n_all else None,
            "n_low": len(lo),
            "acc_low": round(k_lo / len(lo), 3) if lo else None,
        }

    for th in (0.85, 0.8, 0.7):
        report[f"conf_ge_{th}"] = bucket(
            [c for c in confs_all if c["score"] >= th], [c for c in confs_all if c["score"] < th]
        )
    # 按档位统计（"高"档：C ≥ 0.85 且独立来源 ≥2，见 deterministic.claim_tier）：答辩口径的"高置信结论正确率"取这一项
    report["conf_tier_high"] = bucket(
        [c for c in confs_all if c.get("tier") == "高"], [c for c in confs_all if c.get("tier") != "高"]
    )
    # 校准（e3）：分数能否把对的题排在错的题前面；risk_coverage 为逐题累计的 [覆盖率, 正确率]
    report["calibration"] = cal = _calibration(confs_all)
    print(
        json.dumps(
            {k: v for k, v in report.items() if k not in ("confidence", "calibration")}, ensure_ascii=False, indent=1
        )
    )
    print("各题置信度：", [(c["topic"][:4], c["question_id"], c["score"], c["label"]) for c in report["confidence"]])
    print(
        f"校准（标签 一致=1、其余=0；分数=存档结论置信度）：n={cal['n']}（一致 {cal['n_positive']}）"
        f" Brier={cal['brier']} AUROC={cal['auroc']}"
    )
    (Path(out) / "eval_extra.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
