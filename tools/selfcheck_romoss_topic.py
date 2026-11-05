# -*- coding: utf-8 -*-
"""自检：data/新选题/<专题> 下四个 JSON 文件的结构与逐字一致性。"""
import json
import os
import sys

TOPIC = "罗马仕充电宝爆燃与召回口径之争（2025.6–2026.10）"
D = os.path.join("data", "新选题", TOPIC)


def load(name):
    with open(os.path.join(D, name), encoding="utf-8") as f:
        return json.load(f)


docs = load("raw_documents.json")
qs = load("questions.json")
ev = load("evidence_samples.json")
cons = load("conclusions.json")

errors = []
warns = []

# --- raw_documents ---
para_map = {}
for i, doc in enumerate(docs):
    did = doc["doc_id"]
    if did != f"doc_{i+1:03d}":
        errors.append(f"{did}: doc_id 不连续")
    content = doc["content"]
    paras = doc["paragraphs"]
    if not (2 <= len(paras) <= 8):
        errors.append(f"{did}: 段落数 {len(paras)} 不在 2-8")
    prev_end = None
    for j, p in enumerate(paras, 1):
        if p["para_id"] != f"{did}#p{j}":
            errors.append(f"{did}: para_id 命名错误 {p['para_id']}")
        s, e = p["char_start"], p["char_end"]
        if e > len(content):
            errors.append(f"{p['para_id']}: char_end 越界")
            continue
        seg = content[s:e]
        if seg != seg.strip():
            errors.append(f"{p['para_id']}: 段首尾有空白")
        if not (40 <= len(seg) <= 500):
            errors.append(f"{p['para_id']}: 段长 {len(seg)} 不在 40-500")
        if prev_end is not None and s != prev_end + 1:
            errors.append(f"{p['para_id']}: char_start {s} != 上一段 char_end+1 {prev_end+1}")
        if content[s-1] != "\n" and s != 0:
            errors.append(f"{p['para_id']}: 段落之间不是单个 \\n")
        prev_end = e
        para_map[p["para_id"]] = (did, seg, s, e)
    if len(content) != paras[-1]["char_end"]:
        errors.append(f"{did}: content 尾部多出字符")

# --- evidence ---
if not (10 <= len(ev) <= 15):
    errors.append(f"evidence 数量 {len(ev)} 不在 10-15")
doc_by_id = {d["doc_id"]: d for d in docs}
seen = set()
for k, e in enumerate(ev, 1):
    fid = e["fact_id"]
    if fid != f"fact_{k:03d}":
        errors.append(f"{fid}: fact_id 不连续（第{k}条）")
    if fid in seen:
        errors.append(f"{fid}: fact_id 重复")
    seen.add(fid)
    pid = e["para_id"]
    if pid not in para_map:
        errors.append(f"{fid}: para_id {pid} 不存在")
        continue
    did, seg, s, e2 = para_map[pid]
    if e["doc_id"] != did:
        errors.append(f"{fid}: doc_id 与 para_id 不匹配")
    if (e["char_start"], e["char_end"]) != (s, e2):
        errors.append(f"{fid}: 偏移与段落不一致")
    if not (0 <= e["char_start"] < e["char_end"] <= len(doc_by_id[did]["content"])):
        errors.append(f"{fid}: 偏移越界")
        continue
    if e["quote"] not in doc_by_id[did]["content"][e["char_start"]:e["char_end"]]:
        errors.append(f"{fid}: quote 不是 content[start:end] 的子串")
    if e["quote"] != seg:
        errors.append(f"{fid}: quote 与该段原文不完全一致")
    if len(e["fact_des"]) > 60:
        errors.append(f"{fid}: fact_des {len(e['fact_des'])} 字 > 60")
    arg = e["argument"]
    for key in ("时间", "主体", "地点", "内容", "影响", "数值口径"):
        if key not in arg:
            errors.append(f"{fid}: argument 缺 {key}")
    if not (2 <= len(e["entities"]) <= 6):
        errors.append(f"{fid}: entities {len(e['entities'])} 个不在 2-6")
    if not arg.get("主体"):
        errors.append(f"{fid}: 主体为空")

# --- questions ---
qids = [q["question_id"] for q in qs]
if len(qs) != 3 or qids != ["q_001", "q_002", "q_003"]:
    errors.append(f"questions 数量/编号异常: {qids}")

# --- conclusions ---
if [c["question_id"] for c in cons] != qids:
    errors.append("conclusions question_id 与 questions 不一致")
if [c["conclusion_id"] for c in cons] != ["CL1", "CL2", "CL3"]:
    errors.append("conclusion_id 应为 CL1-CL3")
for c in cons:
    n = len(c["conclusion"])
    if not (80 <= n <= 200):
        errors.append(f"{c['conclusion_id']}: 结论 {n} 字不在 80-200")
    if c["question"] != next(q["question"] for q in qs if q["question_id"] == c["question_id"]):
        errors.append(f"{c['conclusion_id']}: question 与 questions.json 不一致")
    if len(c["supporting_facts"]) < 2:
        errors.append(f"{c['conclusion_id']}: supporting_facts < 2")
    if len(c["conflicting_facts"]) < 1:
        errors.append(f"{c['conclusion_id']}: conflicting_facts < 1")
    for bucket in ("supporting_facts", "conflicting_facts"):
        for f in c[bucket]:
            fid = f["fact_id"]
            if fid not in seen:
                errors.append(f"{c['conclusion_id']}/{bucket}: {fid} 不在 evidence_samples")
            elif f["quote"] != next(x["quote"] for x in ev if x["fact_id"] == fid):
                errors.append(f"{c['conclusion_id']}/{bucket}: {fid} quote 与 evidence 不一致")

# --- coverage: 每题至少一条证据 ---
covered = set()
used = set()
for c in cons:
    covered.add(c["question_id"])
    for bucket in ("supporting_facts", "conflicting_facts"):
        used.update(f["fact_id"] for f in c[bucket])
missing = set(qids) - covered
if missing:
    errors.append(f"未覆盖问题: {missing}")
unused = seen - used
if unused:
    errors.append(f"未被任何结论引用的证据: {sorted(unused)}")

print("docs =", len(docs))
print("paras =", sum(len(d["paragraphs"]) for d in docs))
print("evidence =", len(ev))
print("questions =", len(qs))
print("conclusions =", len(cons))
print("paras lengths:", {d["doc_id"]: [len(d["content"][p["char_start"]:p["char_end"]]) for p in d["paragraphs"]] for d in docs})
print("conclusion lengths:", {c["conclusion_id"]: len(c["conclusion"]) for c in cons})
if errors:
    print("SELFCHECK FAIL:")
    for x in errors:
        print(" -", x)
    sys.exit(1)
print("SELFCHECK PASS")
