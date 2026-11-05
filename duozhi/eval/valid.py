"""
可靠自评：样例只是参考答案（发榜方确认），所以证据不再只看"和样例对没对上"，而是三把尺子一起量：
  1. 有效率：系统挑出的每条支撑/冲突证据，按原文判断是否真的成立（大模型判定 + 生成人工抽查表）
  2. 召回：对修订版参考答案（tools/revise_samples.py 生成）做精确 + 语义匹配，看找回了多少
  3. 结论一致性：与修订版参考结论比对

用法：python -m duozhi.eval.valid <修订版样例根目录> <运行输出根目录>
输出：<运行输出根目录>/eval_valid.json、抽查表.csv（"人工判定"一列留给团队抽查填写）
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

from duozhi.eval.conclusion import PROMPT as CONCL_PROMPT
from duozhi.eval.scorer import score
from duozhi.eval.stats import wilson
from duozhi.llm import get_llm, pmap

VALID_JUDGE = """你是评审专家。系统针对一个问题给出了结论，并列出了它认为的支撑证据（S）和冲突证据（C）。请只依据每条证据的原文，判断系统的归类是否成立：
- 支撑证据成立：原文陈述的事实与结论一致，且确实是结论的依据（直接说出结论中的事实，或经合理推理能支撑结论）
- 冲突证据成立：原文呈现了与结论不同的那一方——主张或转述了被结论排除的说法、记录了早期版本或被推翻的假设（即使同时写了更正）、给出了不同的数字/时点/口径、或对结论判为不可判定的事项作了确定断言；与结论口径一致或讲的是另一件事，则不成立
  **注意：冲突证据本来就应当与结论相矛盾**（结论认定 A，证据主张被排除的 B）。"与结论相矛盾"恰恰说明它是成立的冲突证据，绝不能据此判 invalid；只有原文没有对本题的事实点作出与结论不同的断言（只是评论、引申、背景，或讲的是同专题另一个问题）时，冲突证据才不成立
