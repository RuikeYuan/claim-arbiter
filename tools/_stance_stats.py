"""统计"结论倾向"：标准选边 / 系统选边 vs 标准并列 / 系统并列。"""

import json
from pathlib import Path

PAIRS = [
    ("王虹", "data/样例集-修订", "runs/wanghong-ds"),
    ("刘翔", "data/样例集-修订", "runs/lx-latest"),
    ("巴阿", "data/新选题", "runs/entity-fix"),
    ("罗马仕", "data/新选题", "runs/new-topics-v1"),
]
HEDGE = ["不可判定", "无法判定", "并列", "并存", "不能认定为", "无法核实", "待定", "无法确认", "尚无定论"]


def hedge(text: str) -> bool:
    return any(h in (text or "") for h in HEDGE)


def find(root: str, prefix: str) -> Path:
    return next(p for p in Path(root).iterdir() if p.name.startswith(prefix))


print(f"{'专题':<8}{'题':<6}{'标准':<6}{'系统':<6}{'2.3判定':<8}")
tot = {"标准选边": 0, "标准并列": 0, "系统选边": 0, "系统并列": 0, "错位": 0}
for name, groot, rroot in PAIRS:
    gd = find(groot, name)
    sd = find(rroot, name)
    gold = {q["question_id"]: q for q in json.loads((gd / "conclusions.json").read_text(encoding="utf-8"))}
    sub = json.loads((sd / "conclusions.json").read_text(encoding="utf-8"))
    ev = json.loads((sd / "eval_valid.json").read_text(encoding="utf-8")) if (sd / "eval_valid.json").exists() else None
    labels = {}
    if ev:
        for t in ev["topics"].values():
            for c in t["conclusions"]:
                labels[c["question_id"]] = c["label"]
    for q in sub:
        qid = q["question_id"]
        g = gold.get(qid)
        if not g:
            continue
        gh, sh = hedge(g["conclusion"][:80]), hedge(q["conclusion"][:80])
        tot["标准选边" if not gh else "标准并列"] += 1
        tot["系统选边" if not sh else "系统并列"] += 1
        flipped = gh != sh
        tot["错位"] += flipped
        print(f"{name:<8}{qid:<6}{'并列' if gh else '选边':<6}{'并列' if sh else '选边':<6}{labels.get(qid, '—'):<8}"
              + ("  ← 错位" if flipped else ""))

print()
print("标准：选边 %d 题 / 并列 %d 题" % (tot["标准选边"], tot["标准并列"]))
print("系统：选边 %d 题 / 并列 %d 题" % (tot["系统选边"], tot["系统并列"]))
print("倾向错位 %d 题" % tot["错位"])
