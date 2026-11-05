"""离线实验：给"找对立面"单独加一道检索，看能否把冲突检出/召回拉起来。

不跑全量流水线；用现有候选池 + 系统自己的结论，让模型专门找 conflict，再与标准答案对照（只作参考）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from duozhi.llm import get_llm  # noqa: E402

FIND_CONFLICT = """你是"反方检索员"。系统已就这个问题给出结论。请从候选段落中找出**所有与结论不同的那一方**，最多 {k} 条。只要段落的主张、数字、时点、口径、定性与结论不一致就列入，宁可多列，不要因为证据力弱而漏掉；若确实少于 {k} 条，就在 why 里逐条说明其余候选为何不构成对立。

什么算对立面：
- 主张、转述或报道了结论中被排除、被否定的说法；
- 给出的数字、时点、统计口径与结论采用的不同（含早期版本、被更正的旧数字）；
- 结论判"不可判定/并存"时，对其中某一方给出确定性断言或预测的段落；
- 对同一事实给出相反定性（性质、范围、效果、责任归属）。

不算对立面：只讲背景、只与话题相关、讲的是另一件事实的段落。

没有对立面就输出空列表，并在 why 里说明为什么确实没有。
输出 {{"conflicts":[{{"para_id":"…","why":"对立点是什么，一句话"}}]}}"""


def main() -> None:
    topic = next(p for p in Path("data/新选题").iterdir() if p.name.startswith("罗马仕"))
    run = next(p for p in Path("runs/new-topics-v1").iterdir() if p.name.startswith("罗马仕"))
    gold = {q["question_id"]: q for q in json.loads((topic / "conclusions.json").read_text(encoding="utf-8"))}
    mine = json.loads((run / "conclusions.json").read_text(encoding="utf-8"))
    cands = json.loads((run / "evidence_candidates.json").read_text(encoding="utf-8"))
    llm = get_llm("selector")

    by_q: dict[str, dict] = {}
    for c in cands:
        by_q.setdefault(c.get("question_id"), {})[(c["doc_id"], c.get("para_id"))] = c

    for q in mine:
        qid = q["question_id"]
        pool = list(by_q.get(qid, {}).values())[:60]
        body = "\n\n".join(f"[{c.get('para_id')}] {(c.get('fact_des') or '')[:110]}" for c in pool)
        body = f"问题：{q['question']}\n\n结论：{q['conclusion']}\n\n候选段落：\n{body}"
        try:
            r = llm.json("findconflict", FIND_CONFLICT.format(k=int(sys.argv[1]) if len(sys.argv) > 1 else 5), body)
            picked = [p.get("para_id") for p in (r.get("conflicts") or []) if isinstance(p, dict)]
        except Exception as e:  # noqa: BLE001
            print(qid, "调用失败", str(e)[:60])
            picked = []
        g = gold.get(qid, {})
        gold_ids = {f.get("para_id") for f in g.get("conflicting_facts", [])}
        hit = [p for p in picked if p in gold_ids]
        print(f"{qid}: 找出 {len(picked)} 条 -> {picked}")
        print(f"      标准冲突 {len(gold_ids)} 条，命中 {len(hit)} 条 {hit}")


if __name__ == "__main__":
    main()
