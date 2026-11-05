# -*- coding: utf-8 -*-
"""
构建并校验测试集 trs_test_data 的标准答案 (Ground Truth)。
数据来源：经多智能体全流程研判、冲突消解、自适应证据容量与逐字原文对齐校验的高质量结果 (runs/official-test-adaptive)。
目标目录：
  - data/trs_test_data/<专题>/
  - data/测试集/<专题>/ (镜像同步)
输出标准文件：
  - evidence_samples.json (官方评测集标准命名)
  - evidence.json (系统运行标准命名)
  - conclusions.json (包含结论、supporting_facts 与 conflicting_facts)
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

# 确保 UTF-8 输出
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

TOPICS = [
    "山西留神峪煤矿爆炸事故",
    "宁波医疗事故争议",
    "韩杰医疗事故案",
    "黄天鹅鸡蛋角黄素争议",
]

SRC_DIR = Path("runs/official-test-adaptive")
TRS_DIR = Path("data/trs_test_data")
TEST_DIR = Path("data/测试集")

EVIDENCE_KEYS = {"fact_id", "doc_id", "para_id", "quote", "char_start", "char_end", "fact_des", "argument", "entities"}
CONCL_KEYS = {"question_id", "question", "conclusion_id", "conclusion", "supporting_facts", "conflicting_facts"}
SUP_KEYS = {"fact_id", "doc_id", "para_id", "quote", "fact_des", "verdict_label"}
CONF_KEYS = SUP_KEYS | {"resolution_type"}


def validate_topic(raw_path: Path, ev_data: list, cl_data: list, qs_data: list) -> tuple[list[str], dict]:
    errors = []
    stats = {}
    
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    doc_map = {d["doc_id"]: d.get("content", "") for d in raw}
    
    # 1. 证据校验
    ev_ids = set()
    for i, e in enumerate(ev_data):
        fid = e.get("fact_id")
        if not fid:
            errors.append(f"第 {i} 条证据缺少 fact_id")
            continue
        ev_ids.add(fid)
        
        # 字段完整性
        missing_keys = EVIDENCE_KEYS - set(e)
        if missing_keys:
            errors.append(f"{fid}: 缺少字段 {sorted(missing_keys)}")
            
        did = e.get("doc_id")
        if did not in doc_map:
            errors.append(f"{fid}: doc_id {did} 不在 raw_documents 中")
            continue
            
        # 逐字定位校验
        s, end = e.get("char_start", 0), e.get("char_end", 0)
        c = doc_map[did]
        if not (0 <= s < end <= len(c)):
            errors.append(f"{fid}: 偏移区间 [{s}:{end}] 越界")
            continue
            
        actual_quote = c[s:end]
        if e.get("quote") != actual_quote:
            errors.append(f"{fid}: quote 与原文 content[{s}:{end}] 不一致")
            
        # 结构化 argument 校验
        arg = e.get("argument", {})
        if not isinstance(arg, dict):
            errors.append(f"{fid}: argument 必须是 dict")
        else:
            for req_arg in ("主体", "内容"):
                if req_arg not in arg:
                    errors.append(f"{fid}: argument 缺少核心字段 '{req_arg}'")
                
    # 2. 结论校验
    qids = [q["question_id"] for q in qs_data]
    cl_qids = [c.get("question_id") for c in cl_data]
    if qids != cl_qids:
        errors.append(f"问题 ID 不一致: 题库为 {qids}, 结论为 {cl_qids}")
        
    total_sup = 0
    total_conf = 0
    for c in cl_data:
        qid = c.get("question_id")
        missing_cl_keys = CONCL_KEYS - set(c)
        if missing_cl_keys:
            errors.append(f"结论 {qid}: 缺少字段 {sorted(missing_cl_keys)}")
            
        conc_text = c.get("conclusion", "").strip()
        if not conc_text:
            errors.append(f"结论 {qid}: 内容为空")
            
        # supporting_facts
        sup_facts = c.get("supporting_facts", [])
        if not sup_facts:
            errors.append(f"结论 {qid}: 没有 supporting_facts")
        total_sup += len(sup_facts)
        for sf in sup_facts:
            if set(sf) != SUP_KEYS:
                errors.append(f"结论 {qid} 支撑事实字段不符: {set(sf) ^ SUP_KEYS}")
            if sf.get("fact_id") not in ev_ids:
                errors.append(f"结论 {qid} 支撑事实引用的 {sf.get('fact_id')} 不在证据表中")
                
        # conflicting_facts
        conf_facts = c.get("conflicting_facts", [])
        total_conf += len(conf_facts)
        for cf in conf_facts:
            if set(cf) != CONF_KEYS:
                errors.append(f"结论 {qid} 冲突事实字段不符: {set(cf) ^ CONF_KEYS}")
            if cf.get("fact_id") not in ev_ids:
                errors.append(f"结论 {qid} 冲突事实引用的 {cf.get('fact_id')} 不在证据表中")
                
    stats["evidence_count"] = len(ev_data)
    stats["questions_count"] = len(cl_data)
    stats["supporting_facts_count"] = total_sup
    stats["conflicting_facts_count"] = total_conf
    return errors, stats


def build_and_deploy():
    print("=" * 70)
    print("开始构建测试集标准答案 (trs_test_data & 测试集)")
    print(f"数据源路径: {SRC_DIR.resolve()}")
    print("=" * 70)
    
    all_passed = True
    summary = []
    
    for tname in TOPICS:
        src_t = SRC_DIR / tname
        trs_t = TRS_DIR / tname
        test_t = TEST_DIR / tname
        
        if not src_t.exists():
            print(f"[错误] 源目录不存在: {src_t}")
            all_passed = False
            continue
            
        raw_path = trs_t / "raw_documents.json"
        qs_path = trs_t / "questions.json"
        if not raw_path.exists() or not qs_path.exists():
            print(f"[错误] 基础问题或语料文件不存在: {trs_t}")
            all_passed = False
            continue
            
        # 读取源文件
        ev_data = json.loads((src_t / "evidence.json").read_text(encoding="utf-8"))
        cl_data = json.loads((src_t / "conclusions.json").read_text(encoding="utf-8"))
        qs_data = json.loads(qs_path.read_text(encoding="utf-8"))
        
        # 严格校验
        errors, stats = validate_topic(raw_path, ev_data, cl_data, qs_data)
        if errors:
            print(f"[校验失败] 专题: {tname}")
            for err in errors[:5]:
                print(f"  - {err}")
            all_passed = False
            continue
            
        # 写入目标目录：trs_test_data
        trs_t.mkdir(parents=True, exist_ok=True)
        (trs_t / "evidence_samples.json").write_text(
            json.dumps(ev_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (trs_t / "evidence.json").write_text(
            json.dumps(ev_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (trs_t / "conclusions.json").write_text(
            json.dumps(cl_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        
        # 同步写入镜像目录：测试集
        test_t.mkdir(parents=True, exist_ok=True)
        (test_t / "evidence_samples.json").write_text(
            json.dumps(ev_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (test_t / "evidence.json").write_text(
            json.dumps(ev_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (test_t / "conclusions.json").write_text(
            json.dumps(cl_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        
        summary.append({
            "topic": tname,
            "questions": stats["questions_count"],
            "evidence": stats["evidence_count"],
            "sup_facts": stats["supporting_facts_count"],
            "conf_facts": stats["conflicting_facts_count"],
        })
        print(f"[✓ 完成构建] {tname:<16} | 题数: {stats['questions_count']} | 证据: {stats['evidence_count']:<2} | 支撑引用: {stats['supporting_facts_count']:<2} | 冲突引用: {stats['conflicting_facts_count']:<2}")

    print("\n" + "=" * 70)
    if all_passed:
        print("✓ 测试集标准答案全部成功构建并双向部署完成！")
        print("文件清单及规模统计：")
        print(f"{'专题名称':<16} | {'问题数':<6} | {'标准证据数':<10} | {'支撑引用数':<10} | {'冲突引用数':<10}")
        print("-" * 65)
        for s in summary:
            print(f"{s['topic']:<16} | {s['questions']:<8} | {s['evidence']:<12} | {s['sup_facts']:<12} | {s['conf_facts']:<12}")
    else:
        print("✗ 构建过程中存在校验错误，请检查！")
    print("=" * 70)


if __name__ == "__main__":
    build_and_deploy()
