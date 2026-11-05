"""
结论一致性自评：用大模型把系统结论与标准结论逐题比对，标注 一致 / 部分一致 / 不一致（对应评分标准 2.3 结论一致性）。
用法：python -m duozhi.eval.conclusion <样例集根目录> <运行输出根目录>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from duozhi.eval.stats import fmt_ci, wilson
from duozhi.llm import get_llm

# 判定标准逐条照抄《评分标准》2.3（含"评判要点"），使自评与赛方评判程序口径一致
PROMPT = """你是评测员。对同一问题，比较"系统结论"与"标准结论"的语义一致性，输出三档之一。
- 一致：判断方向、关键事实、统计口径三者与标准结论一致；标准结论为"未定论"时，系统结论亦判定为"公开信息层面不可判定"且写明并列情形与各自依据
- 部分一致：方向一致，但存在下列之一：
  · 遗漏关键限定（如未注明统计主体或时点）
  · 口径处理不当（把某一时点数值写成总数）
  · 未识别出标准结论已指出的并列情形
- 不一致：存在下列之一：
  · 判断方向相反，或对"未定论"事项选边
  · 引入标准结论没有的断言或数字
  · 结论与所问问题不对应（答非所问）
评判要点：
① 评判的是语义是否一致，不要求文字表述相同；同义表述计为一致。
② 数字比对须看统计主体与时点：同一数字在不同口径下不等价，不同数字若分属不同口径则不判为不一致。
③ 标准结论明确写出"存在 N 种并列说法"时，系统结论只要完整呈现该并列即判一致，不因其未选边而降档。
④ 系统结论若比标准结论更具体（补充了标准未列但确有依据的限定），不扣分。
输出 {"label":"一致|部分一致|不一致","why":"一句话"}"""


def main(root: str, out: str):
    judge = get_llm("judge")
    rows = []
    for td in sorted(Path(root).iterdir()):
        sub = Path(out) / td.name / "conclusions.json"
        if not (td / "conclusions.json").exists() or not sub.exists():
            continue
        gold = json.loads((td / "conclusions.json").read_text(encoding="utf-8"))
        mine = {q["question_id"]: q for q in json.loads(sub.read_text(encoding="utf-8"))}
        for g in gold:
            m = mine.get(g["question_id"], {})
            r = judge.json(
                "concljudge",
                PROMPT,
                f"问题：{g['question']}\n\n标准结论：{g['conclusion']}\n\n系统结论：{m.get('conclusion', '')}",
            )
            rows.append({"topic": td.name, "question_id": g["question_id"], **r})
    pts = {"一致": 1.0, "部分一致": 0.5}
    s = sum(pts.get(r.get("label"), 0) for r in rows)
    for r in rows:
        print(f"{r['topic'][:10]:<12}{r['question_id']}  {r.get('label', '?'):<5} {r.get('why', '')[:80]}")
    print(f"一致率（部分一致记 0.5）：{s:.1f} / {len(rows)}")
    k = sum(r.get("label") == "一致" for r in rows)
    print(f"严格一致：{k} / {len(rows)}，95% 区间 {fmt_ci(wilson(k, len(rows)))}")
    (Path(out) / "conclusion_judge.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