对每条给出 verdict：
- valid：归类成立
- partial：有关但较弱（只涉及结论的次要部分，或关系牵强）
- invalid：归类不成立（与结论无关、站错了边、或原文并未陈述该内容）
必须对每一条都给出判断。输出 {"items":[{"id":"S1","verdict":"valid|partial|invalid","why":"一句话"}]}"""

RETRY_NOTE = "以下条目在上一次判定中被遗漏，请只对这些条目逐条给出判断（编号保持不变）。"
VERDICTS = ("valid", "partial", "invalid")
MISSING_WHY = "重问后评测仍未给出判断"


def _quote(ev_by_fid: dict, f: dict) -> str:
    e = ev_by_fid.get(f["fact_id"], f)
    return (e.get("quote") or f.get("quote") or "")[:500]


def _parse_items(r) -> dict:
    """裁判输出 → {id: item}，只收 verdict 合法的条目（缺失或乱填的 verdict 视同漏判，交给重问）"""
    items = (r.get("items") or []) if isinstance(r, dict) else r
    got = {}
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        vd = str(it.get("verdict") or "").strip().lower()
        if vd in VERDICTS:
            got[str(it.get("id") or "").strip().upper()] = {**it, "verdict": vd}
    return got


def _work_topic(td: Path, out: Path, judge) -> dict | None:
    """单个专题：召回/匹配、有效率、结论一致性。各专题互不依赖，可并发。"""
    od = out / td.name
    if not (od / "conclusions.json").exists():
        return None
    # 召回 / 匹配（修订版参考答案，精确 + 语义）
    s = score(td, od, judge)
    ev = {e["fact_id"]: e for e in json.loads((od / "evidence.json").read_text(encoding="utf-8"))}
    mine = json.loads((od / "conclusions.json").read_text(encoding="utf-8"))
    gold = {q["question_id"]: q for q in json.loads((td / "conclusions.json").read_text(encoding="utf-8"))}

    # 有效率：每题一次判定；裁判漏掉的条目只针对这些编号再问一次，仍缺的记 missing（不计入有效率分母）
    def judge_q(q):
        items = [("S", f) for f in q.get("supporting_facts", [])] + [("C", f) for f in q.get("conflicting_facts", [])]
        ids, lines, n = [], {}, {"S": 0, "C": 0}
        for side, f in items:
            n[side] += 1
            iid = f"{side}{n[side]}"
            ids.append((iid, side, f))
            lines[iid] = f"{iid}【{f['fact_id']}】{_quote(ev, f)}"
        if not ids:
            return [], 0
        head = f"问题：{q['question']}\n结论：{q['conclusion']}\n\n"
        got = _parse_items(judge.json("validjudge", VALID_JUDGE, head + "\n\n".join(lines.values())))
        lost = [iid for iid, _, _ in ids if iid not in got]
        if lost:
            try:
                again = _parse_items(
                    judge.json(
                        "validjudge-retry",
                        VALID_JUDGE,
                        head + RETRY_NOTE + "\n\n" + "\n\n".join(lines[i] for i in lost),
                    )
                )
            except Exception:  # noqa: BLE001  重问是补救，失败时这些条目记 missing，不中断整轮评测
                again = {}
            got.update({i: again[i] for i in lost if i in again})
        miss = {"verdict": "missing", "why": MISSING_WHY}
        return [(iid, side, f, got.get(iid, miss)) for iid, side, f in ids], len(lost)

    judged = pmap(judge_q, mine)
    t_valid = {"valid": 0, "partial": 0, "invalid": 0}
    t_side = {"支撑": {"valid": 0, "partial": 0, "invalid": 0}, "冲突": {"valid": 0, "partial": 0, "invalid": 0}}
    n_missing = {"支撑": 0, "冲突": 0}
    n_retried = 0
    rows = []
    for q, (res, n_lost) in zip(mine, judged, strict=True):
        n_retried += n_lost
        for _iid, side, f, v in res:
            vd = v.get("verdict")
            sd = "支撑" if side == "S" else "冲突"
            if vd in t_valid:
                t_valid[vd] += 1
                t_side[sd][vd] += 1
            else:
                vd = "missing"
                n_missing[sd] += 1
            rows.append(
                {
                    "专题": td.name,
                    "题号": q["question_id"],
                    "类别": sd,
                    "fact_id": f["fact_id"],
                    "原文": _quote(ev, f).replace("\n", " ")[:300],
                    "模型判定": vd,
                    "理由": v.get("why", ""),
                    "人工判定": "",
                }
            )

    # 结论一致性（修订版参考结论），逐题并发
    def concl_one(q):
        g = gold.get(q["question_id"])
        if not g:
            return None
        r = judge.json(
            "concljudge",
            CONCL_PROMPT,
            f"问题：{g['question']}\n\n标准结论：{g['conclusion']}\n\n系统结论：{q.get('conclusion', '')}",
        )
        return {"question_id": q["question_id"], "label": r.get("label"), "why": r.get("why")}

    labels = [x for x in pmap(concl_one, mine) if x]
    n_items = sum(t_valid.values())
    entry = {
        "match_points_of_32": s.get("exact_match_points_of_32"),
        "matching": s.get("matching"),
        "evidence": s["evidence"],
        "supporting": {k: s["supporting"][k] for k in ("P", "R")},
        "conflicting": {k: s["conflicting"][k] for k in ("P", "R")},
        "validity": t_valid,
        # 有效率分母只含裁判给出判断的条目；missing = 重问后仍漏判的条数，retried = 首轮漏判、发起重问的条数
        "valid_rate": round(t_valid["valid"] / n_items, 3) if n_items else None,
        "missing": sum(n_missing.values()),
        "missing_by_side": n_missing,
        "retried": n_retried,
        "conclusions": labels,
    }
    return {
        "name": td.name,
        "entry": entry,
        "rows": rows,
        "valid": t_valid,
        "side": t_side,
        "missing": n_missing,
        "retried": n_retried,
        "labels": labels,
    }


def main(root: str, out: str):
    root, out = Path(root), Path(out)
    judge = get_llm("judge")
    topics = sorted(p for p in root.iterdir() if (p / "evidence_samples.json").exists())
    done = [r for r in pmap(lambda td: _work_topic(td, out, judge), topics, workers=3) if r]

    report, rows = {"topics": {}}, []
    tot = {"valid": 0, "partial": 0, "invalid": 0}
    tot_side = {s: {"valid": 0, "partial": 0, "invalid": 0} for s in ("支撑", "冲突")}
    tot_missing = {s: 0 for s in ("支撑", "冲突")}
    tot_retried = 0
    concl_pts, concl_n, concl_exact = 0.0, 0, 0
    for r in done:
        report["topics"][r["name"]] = r["entry"]
        rows.extend(r["rows"])
        tot_retried += r["retried"]
        for s in tot_missing:
            tot_missing[s] += r["missing"][s]
        for k in tot:
            tot[k] += r["valid"][k]
            tot_side["支撑"][k] += r["side"]["支撑"][k]
            tot_side["冲突"][k] += r["side"]["冲突"][k]
        for lab in r["labels"]:
            concl_pts += {"一致": 1.0, "部分一致": 0.5}.get(lab.get("label"), 0.0)
            concl_exact += lab.get("label") == "一致"
            concl_n += 1

    n_all = sum(tot.values())
    tp = list(report["topics"].values())
    avg = lambda f: round(sum(f(t) for t in tp) / len(tp), 3) if tp else None  # noqa: E731
    report["summary"] = {
        "有效率": round(tot["valid"] / n_all, 3) if n_all else None,
        "有效率_含较弱": round((tot["valid"] + tot["partial"]) / n_all, 3) if n_all else None,
        "支撑有效率": round(tot_side["支撑"]["valid"] / max(1, sum(tot_side["支撑"].values())), 3),
        "冲突有效率": round(tot_side["冲突"]["valid"] / max(1, sum(tot_side["冲突"].values())), 3),
        "支撑召回": avg(lambda t: t["supporting"]["R"]),
        "冲突召回": avg(lambda t: t["conflicting"]["R"]),
        "证据召回": avg(lambda t: t["evidence"]["R"]),
        "匹配分_修订版_语义": avg(lambda t: t["match_points_of_32"] or 0),
        "结论一致率_修订版": round(concl_pts / concl_n, 3) if concl_n else None,
        # 95% Wilson 区间：样本小，两组差异落在区间内时不能据此改默认配置；"严格一致"不把部分一致记 0.5
        "结论严格一致率": round(concl_exact / concl_n, 3) if concl_n else None,
        "95CI": {
            "有效率": wilson(tot["valid"], n_all),
            "有效率_含较弱": wilson(tot["valid"] + tot["partial"], n_all),
            "支撑有效率": wilson(tot_side["支撑"]["valid"], sum(tot_side["支撑"].values())),
            "冲突有效率": wilson(tot_side["冲突"]["valid"], sum(tot_side["冲突"].values())),
            "结论严格一致率": wilson(concl_exact, concl_n),
        },
        # 证据条数（各有效率与 95CI 的分母）不含 missing；missing 单列，retried 为首轮漏判后发起重问的条数
        "n": {"证据条数": n_all, "题数": concl_n},
        "missing": sum(tot_missing.values()),
        "missing_by_side": tot_missing,
        "retried": tot_retried,
    }
    (out / "eval_valid.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(out / "抽查表.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()) if rows else ["专题"])
        w.writeheader()
        w.writerows(rows)
    print(f"{'专题':<14}{'匹配分':>7}{'证据R':>7}{'支撑R':>7}{'冲突R':>7}{'有效率':>7}{'漏判':>5}  结论")
    for name, t in report["topics"].items():
        print(
            f"{name[:12]:<14}{t['match_points_of_32']:>7}{t['evidence']['R']:>7}{t['supporting']['R']:>7}"
            f"{t['conflicting']['R']:>7}{t['valid_rate'] if t['valid_rate'] is not None else '–':>7}{t['missing']:>5}  "
            + " ".join(f"{c['question_id'][-1]}{c['label']}" for c in t["conclusions"])
        )
    print(json.dumps(report["summary"], ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
