"""交付质量六指标自检（不需要标准答案）。

用法：
    python tools/quality_report.py <专题目录> <运行目录>          # 只算确定性指标
    python tools/quality_report.py <专题目录> <运行目录> --judge   # 加上大模型判定的"有效率"

指标：
    1 证据有效率   系统挑出的证据按原文判断是否真的成立（需 --judge）
    2 支撑有效率   支撑类证据的 valid 占比（需 --judge）
    3 冲突有效率   冲突类证据的 valid 占比（需 --judge）
    4 冲突检出率   至少给出一条冲突证据的题数 / 总题数     ≥80%
    5 溯源覆盖率   结论的支撑证据都能落到原文段落          100%
    6 quote 定位率 证据 quote 能在原文逐字定位             100%
  附 数字回查     结论里的数字都能在原文找到
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from duozhi.deterministic import unsupported_numbers  # noqa: E402
from duozhi.eval.valid import VALID_JUDGE  # noqa: E402


def load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def _quote_in(e: dict, raw: dict[str, str]) -> bool:
    q = (e.get("quote") or "").strip()
    return bool(q) and q in raw.get(e.get("doc_id", ""), "")


def run(topic_dir: Path, out_dir: Path, judge=False) -> dict:
    raw = {d["doc_id"]: d["content"] for d in load(topic_dir / "raw_documents.json")}
    ev = load(out_dir / "evidence.json")
    cl = load(out_dir / "conclusions.json")

    res: dict = {}
    res["quote_locatable"] = sum(1 for e in ev if _quote_in(e, raw)) / max(1, len(ev))

    sup_ok = total_sup = 0
    for q in cl:
        for f in q.get("supporting_facts", []):
            total_sup += 1
            sup_ok += _quote_in(f, raw)
    res["traceability"] = sup_ok / max(1, total_sup)

    res["conflict_coverage"] = sum(1 for q in cl if q.get("conflicting_facts")) / max(1, len(cl))
    res["support_coverage"] = sum(1 for q in cl if q.get("supporting_facts")) / max(1, len(cl))

    texts = list(raw.values())
    bad = sum(1 for q in cl if unsupported_numbers(q.get("conclusion", ""), texts, q.get("question", "")))
    res["number_check"] = (len(cl) - bad) / max(1, len(cl))

    if judge:
        from duozhi.llm import get_llm

        llm = get_llm("judge")
        by_fid = {e["fact_id"]: e for e in ev}
        tally = {"支撑": {"valid": 0, "n": 0}, "冲突": {"valid": 0, "n": 0}}
        for q in cl:
            items = [("支撑", "S", f) for f in q.get("supporting_facts", [])] + [
                ("冲突", "C", f) for f in q.get("conflicting_facts", [])
            ]
            if not items:
                continue
            lines = []
            for i, (side_cn, prefix, f) in enumerate(items, 1):
                src = by_fid.get(f.get("fact_id"), f)
                lines.append(f"{prefix}{i}【{f.get('fact_id')}】{(src.get('quote') or '')[:400]}")
            body = f"问题：{q.get('question','')}\n结论：{q.get('conclusion','')}\n\n" + "\n\n".join(lines)
            try:
                r = llm.json("validjudge", VALID_JUDGE, body)
                got = {it.get("id"): it.get("verdict") for it in (r.get("items", []) if isinstance(r, dict) else r) if isinstance(it, dict)}
            except Exception:  # noqa: BLE001
                got = {}
            for i, (side_cn, prefix, _f) in enumerate(items, 1):
                tally[side_cn]["n"] += 1
                if got.get(f"{prefix}{i}") == "valid":
                    tally[side_cn]["valid"] += 1
        for side in ("支撑", "冲突"):
            t = tally[side]
            res[f"{side}有效率"] = t["valid"] / max(1, t["n"])
        total = tally["支撑"]["n"] + tally["冲突"]["n"]
        res["证据有效率"] = (tally["支撑"]["valid"] + tally["冲突"]["valid"]) / max(1, total)
        res["_tally"] = tally
    return res


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) < 2:
        print(__doc__)
        raise SystemExit(2)
    topic_dir, out_dir = Path(args[0]), Path(args[1])
    r = run(topic_dir, out_dir, judge="--judge" in sys.argv)

    def pct(x):
        return f"{x*100:.1f}%"

    print(f"质量自检：{out_dir.name}")
    print("-" * 52)
    if "证据有效率" in r:
        print(f"1 证据有效率    {pct(r['证据有效率']):>7}   （支撑 {pct(r.get('支撑有效率',0))} / 冲突 {pct(r.get('冲突有效率',0))}）")
        print(f"2 支撑有效率    {pct(r.get('支撑有效率',0)):>7}   目标 ≥80%   {'✓' if r.get('支撑有效率',0)>=0.8 else '✗'}")
        print(f"3 冲突有效率    {pct(r.get('冲突有效率',0)):>7}")
    else:
        print("1-3 有效率      未开启（加 --judge 计算）")
    print(f"4 冲突检出率    {pct(r['conflict_coverage']):>7}   目标 ≥80%   {'✓' if r['conflict_coverage']>=0.8 else '✗'}")
    print(f"5 溯源覆盖率    {pct(r['traceability']):>7}   目标 100%   {'✓' if r['traceability']>=1 else '✗'}")
    print(f"6 quote 定位率  {pct(r['quote_locatable']):>7}   目标 100%   {'✓' if r['quote_locatable']>=1 else '✗'}")
    print(f"  数字回查      {pct(r['number_check']):>7}   目标 100%   {'✓' if r['number_check']>=1 else '✗'}")
    print("-" * 52)
    fails = []
    if r.get("支撑有效率", 1) < 0.8:
        fails.append("支撑有效率")
    if r["conflict_coverage"] < 0.8:
        fails.append("冲突检出率")
    if r["traceability"] < 1:
        fails.append("溯源覆盖率")
    if r["quote_locatable"] < 1:
        fails.append("quote 定位率")
    if r["number_check"] < 1:
        fails.append("数字回查")
    print("结论：" + ("全部达标" if not fails else "未达标 — " + "、".join(fails)))
    raise SystemExit(0 if not fails else 1)


if __name__ == "__main__":
    main()
