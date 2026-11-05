"""
五级证据漏斗（自评，零 API）：逐条追踪标准证据在流水线里停在哪一关。
用法：python -m duozhi.eval.funnel <样例集根目录> <运行输出根目录> [--out <输出 json 路径>]
默认写 <运行输出根目录>/funnel.json；运行输出目录不想被改动时用 --out 指到别处。

读取的文件：
  样例集    <专题>/evidence_samples.json（fact_id → doc_id、para_id）
            <专题>/conclusions.json（每题 supporting_facts / conflicting_facts，只带 fact_id、doc_id）
  运行输出  <专题>/trace.json（screen_hits；deliberation[题号].arbiter.selector_items）
            <专题>/evidence_candidates.json（抽取后保留的候选）
            <专题>/conclusions.json（交卷的两侧证据）

每条标准证据按（题号，支撑 / 冲突侧）判它停在哪一关：先看交卷时是否已在正确一侧，
没有的话按流水线顺序找第一道没过的关。
  ① 初筛未选中   该题的初筛命中（screen_hits）里没有这一段
  ② 抽取丢弃     初筛选中了，但没进该题的候选（evidence_candidates.json）
  ③ 挑选员标错   进了候选，但挑选员标成 none、标到另一侧、或没返回标注（三种分别计数）
  ④ 标对未交     挑选员标对了（both 两侧都算对），交卷时被 core 过滤、每题上限、同源簇限额或题型要素校验截掉
  ⑤ 交到另一侧   挑选员标对了，交卷时却只出现在另一侧
  ⑥ 命中         交卷时出现在正确一侧
另记一个附注数：③ 标到另一侧的条目里，有几条确实被交到了另一侧。

匹配：段落键精确匹配，不做语义匹配（与 duozhi.eval.scorer 的第一阶段一致）。
para_id 自带 doc 前缀（如 doc_002#p3）时只用 para_id，否则拼成 doc_id#para_id。
去重：标准里同一题同一侧重复列出的同一段落只算一条，去重条数与明细写进输出的 dedup。
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional

from duozhi.eval.scorer import _resolve_fact_paras

S1 = "①初筛未选中"
S2 = "②抽取丢弃"
S3N = "③标成none"
S3O = "③标到另一侧"
S3M = "③未标注"
S4 = "④标对未交"
S5 = "⑤交到另一侧"
S6 = "⑥命中"
STAGES = [S1, S2, S3N, S3O, S3M, S4, S5, S6]
NOTE_3O = "附注：③标到另一侧中已交到另一侧"
SIDES = {"support": "supporting_facts", "conflict": "conflicting_facts"}
SIDE_CN = {"support": "支撑", "conflict": "冲突"}


def para_key(doc_id: Optional[str], para_id: Optional[str]) -> Optional[str]:
    """段落键：para_id 自带 doc 前缀时直接用，否则拼上 doc_id"""
    if not para_id:
        return None
    pid = str(para_id)
    return pid if "#" in pid or not doc_id else f"{doc_id}#{pid}"


def _load(path: Path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def gold_items(topic_dir: Path):
    """标准证据（按题、按侧、按段去重）。返回 (条目, 去重明细, 无法定位段落的条目)"""
    ev = _load(topic_dir / "evidence_samples.json", [])
    cl = _load(topic_dir / "conclusions.json", [])
    _resolve_fact_paras(cl, ev)
    items, dups, unresolved = [], [], []
    for q in cl:
        qid = q["question_id"]
        for side, field in SIDES.items():
            seen: Dict[str, dict] = {}
            for f in q.get(field) or []:
                k = para_key(f.get("doc_id"), f.get("para_id"))
                if k is None:
                    unresolved.append({"question_id": qid, "side": side, "fact_id": f.get("fact_id")})
                    continue
                if k in seen:
                    seen[k]["fact_ids"].append(f.get("fact_id"))
                    dups.append({"question_id": qid, "side": side, "para_id": k, "fact_id": f.get("fact_id")})
                    continue
                seen[k] = {"question_id": qid, "side": side, "para_id": k, "fact_ids": [f.get("fact_id")]}
            items.extend(seen.values())
    return items, dups, unresolved


def run_view(run_dir: Path) -> dict:
    """一次运行在某专题上各环节留下的段落集合（按题号）"""
    tr = _load(run_dir / "trace.json", {})
    screen: Dict[str, set] = {}
    for h in tr.get("screen_hits") or []:
        if isinstance(h, dict):
            screen.setdefault(h.get("question_id"), set()).add(para_key(h.get("doc_id"), h.get("para_id")))
    cand: Dict[str, set] = {}
    for c in _load(run_dir / "evidence_candidates.json", []):
        cand.setdefault(c.get("question_id"), set()).add(para_key(c.get("doc_id"), c.get("para_id")))
    dl = tr.get("deliberation") or {}
    if isinstance(dl, list):
        qids = [p.get("question_id") for p in tr.get("parse") or []]
        dl = {d.get("question_id") or (qids[i] if i < len(qids) else f"#{i}"): d for i, d in enumerate(dl)}
    labels: Dict[str, dict] = {}
    for qid, d in dl.items():
        its = ((d or {}).get("arbiter") or {}).get("selector_items") or []
        labels[qid] = {
            para_key(it.get("doc_id"), it.get("para_id")): it.get("label") for it in its if isinstance(it, dict)
        }
    scl = _load(run_dir / "conclusions.json", [])
    _resolve_fact_paras(scl, _load(run_dir / "evidence.json", []))
    submitted: Dict[str, dict] = {}
    for q in scl:
        submitted[q["question_id"]] = {
            side: {para_key(f.get("doc_id"), f.get("para_id")) for f in q.get(field) or []} - {None}
            for side, field in SIDES.items()
        }
    return {"screen": screen, "cand": cand, "labels": labels, "submitted": submitted}


def classify(key: str, side: str, qid: str, view: dict):
    """判定一条标准证据停在哪一关。返回 (关卡, 挑选员标签, 是否交到了另一侧)"""
    other = "conflict" if side == "support" else "support"
    sub = view["submitted"].get(qid, {})
    on_other = key in sub.get(other, ())
    label = view["labels"].get(qid, {}).get(key)
    if key in sub.get(side, ()):
        return S6, label, on_other
    if key not in view["cand"].get(qid, ()):
        return (S2 if key in view["screen"].get(qid, ()) else S1), label, on_other
    if label not in (side, "both"):
        if label is None:
            return S3M, label, on_other
        return (S3O if label == other else S3N), label, on_other
    return (S5 if on_other else S4), label, on_other


def _empty() -> Counter:
    return Counter({"标准": 0, **{s: 0 for s in STAGES}, NOTE_3O: 0})


def _summary(c: Counter) -> dict:
    """计数 + 累计漏斗（每过一关还剩几条）+ 命中率"""
    n = c["标准"]
    passed_screen = n - c[S1]
    in_cand = passed_screen - c[S2]
    labeled_ok = in_cand - c[S3N] - c[S3O] - c[S3M]
    return {
        **{k: c[k] for k in ["标准", *STAGES, NOTE_3O]},
        "累计": {"标准": n, "过初筛": passed_screen, "进候选": in_cand, "挑选员标对": labeled_ok, "命中": c[S6]},
        "命中率": round(c[S6] / n, 3) if n else None,
    }


def funnel(gold_root: Path, run_root: Path) -> dict:
    total = {s: _empty() for s in SIDES}
    topics, all_items, all_dups, all_unres, anomalies, missing = [], [], [], [], Counter(), []
    for td in sorted(p for p in Path(gold_root).iterdir() if (p / "conclusions.json").exists()):
        rd = Path(run_root) / td.name
        if not (rd / "trace.json").exists():
            missing.append(td.name)
            continue
        items, dups, unres = gold_items(td)
        view = run_view(rd)
        per_q: Dict[str, Dict[str, Counter]] = {}
        t_cnt = {s: _empty() for s in SIDES}
        for it in items:
            qid, side, k = it["question_id"], it["side"], it["para_id"]
            stage, label, on_other = classify(k, side, qid, view)
            if stage == S6 and k not in view["cand"].get(qid, ()):
                anomalies["命中但不在候选"] += 1
            if k in view["cand"].get(qid, ()) and k not in view["screen"].get(qid, ()):
                anomalies["进候选但不在初筛命中"] += 1
            if not view["labels"].get(qid):
                anomalies["无挑选员记录的题（条目）"] += 1
            for cnt in (per_q.setdefault(qid, {s: _empty() for s in SIDES})[side], t_cnt[side], total[side]):
                cnt["标准"] += 1
                cnt[stage] += 1
                cnt[NOTE_3O] += stage == S3O and on_other
            all_items.append({"topic": td.name, **it, "stage": stage, "selector_label": label})
        all_dups += [{"topic": td.name, **d} for d in dups]
        all_unres += [{"topic": td.name, **u} for u in unres]
        topics.append(
            {
                "topic": td.name,
                "totals": {s: _summary(t_cnt[s]) for s in SIDES},
                "questions": [{"question_id": q, **{s: _summary(c[s]) for s in SIDES}} for q, c in per_q.items()],
            }
        )
    return {
        "gold_root": str(gold_root),
        "run_root": str(run_root),
        "matching": "段落键精确匹配（para_id 自带 doc 前缀时只用 para_id），不含语义匹配",
        "stages": STAGES,
        "dedup": {"removed": len(all_dups), "detail": all_dups},
        "unresolved": all_unres,
        "topics_without_run": missing,
        "anomalies": dict(anomalies),
        "totals": {s: _summary(total[s]) for s in SIDES},
        "topics": topics,
        "items": all_items,
    }


COLS = ["标准", S1, S2, S3N, S3O, S3M, S4, S5, S6]
HEAD = ["标准", "①", "②", "③none", "③另侧", "③未标", "④", "⑤", "⑥"]


def _row(name: str, qid: str, side: str, s: dict) -> str:
    nums = "".join(f"{s[c]:>7}" for c in COLS)
    rate = f"{s['命中率']:.1%}" if s["命中率"] is not None else "–"
    return f"{name[:10]:<12}{qid:<7}{SIDE_CN[side]:<4}{nums}{rate:>8}"


def print_report(rep: dict) -> None:
    print(f"{'专题':<12}{'题号':<7}{'侧':<4}" + "".join(f"{h:>7}" for h in HEAD) + f"{'命中率':>7}")
    for t in rep["topics"]:
        for q in t["questions"]:
            for side in SIDES:
                print(_row(t["topic"], q["question_id"], side, q[side]))
        for side in SIDES:
            print(_row(t["topic"], "小计", side, t["totals"][side]))
        print("-" * 90)
    for side in SIDES:
        print(_row("合计", "", side, rep["totals"][side]))
    print()
    for side in SIDES:
        s = rep["totals"][side]
        acc = " → ".join(f"{k} {v}" for k, v in s["累计"].items())
        print(f"{SIDE_CN[side]}侧累计漏斗：{acc}；{NOTE_3O} {s[NOTE_3O]}")
    print(f"标准证据按段去重：去掉 {rep['dedup']['removed']} 条重复（明细见 dedup.detail）")
    if rep["unresolved"]:
        print(f"无法定位段落的标准条目：{len(rep['unresolved'])} 条（未计入）")
    if rep["topics_without_run"]:
        print(f"缺运行输出的专题：{'、'.join(rep['topics_without_run'])}")
    if rep["anomalies"]:
        print(f"数据异常：{rep['anomalies']}")


def main(argv: Optional[List[str]] = None) -> dict:
    ap = argparse.ArgumentParser(description="五级证据漏斗：标准证据停在流水线哪一关（零 API）")
    ap.add_argument("gold_root", help="样例集根目录（每个专题一个子目录）")
    ap.add_argument("run_root", help="运行输出根目录（每个专题一个子目录）")
    ap.add_argument("--out", help="输出 json 路径，默认 <运行输出根目录>/funnel.json")
    a = ap.parse_args(argv)
    rep = funnel(Path(a.gold_root), Path(a.run_root))
    print_report(rep)
    out = Path(a.out) if a.out else Path(a.run_root) / "funnel.json"
    out.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"已写入 {out}")
    return rep


if __name__ == "__main__":
    main()
