"""
批量运行全部专题并汇总评分（样例集自测）

用法：python -m duozhi.run_all <专题根目录> <输出根目录> [--screen all|topk] [--only 关键词]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from duozhi.corpus import list_topics
from duozhi.eval.scorer import score
from duozhi.pipeline import TopicRun, load_questions

ap = argparse.ArgumentParser()
ap.add_argument("root")
ap.add_argument("out")
ap.add_argument("--screen", default="all", choices=["all", "topk"])
ap.add_argument("--only", default="")
a = ap.parse_args()

rows = []
for td in list_topics(a.root):
    if a.only and a.only not in td.name:
        continue
    od = Path(a.out) / td.name
    TopicRun(td, load_questions(td, None), a.screen).run(od)
    if (td / "evidence_samples.json").exists():
        s = score(td, od)
        rows.append((td.name, s))

print(f"\n{'专题':<22}{'证据P':>7}{'证据R':>7}{'F1':>6}{'支撑P':>7}{'支撑R':>7}{'冲突P':>7}{'冲突R':>7}{'得分/32':>8}")
for name, s in rows:
    print(
        f"{name[:20]:<22}{s['evidence']['P']:>7}{s['evidence']['R']:>7}{s['evidence']['F1']:>6}"
        f"{s['supporting']['P']:>7}{s['supporting']['R']:>7}{s['conflicting']['P']:>7}{s['conflicting']['R']:>7}"
        f"{s['exact_match_points_of_32']:>8}"
    )
if rows:
    avg = sum(s["exact_match_points_of_32"] for _, s in rows) / len(rows)
    print(f"平均（仅精确匹配部分）：{avg:.1f} / 32")
    (Path(a.out) / "summary.json").write_text(json.dumps(dict(rows), ensure_ascii=False, indent=1), encoding="utf-8")
