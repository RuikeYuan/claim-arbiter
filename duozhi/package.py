"""
交卷打包：把一次运行的结果整理成提交压缩包，并逐项自检。

用法：python -m duozhi.package <测试集根目录> <运行输出根目录> [压缩包路径]

压缩包结构：
  字段说明.docx
  <专题名>/evidence.json conclusions.json confidence.json resolution.json causal.json audit.jsonl

自检（任何一项不通过都会列出，严重问题时不生成压缩包）：
  1. 每个专题五个文件齐全、是合法 JSON
  2. 证据、结论的字段与样例集一致（不多不少；结论中的证据条目另加 para_id，供按 (doc_id, para_id) 精确匹配）
  3. 每条证据的 quote 能在原文按 char_start/char_end 逐字定位
  4. 结论覆盖测试集的全部问题，每题至少一条支撑证据
  5. 结论引用的 fact_id 都能在 evidence.json 中找到
  6. 审计日志 audit.jsonl 哈希链完整、输出文件运行后未被改动（不通过只提醒：人工改判后重打包属正常）
"""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

from duozhi import audit
from duozhi.pipeline import load_questions

FILES = ("evidence.json", "conclusions.json", "confidence.json", "resolution.json", "causal.json")
EVIDENCE_KEYS = {"fact_id", "doc_id", "para_id", "quote", "char_start", "char_end", "fact_des", "argument", "entities"}
CONCL_KEYS = {"question_id", "question", "conclusion_id", "conclusion", "supporting_facts", "conflicting_facts"}
SUP_KEYS = {"fact_id", "doc_id", "para_id", "quote", "fact_des", "verdict_label"}
CONF_KEYS = SUP_KEYS | {"resolution_type"}
DOC = Path(__file__).resolve().parent.parent / "docs" / "字段说明.docx"


def check_topic(topic_dir: Path, out_dir: Path):
    errors, warns = [], []
    data = {}
    for f in FILES:
        p = out_dir / f
        if not p.exists():
            errors.append(f"缺少 {f}")
            continue
        try:
            data[f] = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            errors.append(f"{f} 不是合法 JSON：{e}")
    if errors:
        return errors, warns
    ev, cl = data["evidence.json"], data["conclusions.json"]
    for e in ev:
        if set(e) != EVIDENCE_KEYS:
            errors.append(
                f"证据 {e.get('fact_id')} 字段不一致：多 {sorted(set(e) - EVIDENCE_KEYS)} 少 {sorted(EVIDENCE_KEYS - set(e))}"
            )
            break
    raw = json.loads((topic_dir / "raw_documents.json").read_text(encoding="utf-8"))
    docs = {d["doc_id"]: d.get("content", "") for d in raw}
    bad = [e["fact_id"] for e in ev if docs.get(e["doc_id"], "")[e["char_start"] : e["char_end"]] != e["quote"]]
    if bad:
        errors.append(f"{len(bad)} 条证据的 quote 无法在原文定位：{bad[:5]}")
    ids = {e["fact_id"] for e in ev}
    try:
        want = {q["question_id"] for q in load_questions(topic_dir)}
    except (FileNotFoundError, ValueError) as e:
        want = set()
        warns.append(f"读不到问题清单，未核对是否每题都有结论：{e}")
    got = {q.get("question_id") for q in cl}
    if want - got:
        errors.append(f"缺少问题的结论：{sorted(want - got)}")
    for q in cl:
        if set(q) != CONCL_KEYS:
            errors.append(
                f"结论 {q.get('question_id')} 字段不一致：多 {sorted(set(q) - CONCL_KEYS)} 少 {sorted(CONCL_KEYS - set(q))}"
            )
        if not q.get("supporting_facts"):
            errors.append(f"结论 {q.get('question_id')} 没有支撑证据")
        if not (q.get("conclusion") or "").strip():
            errors.append(f"结论 {q.get('question_id')} 为空")
        for side, keys in (("supporting_facts", SUP_KEYS), ("conflicting_facts", CONF_KEYS)):
            for f in q.get(side, []):
                if set(f) != keys:
                    errors.append(f"{q.get('question_id')} {side} 条目字段不一致：{sorted(set(f) ^ keys)}")
                    break
                if f["fact_id"] not in ids:
                    errors.append(f"{q.get('question_id')} 引用了 evidence.json 中不存在的 {f['fact_id']}")
        if not q.get("conflicting_facts"):
            warns.append(f"结论 {q.get('question_id')} 没有冲突证据")
    if not data["confidence.json"]:
        warns.append("confidence.json 为空")
    if not data["resolution.json"]:
        warns.append("resolution.json 为空")
    for r in data["resolution.json"]:
        if not (r.get("minority_opinion") or "").strip() or not (r.get("reopen_if") or "").strip():
            warns.append(f"消解记录 {r.get('question_id')}/{r.get('group_id')} 缺少少数意见或重启条件")
            break
    if not data["causal.json"]:
        warns.append("causal.json 为空")
    ok, problems, _ = audit.verify(out_dir)
    if not ok:
        warns.append("审计链校验未通过：" + "；".join(problems[:3]))
    return errors, warns


def main(root: str, out: str, dest: str | None = None) -> int:
    root, out = Path(root), Path(out)
    topics = [td for td in sorted(root.iterdir()) if (td / "raw_documents.json").exists()]
    dest = Path(dest) if dest else out / f"提交-{out.name}.zip"
    all_err = 0
    print(f"测试集专题 {len(topics)} 个，运行输出：{out}")
    for td in topics:
        od = out / td.name
        if not od.exists():
            print(f"✗ {td.name}：没有运行输出")
            all_err += 1
            continue
        errs, warns = check_topic(td, od)
        mark = "✗" if errs else ("!" if warns else "✓")
        print(
            f"{mark} {td.name}：{'通过' if not errs else f'{len(errs)} 个问题'}"
            + (f"，{len(warns)} 个提醒" if warns else "")
        )
        for e in errs:
            print(f"    问题：{e}")
        for w in warns:
            print(f"    提醒：{w}")
        all_err += len(errs)
    if all_err:
        print(f"\n共 {all_err} 个问题，未生成压缩包。修复后重跑相应专题再打包。")
        return 1
    if not DOC.exists():
        print(f"\n提醒：未找到 {DOC}，压缩包中将缺少字段说明。")
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        if DOC.exists():
            z.write(DOC, "字段说明.docx")
        for td in topics:
            for f in FILES:
                z.write(out / td.name / f, f"{td.name}/{f}")
            if (out / td.name / audit.AUDIT_FILE).exists():
                z.write(out / td.name / audit.AUDIT_FILE, f"{td.name}/{audit.AUDIT_FILE}")
    print(f"\n全部通过，已生成：{dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
