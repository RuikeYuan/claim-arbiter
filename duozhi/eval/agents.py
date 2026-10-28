"""
逐个智能体的质量报告（样例集）：从一次运行的 trace.json 中取出各环节的中间结果，与标准答案比对。
用法：python -m duozhi.eval.agents <样例集根目录> <运行输出根目录>
输出：<运行输出根目录>/agents_report.json，并打印汇总表。

- 初筛：标准证据所在段落进入初筛命中的比例
- 抽取：标准证据所在段落进入挑选员候选（初筛 + 抽取之后）的比例
- 挑选员：标准支撑 / 冲突证据所在段落被标成什么（按 para_id 精确对应，不含语义匹配）
- 仲裁者 / 校准员：校准前、后的结论分别做一致性评判（评判标准同 duozhi.eval.conclusion，即评分标准 2.3）
- 审校员：校准前审校员是否报出越界风险，与校准前结论是否"一致"的对应关系
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

from duozhi.eval.conclusion import PROMPT as CONCL_PROMPT
from duozhi.eval.scorer import _resolve_fact_paras
from duozhi.llm import get_llm, pmap
from duozhi.pipeline import TopicRun

PTS = {"一致": 1.0, "部分一致": 0.5}


def _risky(review: dict | None) -> bool:
    return any(
        isinstance(r, dict) and r.get("code") in TopicRun.CALIBRATE_RISKS and r.get("severity") in ("high", "medium")
        for r in (review or {}).get("risks", [])
    )


def main(root: str, out: str):
    judge = get_llm("judge")
    root, out = Path(root), Path(out)
    stage = Counter()
    sel = {"support": Counter(), "conflict": Counter()}
    rows = []
    for td in sorted(p for p in root.iterdir() if (p / "evidence_samples.json").exists()):
        od = out / td.name
        if not (od / "trace.json").exists():
            continue
        gev = json.loads((td / "evidence_samples.json").read_text(encoding="utf-8"))
        gcl = json.loads((td / "conclusions.json").read_text(encoding="utf-8"))
        _resolve_fact_paras(gcl, gev)
        tr = json.loads((od / "trace.json").read_text(encoding="utf-8"))
        hits = {(h.get("question_id"), h.get("para_id")) for h in tr.get("screen_hits") or [] if isinstance(h, dict)}
        dl = tr["deliberation"]
        delib = dl if isinstance(dl, list) else list(dl.values())
        for gq, q in zip(gcl, delib, strict=False):
            qid, arb = gq["question_id"], q["arbiter"]
            labels = {it.get("para_id"): it.get("label") for it in arb.get("selector_items") or []}
            for side in ("supporting_facts", "conflicting_facts"):
                key = "support" if side == "supporting_facts" else "conflict"
                for f in gq.get(side, []):
                    pid = f.get("para_id")
                    stage["标准证据"] += 1
                    stage["初筛命中"] += (qid, pid) in hits
                    stage["进入候选"] += pid in labels
                    if pid in labels:
                        sel[key][labels[pid] or "?"] += 1
            cal = arb.get("calibration") or {}
            rows.append(
                {
                    "topic": td.name,
                    "question_id": qid,
                    "question": gq["question"],
                    "gold": gq["conclusion"],
                    "final": arb.get("conclusion", ""),
                    "before": cal.get("before") or arb.get("conclusion", ""),
                    "calibrated": bool(cal.get("before")),
                    "risky": _risky(arb.get("review_before_calibration") or arb.get("review")),
                }
            )

    def jdg(text, r):
        return judge.json(
            "concljudge", CONCL_PROMPT, f"问题：{r['question']}\n\n标准结论：{r['gold']}\n\n系统结论：{text}"
        ).get("label")

    finals = pmap(lambda r: jdg(r["final"], r), rows)
    befores = pmap(lambda r: jdg(r["before"], r) if r["calibrated"] else None, rows)
    for r, f, b in zip(rows, finals, befores, strict=True):
        r["label_final"], r["label_before"] = f, (b if r["calibrated"] else f)
    n = len(rows)
    trans = Counter(f"{r['label_before']}→{r['label_final']}" for r in rows if r["calibrated"])
    rev = Counter(f"{'报风险' if r['risky'] else '无风险'}/{r['label_before']}" for r in rows)
    report = {
        "初筛": {"标准证据": stage["标准证据"], "初筛命中率": round(stage["初筛命中"] / max(1, stage["标准证据"]), 3)},
        "抽取": {"进入候选率": round(stage["进入候选"] / max(1, stage["标准证据"]), 3)},
        "挑选员": {"标准支撑被标为": dict(sel["support"]), "标准冲突被标为": dict(sel["conflict"])},
        "仲裁者（校准前）": {"结论一致率": round(sum(PTS.get(r["label_before"], 0) for r in rows) / max(1, n), 3)},
        "校准员": {
            "校准题数": sum(r["calibrated"] for r in rows),
            "前→后": dict(trans),
            "最终一致率": round(sum(PTS.get(r["label_final"], 0) for r in rows) / max(1, n), 3),
        },
        "审校员": {"风险/校准前判定": dict(rev)},
        "questions": rows,
    }
    (out / "agents_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "questions"}, ensure_ascii=False, indent=1))
    for r in rows:
        if r["calibrated"]:
            print(f"[校准] {r['topic'][:8]} {r['question_id']} {r['label_before']}→{r['label_final']}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
