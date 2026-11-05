"""结论置信度离线评估（零 API）：用存档的候选证据、挑选员判定、裁决、结论与审校风险，
分别按现行公式（deterministic.claim_confidence）与 v2（claim_confidence_v2）重算每题分数与档位，
与 conclusion_judge.json 的结论一致性标签（一致=1，部分一致/不一致=0）比较。

报告：AUROC、Brier、"高"档（C ≥ HIGH_THRESHOLD 且独立来源 ≥ HIGH_MIN_INDEP）与 C ≥ 0.85 的正确率、覆盖率（Wilson 95% 区间）、
分数分段正确率、留一专题交叉验证（分数线只用其余专题选，在留出专题检验）。
存档 confidence.json 的 score 是更早版本公式算的，只作参考列出，不当作"现行"。

用法：python tools/conf_offline_eval.py [运行目录 ...] [--out 结果.json] [--target 0.95] [--stored-evidence]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from duozhi.deterministic import (  # noqa: E402
    HIGH_MIN_INDEP,
    HIGH_THRESHOLD,
    V2_PARTS,
    chain_coverage,
    claim_confidence,
    claim_confidence_v2,
    evidence_confidence,
    unresolved_groups,
)
from duozhi.eval.stats import wilson  # noqa: E402
from duozhi.pipeline import _norm_decisions  # noqa: E402

RUNS_ROOT = Path("/Users/zhipeiqin/Documents/claim-arbiter/runs")
DEFAULT_RUNS = [
    "qzp-v28-C",
    "qzp-v28-D",
    "v19_multi",
    "v20_tuned",
    "v24_no_ranker",
    "v25_arbiter_subq",
    "v26_sup_recall",
]
BINS = [(0.0, 0.5), (0.5, 0.7), (0.7, 0.8), (0.8, 0.85), (0.85, 0.9), (0.9, 1.01)]
KEYS = ("v1", "v2")


def _load(p: Path, default):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def load_run(run_dir: Path, stored_evidence: bool = False) -> list:
    """逐题重算：返回 [{run, topic, qid, y, label, stored, v1, v2}]，v1/v2 为 claim_confidence 的完整输出"""
    judge = _load(run_dir / "conclusion_judge.json", [])
    cache, items = {}, []
    for j in judge:
        topic, qid = j["topic"], j["question_id"]
        if topic not in cache:
            td = run_dir / topic
            cache[topic] = {
                "cands": _load(td / "evidence_candidates.json", []),
                "concl": {c["question_id"]: c for c in _load(td / "conclusions.json", [])},
                "conf": {c["question_id"]: c for c in _load(td / "confidence.json", [])},
                "delib": _load(td / "trace.json", {}).get("deliberation", {}),
            }
        t = cache[topic]
        cands = [dict(c) for c in t["cands"] if c.get("question_id") == qid]
        for c in cands:
            if not stored_evidence:  # 按当前代码重算单条证据分（来源等级权重表可能比存档新）
                c["confidence"] = evidence_confidence(
                    c.get("source_credibility"), c.get("source_level", ""), c["strength"]
                )
            elif not isinstance(c.get("confidence"), dict):  # 早期运行把证据分存成数值
                c["confidence"] = {"score": float(c.get("confidence") or 0)}
        concl = t["concl"].get(qid, {})
        arb = t["delib"].get(qid, {}).get("arbiter", {})
        fid2pid = {c["fact_id"]: c["para_id"] for c in cands}
        sup_ids = {f.get("para_id") or fid2pid.get(f.get("fact_id")) for f in concl.get("supporting_facts", [])}
        sup_ev = [c for c in cands if c["para_id"] in sup_ids]
        decisions = _norm_decisions(arb.get("decisions", []))
        unresolved = unresolved_groups(decisions)
        steps, with_ev = chain_coverage(decisions, sup_ev)
        v1 = claim_confidence(sup_ev, unresolved, steps, with_ev, arb.get("review"))
        v2_args = (
            cands,
            arb.get("selector_items"),
            sup_ev,
            decisions,
            concl.get("conclusion", arb.get("conclusion", "")),
            concl.get("question", ""),
            arb.get("review"),
        )

        def v2_of(parts=None, args=v2_args):
            return claim_confidence_v2(*args, parts)

        stored = (t["conf"].get(qid, {}).get("conclusion_confidence") or {}).get("score")
        items.append(
            {
                "run": run_dir.name,
                "topic": topic,
                "qid": qid,
                "label": j.get("label"),
                "y": 1 if j.get("label") == "一致" else 0,
                "stored": stored,
                "n_submitted_support": len(sup_ev),
                "v1": v1,
                "v2": v2_of(),
                # 消融：v0 = 五项全关（应与现行公式逐题相同，作一致性校验）；+X 只开一项；−X 只关一项
                "v0": v2_of(()),
                **{f"+{p}": v2_of((p,)) for p in V2_PARTS},
                **{f"-{p}": v2_of(tuple(x for x in V2_PARTS if x != p)) for p in V2_PARTS},
            }
        )
    return items


# ---------- 指标 ----------


def auroc(scores: list, ys: list):
    pos = [s for s, y in zip(scores, ys, strict=True) if y]
    neg = [s for s, y in zip(scores, ys, strict=True) if not y]
    if not pos or not neg:
        return None
    w = sum(1.0 if p > n else 0.5 if p == n else 0.0 for p in pos for n in neg)
    return round(w / (len(pos) * len(neg)), 3)


def brier(scores: list, ys: list):
    return round(sum((s - y) ** 2 for s, y in zip(scores, ys, strict=True)) / len(ys), 3) if ys else None


def score_of(it, key):
    return it["stored"] if key == "stored" else it[key]["score"]


def n_indep_of(it, key):
    return it["v1" if key == "stored" else key]["terms"].get("n_independent_sources", 0)


def is_high(it, key, th=HIGH_THRESHOLD):
    """ "高"档：分数 ≥ th 且独立来源 ≥ HIGH_MIN_INDEP（与 claim_tier 同一规则；th 可换成交叉验证选出的分数线）"""
    return score_of(it, key) >= th and n_indep_of(it, key) >= HIGH_MIN_INDEP


def rate(k: int, n: int, total: int) -> dict:
    return {"k": k, "n": n, "acc": round(k / n, 3) if n else None, "ci95": wilson(k, n), "coverage": f"{n}/{total}"}


def summarize(items: list, key: str) -> dict:
    sc = [score_of(it, key) for it in items]
    ys = [it["y"] for it in items]
    hi = [it for it in items if is_high(it, key)]
    ge = [it for it in items if score_of(it, key) >= 0.85]
    bins = {}
    for lo, hi_ in BINS:
        b = [it for it in items if lo <= score_of(it, key) < hi_]
        bins[f"[{lo:.2f},{min(hi_, 1.0):.2f}{')' if hi_ < 1.0 else ']'}"] = rate(
            sum(x["y"] for x in b), len(b), len(items)
        )
    return {
        "n": len(items),
        "auroc": auroc(sc, ys),
        "brier": brier(sc, ys),
        "tier_high": rate(sum(x["y"] for x in hi), len(hi), len(items)),
        "score_ge_0.85": rate(sum(x["y"] for x in ge), len(ge), len(items)),
        "bins": bins,
    }


def pick_threshold(train: list, key: str, target: float) -> float:
    """在训练专题上选最低的分数线，使"高"档正确率 ≥ target（即覆盖最大）；没有满足的分数线时不设高档（1.01）"""
    for th in (round(0.5 + 0.01 * i, 2) for i in range(50)):
        hi = [it for it in train if is_high(it, key, th)]
        if hi and sum(x["y"] for x in hi) / len(hi) >= target:
            return th
    return 1.01


def loto(items: list, key: str, target: float) -> dict:
    folds, k_all, n_all = [], 0, 0
    for t in sorted({it["topic"] for it in items}):
        th = pick_threshold([it for it in items if it["topic"] != t], key, target)
        hi = [it for it in items if it["topic"] == t and is_high(it, key, th)]
        k = sum(x["y"] for x in hi)
        folds.append({"topic": t, "threshold": th, "k": k, "n": len(hi)})
        k_all, n_all = k_all + k, n_all + len(hi)
    return {"target": target, "folds": folds, **rate(k_all, n_all, len(items))}


def _fmt_rate(r: dict) -> str:
    ci = f" [{r['ci95'][0]:.2f},{r['ci95'][1]:.2f}]" if r["ci95"] else ""
    return f"{r['k']}/{r['n']}{ci} 覆盖{r['coverage']}"


def main(argv=None) -> dict:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("runs", nargs="*", help=f"运行目录（默认 {RUNS_ROOT} 下的 {len(DEFAULT_RUNS)} 轮）")
    ap.add_argument("--out", help="把逐题结果与汇总写成 JSON")
    ap.add_argument("--target", type=float, default=0.95, help="留一专题交叉验证：训练专题上高档正确率目标")
    ap.add_argument("--stored-evidence", action="store_true", help="单条证据分用存档值（默认按当前代码重算）")
    a = ap.parse_args(argv)
    run_dirs = [Path(r) for r in a.runs] or [RUNS_ROOT / r for r in DEFAULT_RUNS]
    items = []
    for rd in run_dirs:
        items += load_run(rd, a.stored_evidence)
    keys = ("stored", *KEYS)
    report = {
        "runs": [rd.name for rd in run_dirs],
        "overall": {k: summarize(items, k) for k in keys},
        "per_run": {
            rd.name: {k: summarize([x for x in items if x["run"] == rd.name], k) for k in keys} for rd in run_dirs
        },
        "loto": {k: loto(items, k, a.target) for k in keys},
    }
    name = {"stored": "存档分(旧公式)", "v1": "现行公式", "v2": "v2"}
    print(
        f"共 {len(items)} 个题次，一致 {sum(x['y'] for x in items)}；高档规则：C ≥ {HIGH_THRESHOLD:g} 且独立来源 ≥ {HIGH_MIN_INDEP}"
    )
    print("\n| 口径 | AUROC | Brier | 高档正确/进入 [95%CI] | C≥0.85 正确/进入 | 留一专题 CV |")
    print("|---|---|---|---|---|---|")
    for k in keys:
        o, cv = report["overall"][k], report["loto"][k]
        print(
            f"| {name[k]} | {o['auroc']} | {o['brier']} | {_fmt_rate(o['tier_high'])} | {_fmt_rate(o['score_ge_0.85'])}"
            f" | {_fmt_rate(cv)} |"
        )
    print("\n| 运行 | n | 一致 | AUROC 现行/v2 | Brier 现行/v2 | 高档 现行 | 高档 v2 |")
    print("|---|---|---|---|---|---|---|")
    for rn, pr in report["per_run"].items():
        n_y = sum(x["y"] for x in items if x["run"] == rn)
        print(
            f"| {rn} | {pr['v1']['n']} | {n_y} | {pr['v1']['auroc']} / {pr['v2']['auroc']} | {pr['v1']['brier']} / {pr['v2']['brier']}"
            f" | {_fmt_rate(pr['v1']['tier_high'])} | {_fmt_rate(pr['v2']['tier_high'])} |"
        )
    print("\n| 分数段 | 现行 正确/个数 | v2 正确/个数 |")
    print("|---|---|---|")
    for b in report["overall"]["v1"]["bins"]:
        r1, r2 = report["overall"]["v1"]["bins"][b], report["overall"]["v2"]["bins"][b]
        print(f"| {b} | {r1['k']}/{r1['n']} | {r2['k']}/{r2['n']} |")
    print(f"\n留一专题交叉验证（训练专题上选正确率 ≥ {a.target:g} 的最低分数线）：")
    for k in KEYS:
        print(
            f"  {name[k]}："
            + "；".join(f"{f['topic'][:6]} 线{f['threshold']:g} {f['k']}/{f['n']}" for f in report["loto"][k]["folds"])
        )
    # 一致性校验：五项全关的 v2 必须与现行公式逐题同分
    n_bad = sum(abs(x["v0"]["score"] - x["v1"]["score"]) > 1e-9 for x in items)
    print(f"\n校验：v2 五项全关与现行公式逐题同分 {len(items) - n_bad}/{len(items)}")
    abl = ["v1", *[f"+{p}" for p in V2_PARTS], "v2", *[f"-{p}" for p in V2_PARTS]]
    report["ablation"] = {k: {**summarize(items, k), "loto": loto(items, k, a.target)} for k in abl}
    print("\n| 消融 | AUROC | Brier | 高档正确/进入 | 留一专题 CV |")
    print("|---|---|---|---|---|")
    for k in abl:
        o = report["ablation"][k]
        label = {"v1": "现行公式", "v2": "v2（五项全开）"}.get(k, ("现行 + " if k[0] == "+" else "v2 − ") + k[1:])
        print(f"| {label} | {o['auroc']} | {o['brier']} | {_fmt_rate(o['tier_high'])} | {_fmt_rate(o['loto'])} |")
    wrong = {k: sorted({(x["topic"][:8], x["qid"]) for x in items if is_high(x, k) and not x["y"]}) for k in KEYS}
    print(f"\n高档中的错题（专题, 题号）：现行 {wrong['v1']}；v2 {wrong['v2']}")
    if a.out:
        report["items"] = [
            {
                **{k: x[k] for k in ("run", "topic", "qid", "label", "y", "stored", "n_submitted_support")},
                **{f"{k}_score": x[k]["score"] for k in KEYS},
                **{f"{k}_tier": x[k]["tier"] for k in KEYS},
                "v2_terms": {t: v for t, v in x["v2"]["terms"].items() if not t.endswith("_cluster_best")},
            }
            for x in items
        ]
        Path(a.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"已写出 {a.out}")
    return report


if __name__ == "__main__":
    main()
