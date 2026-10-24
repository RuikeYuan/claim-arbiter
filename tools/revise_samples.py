"""
生成修订版样例集：修正标准证据中无法在原文定位的引文、错误的文档编号，并按 sample_revisions.json 改正与原文不符的结论。
发榜方已确认样例只是参考、应以原文为准；修订版用于更可靠的自评，原样例不动。

用法：python tools/revise_samples.py <样例集根目录> <输出根目录>
      python tools/revise_samples.py data/样例集-拓尔思-20261012 data/样例集-修订
输出：与样例同构的目录 + 修订记录.json / 修订记录.md（逐条说明改了什么、为什么）
"""

from __future__ import annotations

import json
import shutil
import sys
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).resolve().parent
MIN_SIM = 0.8  # 模糊定位的最低相似度（命中字符 / 引文长度）


def para_at(doc: dict, pos: int) -> str | None:
    for p in doc.get("paragraphs", []):
        if p["char_start"] <= pos < p["char_end"]:
            return p["para_id"]
    return None


def fuzzy_locate(quote: str, content: str):
    """在原文中找与引文最相近的连续片段，返回 (start, end, 相似度)"""
    if not quote or not content:
        return None
    # 先用引文开头、结尾的短片段锚定大致位置，再在附近做细比对，避免对长文全量比对
    anchors = [content.find(quote[i : i + 12]) for i in range(0, max(1, len(quote) - 12), max(1, len(quote) // 8))]
    anchors = [a for a in anchors if a >= 0]
    lo = max(0, min(anchors) - len(quote)) if anchors else 0
    hi = min(len(content), max(anchors) + 2 * len(quote)) if anchors else len(content)
    window = content[lo:hi]
    sm = SequenceMatcher(None, quote, window, autojunk=False)
    blocks = [b for b in sm.get_matching_blocks() if b.size >= 6]
    if not blocks:
        return None
    s, e = lo + blocks[0].b, lo + blocks[-1].b + blocks[-1].size
    sim = sum(b.size for b in blocks) / len(quote)
    return s, e, round(sim, 3)


def fix_item(item: dict, docs: dict) -> tuple[dict | None, str]:
    """返回 (修正后的条目或 None=剔除, 说明；说明为空表示无需修改)"""
    q, did = item.get("quote", ""), item.get("doc_id")
    doc = docs.get(did)
    if doc:
        c = doc["content"]
        if c[item.get("char_start", -1) : item.get("char_end", -1)] == q:
            pid = para_at(doc, item["char_start"])
            if pid and pid != item.get("para_id"):
                return {**item, "para_id": pid}, f"段落编号 {item.get('para_id')} 与引文位置不符，改为 {pid}"
            return item, ""
        i = c.find(q)
        if i >= 0:
            pid = para_at(doc, i) or item.get("para_id")
            return {**item, "char_start": i, "char_end": i + len(q), "para_id": pid}, f"字符位置修正为 {i}–{i + len(q)}"
        hit = fuzzy_locate(q, c)
        if hit and hit[2] >= MIN_SIM:
            s, e, sim = hit
            return (
                {
                    **item,
                    "quote": c[s:e],
                    "char_start": s,
                    "char_end": e,
                    "para_id": para_at(doc, s) or item.get("para_id"),
                },
                f"引文与原文不完全一致（相似度 {sim}），改为原文对应片段",
            )
    # 文档不存在或本文档找不到：在全部文档中查找
    best = None
    for d2, doc2 in docs.items():
        c2 = doc2["content"]
        i = c2.find(q)
        if i >= 0:
            best = (d2, i, i + len(q), 1.0)
            break
        hit = fuzzy_locate(q, c2)
        if hit and hit[2] >= MIN_SIM and (best is None or hit[2] > best[3]):
            best = (d2, *hit)
    if not best:
        # 整段找不到时，退而保留原文中确实存在的首句：在含该句的文档里选与整段引文用词最接近的一篇
        first = q.split("。")[0] + "。" if "。" in q else ""
        grams = {q[i : i + 4] for i in range(len(q) - 3)}
        cands = [
            (sum(g in d2c["content"] for g in grams), d2)
            for d2, d2c in docs.items()
            if len(first) >= 15 and first in d2c["content"]
        ]
        if cands:
            _, d2 = max(cands, key=lambda x: (x[0], -int(x[1].split("_")[-1]) if x[1].split("_")[-1].isdigit() else 0))
            i = docs[d2]["content"].find(first)
            c2 = docs[d2]["content"]
            return (
                {
                    **item,
                    "doc_id": d2,
                    "quote": first,
                    "char_start": i,
                    "char_end": i + len(first),
                    "para_id": para_at(docs[d2], i) or item.get("para_id"),
                },
                f"整段引文在原文中找不到（原引用 {did}{'，该文档不存在' if not doc else ''}），只保留原文中存在的首句，定位到 {d2}",
            )
    if best:
        d2, s, e, sim = best
        c2 = docs[d2]["content"]
        why = f"原引用 {did} {'不存在' if not doc else '中找不到该引文'}，在 {d2} 找到（相似度 {sim}）"
        return {
            **item,
            "doc_id": d2,
            "quote": c2[s:e],
            "char_start": s,
            "char_end": e,
            "para_id": para_at(docs[d2], s) or item.get("para_id"),
        }, why
    return None, f"引文在原文中找不到（原引用 {did}{'，该文档不存在' if not doc else ''}），剔除"


def main(src: str, dst: str):
    src, dst = Path(src), Path(dst)
    rev = json.loads((HERE / "sample_revisions.json").read_text(encoding="utf-8"))
    log = []
    for td in sorted(p for p in src.iterdir() if (p / "raw_documents.json").exists()):
        od = dst / td.name
        od.mkdir(parents=True, exist_ok=True)
        shutil.copy(td / "raw_documents.json", od / "raw_documents.json")
        docs = {d["doc_id"]: d for d in json.loads((td / "raw_documents.json").read_text(encoding="utf-8"))}
        ev = json.loads((td / "evidence_samples.json").read_text(encoding="utf-8"))
        cl = json.loads((td / "conclusions.json").read_text(encoding="utf-8"))
        new_ev, by_fid, dropped = [], {}, set()
        for it in ev:
            fixed, why = fix_item(it, docs)
            if why:
                log.append(
                    {
                        "topic": td.name,
                        "fact_id": it["fact_id"],
                        "action": "剔除" if fixed is None else "修正",
                        "why": why,
                    }
                )
            if fixed is None:
                dropped.add(it["fact_id"])
            else:
                new_ev.append(fixed)
                by_fid[fixed["fact_id"]] = fixed
        # 结论里的证据引用与证据表保持一致
        for q in cl:
            for side in ("supporting_facts", "conflicting_facts"):
                keep = []
                for f in q.get(side, []):
                    if f["fact_id"] in dropped:
                        continue
                    e = by_fid.get(f["fact_id"])
                    if e:
                        f = {**f, "doc_id": e["doc_id"], "quote": e["quote"]}
                    else:
                        fixed, why = fix_item(f | {"char_start": -1, "char_end": -1}, docs)
                        if fixed is None:
                            log.append(
                                {
                                    "topic": td.name,
                                    "fact_id": f["fact_id"],
                                    "action": "剔除",
                                    "why": "结论引用的证据：" + why,
                                }
                            )
                            continue
                        f = {k: fixed[k] for k in f if k in fixed} | {
                            "doc_id": fixed["doc_id"],
                            "quote": fixed["quote"],
                        }
                    keep.append(f)
                q[side] = keep
        # 人工修订：结论改为与原文一致
        n = len(new_ev)
        for r in rev.get("conclusions", []):
            if r["topic"] != td.name:
                continue
            for q in cl:
                if q["question_id"] != r["question_id"]:
                    continue
                old = q["conclusion"]
                q["conclusion"] = r["conclusion"]
                for a in r.get("add_supporting", []):
                    doc = docs[a["doc_id"]]
                    p = next(x for x in doc["paragraphs"] if x["para_id"] == a["para_id"])
                    n += 1
                    fid = f"fact_r{n:03d}"
                    quote = doc["content"][p["char_start"] : p["char_end"]]
                    new_ev.append(
                        {
                            "fact_id": fid,
                            "doc_id": a["doc_id"],
                            "para_id": a["para_id"],
                            "quote": quote,
                            "char_start": p["char_start"],
                            "char_end": p["char_end"],
                            "fact_des": a["fact_des"],
                            "argument": a["argument"],
                            "entities": a["entities"],
                        }
                    )
                    q["supporting_facts"].append(
                        {
                            "fact_id": fid,
                            "doc_id": a["doc_id"],
                            "quote": quote,
                            "fact_des": a["fact_des"],
                            "verdict_label": a["verdict_label"],
                        }
                    )
                log.append(
                    {
                        "topic": td.name,
                        "fact_id": r["question_id"],
                        "action": "改结论",
                        "why": r["why"],
                        "before": old,
                        "after": r["conclusion"],
                    }
                )
        (od / "evidence_samples.json").write_text(json.dumps(new_ev, ensure_ascii=False, indent=1), encoding="utf-8")
        (od / "conclusions.json").write_text(json.dumps(cl, ensure_ascii=False, indent=1), encoding="utf-8")
    (dst / "修订记录.json").write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    md = [
        "# 样例集修订记录",
        "",
        "依据：发榜方确认样例只是参考、应以原文为准。原样例未改动。",
        "",
        "| 专题 | 条目 | 处理 | 说明 |",
        "|---|---|---|---|",
    ]
    md += [f"| {r['topic']} | {r['fact_id']} | {r['action']} | {r['why']} |" for r in log]
    (dst / "修订记录.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    for r in log:
        print(f"{r['action']:<4} {r['topic'][:10]:<12} {r['fact_id']:<10} {r['why']}")
    print(f"\n共 {len(log)} 处修订 → {dst}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
