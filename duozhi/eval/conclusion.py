"""
结论一致性自评：用大模型把系统结论与标准结论逐题比对，标注 一致 / 部分一致 / 不一致（对应评分标准 2.3 结论一致性）。
用法：python -m duozhi.eval.conclusion <样例集根目录> <运行输出根目录>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from duozhi.llm import get_llm

PROMPT = """你是评测员。比较"系统结论"与"标准结论"对同一问题的回答。
判定标准：
- 一致：核心判断（谁更站得住 / 不可判定 / 并存）与标准相同，关键依据不冲突
- 部分一致：核心判断方向相同，但遗漏关键限定、或在标准认为不可判定的子问题上选了边、或有与标准相悖的次要断言
- 不一致：核心判断不同（例如标准判不可判定而系统选了边，或选了相反的一边）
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
    (Path(out) / "conclusion_judge.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
