"""因果证据分 v1 / v2 离线对比：在已存档的运行目录上重算，不调用任何大模型

读 <运行目录>/<专题>/causal.json（evidence_detail 给出等级与证据置信度）和 evidence_candidates.json
（按 question_id + para_id 取原文 quote 与同源簇 cluster），用 duozhi.pipeline.TopicRun.causal_evidence
分别按现行公式（v1）与 v2 重算，输出强 / 中 / 弱分布、因果词命中率和分数分位数；--sweep 扫 v2 阈值。

用法：
  python tools/causal_offline_eval.py --runs-root <仓库>/runs [--runs qzp-v28-C v19_multi ...] [--sweep] [--json out.json]
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from duozhi.deterministic import LEVEL_WEIGHT  # noqa: E402
from duozhi.pipeline import TopicRun  # noqa: E402

DEFAULT_RUNS = (
    "qzp-v28-C",
    "qzp-v28-D",
    "v19_multi",
    "v20_tuned",
    "v24_no_ranker",
    "v25_arbiter_subq",
    "v26_sup_recall",
)
GRADES = ("强", "中", "弱")


def load_entries(run_dir: Path) -> tuple[list[dict], Counter]:
    """返回该运行目录下全部因果条目（附重建的证据列表）与数据缺口计数"""
    gaps: Counter = Counter()
    out = []
    for topic in sorted(p for p in run_dir.iterdir() if p.is_dir()):
        cf, ef = topic / "causal.json", topic / "evidence_candidates.json"
        if not cf.exists():
            continue
        cands = json.loads(ef.read_text(encoding="utf-8")) if ef.exists() else []
        by_qp = {(e.get("question_id"), e["para_id"]): e for e in cands}
        by_p = {e["para_id"]: e for e in cands}
        for c in json.loads(cf.read_text(encoding="utf-8")):
            qid = c.get("question_id")
            detail = c.get("evidence_detail") or []
            if not detail:  # 老存档可能没有 evidence_detail，退回候选证据里的等级与置信度
                detail = [
                    {
                        "para_id": p,
                        "fact_des": by_p[p].get("fact_des", ""),
                        "source_level": by_p[p].get("source_level", ""),
                        "confidence": by_p[p].get("confidence", 0.0),
                    }
                    for p in c.get("evidence", [])
                    if p in by_p
                ]
                gaps["无 evidence_detail"] += bool(c.get("evidence"))
            evs = []
            for d in detail:
                cand = by_qp.get((qid, d["para_id"])) or by_p.get(d["para_id"])
                if cand is None:
                    gaps["证据未在候选中找到（无原文）"] += 1
                conf = d.get("confidence", 0.0)
                evs.append(
                    {
                        "para_id": d["para_id"],
                        "fact_des": d.get("fact_des", ""),
                        "source_level": d.get("source_level", ""),
                        "confidence": {"score": conf["score"] if isinstance(conf, dict) else float(conf)},
                        "cluster": (cand or {}).get("cluster", d["para_id"]),
                        "quote": (cand or {}).get("quote", ""),
                    }
                )
            out.append({"run": run_dir.name, "topic": topic.name, "raw": c, "evs": evs})
    return out, gaps


def quantiles(xs: list[float]) -> dict:
    if not xs:
        return {}
    xs = sorted(xs)
    q = statistics.quantiles(xs, n=4) if len(xs) > 1 else [xs[0]] * 3
    return {
        "n": len(xs),
        "min": xs[0],
        "p25": round(q[0], 3),
        "p50": round(q[1], 3),
        "p75": round(q[2], 3),
        "max": xs[-1],
    }


def evaluate(entries: list[dict], strong: float | None = None, mid: float | None = None) -> dict:
    stats = {"v1": Counter(), "v2": Counter(), "archived": Counter(), "types": Counter()}
    v1_scores, v2_scores, trans = [], [], Counter()
    n_ev = n_cue = n_capped = v1_mismatch = n_lost = n_nc = n_nc_cue = 0
    strong_profile = []
    for it in entries:
        c, evs = it["raw"], it["evs"]
        ctype = c.get("type")
        a = TopicRun.causal_evidence(evs, ctype, v2=False)
        b = TopicRun.causal_evidence(evs, ctype, v2=True, strong=strong, mid=mid)
        stats["types"][ctype or "（空）"] += 1
        stats["archived"][c.get("evidence_grade", "（空）")] += 1
        stats["v1"][a["evidence_grade"]] += 1
        stats["v2"][b["evidence_grade"]] += 1
        trans[(a["evidence_grade"], b["evidence_grade"])] += 1
        if evs:
            n_ev += 1
            n_cue += b["causal_cue"]
        if c.get("causal_confidence_score") is not None and (
            abs(a["causal_confidence_score"] - c["causal_confidence_score"]) > 1e-6
            or a["evidence_grade"] != c.get("evidence_grade")
        ):
            v1_mismatch += 1
        n_capped += "grade_capped" in b
        n_lost += a["evidence_grade"] == "强" and b["evidence_grade"] != "强" and "grade_capped" not in b
        if evs and ctype != "仅相关":
            v1_scores.append(a["causal_confidence_score"])
            v2_scores.append(b["causal_confidence_score"])
            n_nc += 1
            n_nc_cue += b["causal_cue"]
        if b["evidence_grade"] == "强":
            lws = [LEVEL_WEIGHT.get(e["source_level"] or "主流媒体", 0.5) for e in evs]
            strong_profile.append(
                {
                    "run": it["run"],
                    "topic": it["topic"],
                    "question_id": c.get("question_id"),
                    "score": b["causal_confidence_score"],
                    "indep": b["independent_sources"],
                    "mean_lw": round(sum(lws) / len(lws), 3),
                    "max_lw": max(lws),
                    "cue_terms": b["causal_cue_terms"],
                }
            )
    return {
        "entries": len(entries),
        "types": dict(stats["types"]),
        "archived_grade": dict(stats["archived"]),
        "v1_grade": dict(stats["v1"]),
        "v2_grade": dict(stats["v2"]),
        "v1_vs_archived_mismatch": v1_mismatch,
        "entries_with_evidence": n_ev,
        "causal_cue_hit": n_cue,
        "causal_cue_rate": round(n_cue / n_ev, 3) if n_ev else None,
        "causal_cue_hit_non_corr": f"{n_nc_cue}/{n_nc}",
        "v2_capped_strong_to_mid": n_capped,
        "v1_strong_lost_by_score": n_lost,
        "v1_score_quantiles_non_corr": quantiles(v1_scores),
        "v2_score_quantiles_non_corr": quantiles(v2_scores),
        "transition_v1_to_v2": {f"{x}→{y}": n for (x, y), n in sorted(trans.items())},
        "v2_strong_profile": strong_profile,
    }


def fmt_grades(d: dict) -> str:
    return " / ".join(f"{g} {d.get(g, 0)}" for g in GRADES)


def dedup(entries: list[dict]) -> list[dict]:
    """多轮存档里同一专题的因果条目常常逐字相同（如 v20/v24/v25/v26），按 专题+问题+因果两端+所引证据 去重"""
    seen = {}
    for it in entries:
        c = it["raw"]
        key = (it["topic"], c.get("question_id"), c.get("cause"), c.get("effect"), tuple(c.get("evidence", [])))
        seen.setdefault(key, it)
    return list(seen.values())


def mid_disagree(entries: list[dict], mid: float) -> int:
    """非仅相关条目里，"弱 / 非弱"的划分 v2（给定中档线）与现行 v1 不一致的条数"""
    n = 0
    for it in entries:
        c, evs = it["raw"], it["evs"]
        if c.get("type") == "仅相关" or not evs:
            continue
        a = TopicRun.causal_evidence(evs, c.get("type"))["evidence_grade"] == "弱"
        b = TopicRun.causal_evidence(evs, c.get("type"), v2=True, mid=mid)["evidence_grade"] == "弱"
        n += a != b
    return n


def sweep(entries: list[dict]) -> dict:
    """v2 阈值扫描。强档线只影响强 / 中，中档线只影响中 / 弱，所以分两条一维扫描（另一条线取类常量）"""
    strong_rows, mid_rows = [], []
    for s in (0.80, 0.82, 0.84, 0.85, 0.86, 0.88, 0.90, 0.92):
        r = evaluate(entries, strong=s)
        prof = r["v2_strong_profile"]
        strong_rows.append(
            {
                "strong": s,
                "v2_grade": r["v2_grade"],
                "strong_min_mean_lw": min((p["mean_lw"] for p in prof), default=None),
                "strong_mainstream_only": sum(p["max_lw"] < 0.8 for p in prof),
                "capped": r["v2_capped_strong_to_mid"],
                "lost_v1_strong_with_cue": r["v1_strong_lost_by_score"],
            }
        )
    for m in (0.65, 0.70, 0.72, 0.73, 0.74, 0.75, 0.76, 0.78, 0.80):
        r = evaluate(entries, mid=m)
        mid_rows.append({"mid": m, "v2_grade": r["v2_grade"], "disagree_with_v1": mid_disagree(entries, m)})
    return {"strong": strong_rows, "mid": mid_rows}


def summarize(title: str, r: dict) -> None:
    print(f"{title} 条目 {r['entries']}（类型 {r['types']}）")
    print(f"  存档分档 {fmt_grades(r['archived_grade'])}")
    print(f"  v1 重算  {fmt_grades(r['v1_grade'])}（与存档分数或分档不一致 {r['v1_vs_archived_mismatch']} 条）")
    print(f"  v2       {fmt_grades(r['v2_grade'])}（阈值 强≥{TopicRun.CAUSAL_V2_STRONG} 中≥{TopicRun.CAUSAL_V2_MID}）")
    print(
        f"  因果词命中 {r['causal_cue_hit']}/{r['entries_with_evidence']} = {r['causal_cue_rate']}"
        f"（非仅相关条目 {r['causal_cue_hit_non_corr']}）"
    )
    print(
        f"  v2 因缺因果词封顶为中 {r['v2_capped_strong_to_mid']} 条；有因果词但分数不到强档线、从 v1 强降为中"
        f" {r['v1_strong_lost_by_score']} 条"
    )
    print(f"  非仅相关条目分数分位 v1 {r['v1_score_quantiles_non_corr']}")
    print(f"  非仅相关条目分数分位 v2 {r['v2_score_quantiles_non_corr']}")
    print(f"  v1→v2 迁移 {r['transition_v1_to_v2']}")
    prof = r["v2_strong_profile"]
    if prof:
        print(
            f"  v2 强档 {len(prof)} 条：独立来源 {min(p['indep'] for p in prof)}–{max(p['indep'] for p in prof)}，"
            f"平均等级权重最低 {min(p['mean_lw'] for p in prof)}，只有主流及以下来源的 {sum(p['max_lw'] < 0.8 for p in prof)} 条"
        )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs-root", default=str(Path(__file__).resolve().parents[1] / "runs"))
    ap.add_argument("--runs", nargs="*", default=list(DEFAULT_RUNS))
    ap.add_argument("--sweep", action="store_true", help="扫 v2 强 / 中档阈值")
    ap.add_argument("--json", help="把完整结果写到该文件")
    args = ap.parse_args()

    root = Path(args.runs_root)
    all_entries, report = [], {"per_run": {}, "gaps": {}}
    for name in args.runs:
        d = root / name
        if not d.is_dir():
            print(f"[跳过] 找不到运行目录 {d}")
            continue
        entries, gaps = load_entries(d)
        all_entries += entries
        r = evaluate(entries)
        report["per_run"][name] = r
        report["gaps"][name] = dict(gaps)
        print(
            f"{name:18s} 条目 {r['entries']:3d} | 存档 {fmt_grades(r['archived_grade'])} | v1 {fmt_grades(r['v1_grade'])}"
            f" | v2 {fmt_grades(r['v2_grade'])} | 因果词命中 {r['causal_cue_hit']}/{r['entries_with_evidence']}"
            f" | 强→中封顶 {r['v2_capped_strong_to_mid']} | v1≠存档 {r['v1_vs_archived_mismatch']}"
        )
    uniq = dedup(all_entries)
    report["total"], report["unique"] = evaluate(all_entries), evaluate(uniq)
    print("-" * 100)
    summarize(f"合计（{len(args.runs)} 轮）", report["total"])
    print("-" * 100)
    summarize("去重后", report["unique"])
    gaps = Counter()
    for g in report["gaps"].values():
        gaps.update(g)
    print(f"  数据缺口 {dict(gaps) or '无'}")
    if args.sweep:
        report["sweep"] = sw = sweep(uniq)
        print("-" * 100)
        print(
            f"v2 强档线扫描（去重后，中档线 {TopicRun.CAUSAL_V2_MID}）：强档线 | 强 / 中 / 弱 | 强档最低平均等级权重"
            " | 强档里仅主流及以下来源 | 缺因果词封顶 | 有因果词却因分数从 v1 强降为中"
        )
        for r in sw["strong"]:
            print(
                f"  {r['strong']:.2f} | {fmt_grades(r['v2_grade'])} | {r['strong_min_mean_lw']}"
                f" | {r['strong_mainstream_only']} | {r['capped']} | {r['lost_v1_strong_with_cue']}"
            )
        print(
            f"v2 中档线扫描（去重后，强档线 {TopicRun.CAUSAL_V2_STRONG}）：中档线 | 强 / 中 / 弱 | 弱/非弱与 v1 不一致"
        )
        for r in sw["mid"]:
            print(f"  {r['mid']:.2f} | {fmt_grades(r['v2_grade'])} | {r['disagree_with_v1']}")
    if args.json:
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"已写出 {args.json}")


if __name__ == "__main__":
    main()
