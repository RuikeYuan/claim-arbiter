"""提交前自检：把会直接导致 0 分的四类问题挡在交卷之前。

用法：
    python tools/precheck.py <专题目录> <提交目录>
    python tools/precheck.py <专题目录> <提交目录> --json   # 机器可读

检查项：
  1. 段落编号：每条证据的 (doc_id, para_id) 必须存在于 raw_documents.json
  2. 字面定位：quote 必须逐字等于 content[char_start:char_end]（或至少是该段落的子串）
  3. 三题结论不得字字重复（模板回显的典型特征）
  4. 结论越界：结论里的数字/专有名词必须能在本题语料中找到（防串题、防臆造）
  5. 字段可信：主体/地点 不是占位符，且（若填写）必须能在 quote 里找到
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

PLACEHOLDER = {"涉事机构", "关联现场", "上传文献源", "事件关键现场", "关联区域", "事件核心关联属地", "见原文", "无"}
CJK = re.compile(r"[\u4e00-\u9fff]{2,8}")
NUM = re.compile(r"\d+(?:\.\d+)?")
# 只对"像专有名词"的片段做越界检查，避免把普通短语误报
ORG_HINT = re.compile(r"(公司|集团|局|院|部|委|厅|网|社|台|报|大学|学院|中心|协会|实验室|委员会|银行|医院|政府|法院|检察院)")
GLUE = re.compile(r"[的是在和与对为将已并上了也都就还而或及其之]")


def load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def check(topic_dir: Path, sub_dir: Path) -> list[dict]:
    problems: list[dict] = []
    raw = load(topic_dir / "raw_documents.json")
    docs = {d["doc_id"]: d for d in raw}
    paras = {}
    for d in raw:
        pl = d["paragraphs"]
        if isinstance(pl, str):
            import ast

            pl = ast.literal_eval(pl)
        for p in pl:
            paras[(d["doc_id"], p["para_id"])] = (p["char_start"], p["char_end"])
    corpus_text = "\n".join(d["content"] for d in raw)

    # 1 & 2 证据定位
    ev_path = sub_dir / "evidence.json"
    if ev_path.exists():
        for e in load(ev_path):
            key = (e.get("doc_id"), e.get("para_id"))
            if key not in paras:
                problems.append({"level": "ERROR", "code": "PARA_NOT_FOUND", "detail": f"{key} 不在 raw_documents 中"})
                continue
            start, end = paras[key]
            quote = (e.get("quote") or "").strip()
            span = docs[key[0]]["content"][start:end].strip()
            if quote and span and quote != span:
                if quote in span or span in quote:
                    problems.append(
                        {"level": "WARN", "code": "QUOTE_PARTIAL", "detail": f"{key[1]} quote 与段落不一致（片段相同）"}
                    )
                else:
                    problems.append(
                        {"level": "ERROR", "code": "QUOTE_MISMATCH", "detail": f"{key[1]} quote 无法在该段逐字定位"}
                    )
            if (e.get("char_start"), e.get("char_end")) != (start, end):
                problems.append(
                    {
                        "level": "WARN",
                        "code": "SPAN_DRIFT",
                        "detail": f"{key[1]} char 区间 {e.get('char_start')}-{e.get('char_end')} 与官方段落 {start}-{end} 不一致",
                    }
                )
            # 5 字段
            arg = e.get("argument") or {}
            title = docs.get(key[0], {}).get("title", "") or ""
            for f in ("主体", "地点"):
                v = str(arg.get(f, "")).strip()
                if v in PLACEHOLDER:
                    problems.append({"level": "WARN", "code": "PLACEHOLDER", "detail": f"{key[1]} 的 {f} 是占位符「{v}」"})
                elif v and quote and v not in quote and v not in span and v not in title:
                    problems.append({"level": "WARN", "code": "FIELD_NOT_IN_QUOTE", "detail": f"{key[1]} 的 {f}「{v}」不在原文里"})

    # 3 & 4 结论
    cl_path = sub_dir / "conclusions.json"
    if cl_path.exists():
        cls = load(cl_path)
        texts = {q.get("conclusion", "").strip() for q in cls}
        if len(texts) < len(cls):
            problems.append({"level": "ERROR", "code": "DUP_CONCLUSION", "detail": f"{len(cls)} 题只有 {len(texts)} 种结论文字"})
        for q in cls:
            c = q.get("conclusion", "")
            for num in set(NUM.findall(c)):
                if num not in corpus_text:
                    problems.append(
                        {"level": "WARN", "code": "NUM_NOT_IN_CORPUS", "detail": f"{q.get('question_id')} 结论数字「{num}」语料里没有"}
                    )
            body = c
            for term in set(CJK.findall(body)):
                if term in corpus_text or not ORG_HINT.search(term) or len(term) < 3 or GLUE.search(term):
                    continue
                problems.append(
                    {"level": "WARN", "code": "TERM_NOT_IN_CORPUS", "detail": f"{q.get('question_id')} 疑似越界机构名「{term}」"}
                )
    return problems


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) < 2:
        print(__doc__)
        raise SystemExit(2)
    topic_dir, sub_dir = Path(args[0]), Path(args[1])
    problems = check(topic_dir, sub_dir)
    errors = [p for p in problems if p["level"] == "ERROR"]
    warns = [p for p in problems if p["level"] == "WARN"]
    if "--json" in sys.argv:
        print(json.dumps({"errors": errors, "warns": warns}, ensure_ascii=False, indent=1))
    else:
        print(f"检查 {sub_dir}")
        for p in errors + warns:
            print(f"  [{p['level']}] {p['code']}: {p['detail']}")
        print(f"\n结果：{len(errors)} 个致命问题，{len(warns)} 个警告" + ("（可提交）" if not errors else "（不可提交）"))
    raise SystemExit(1 if errors else 0)


if __name__ == "__main__":
    main()
