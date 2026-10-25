"""
MCP 服务器：把本系统的研判能力作为标准 MCP 工具提供给第三方智能体或客户端（Claude Desktop、Cursor、发榜方智能体平台等）。

用法：python -m duozhi.mcp_server [--data data] [--runs runs/mcp]
客户端配置示例（Claude Desktop / Cursor 的 mcpServers）：
  "claim-arbiter": {"command": "<项目>/.venv/Scripts/python.exe", "args": ["-m", "duozhi.mcp_server"], "cwd": "<项目>"}

工具：
  list_topics        列出可研判的专题及是否已有结果
  run_topic          对一个专题运行多智能体研判（可传入自定义问题），返回各题结论与置信度
  get_conclusions    读取已有结果：结论、置信度、支撑/冲突证据数
  trace_conclusion   三级溯源：结论 → 证据 → 来源段落原文（含字符位置）
  get_resolution     冲突消解记录（消解类型、理由、少数意见、重启条件）
  verify_audit       校验研判过程哈希链，确认结果未被篡改
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional

from loguru import logger

from duozhi import audit
from duozhi.mcp import Tool, serve

DATA = Path("data")
RUNS = Path("runs/mcp")


def _topics() -> List[Path]:
    return sorted(p.parent for p in DATA.glob("**/raw_documents.json"))


def _topic(name: str) -> Path:
    """按专题名精确或部分匹配；匹配不到或不唯一时报错并列出候选"""
    ts = _topics()
    hit = [t for t in ts if t.name == name] or [t for t in ts if name in t.name]
    if len(hit) != 1:
        raise ValueError(f"专题 {name!r} {'不存在' if not hit else '不唯一'}；可选：{[t.name for t in hit or ts]}")
    return hit[0]


def _load(out: Path, name: str):
    p = out / name
    if not p.exists():
        raise FileNotFoundError(f"{out.name} 还没有研判结果，先调用 run_topic")
    return json.loads(p.read_text(encoding="utf-8"))


def list_topics() -> Dict:
    rows = []
    for t in _topics():
        docs = json.loads((t / "raw_documents.json").read_text(encoding="utf-8"))
        rows.append(
            {"topic": t.name, "documents": len(docs), "has_result": (RUNS / t.name / "conclusions.json").exists()}
        )
    return {"topics": rows}


def get_conclusions(topic: str) -> Dict:
    out = RUNS / _topic(topic).name
    confs = {c["question_id"]: c.get("conclusion_confidence", {}) for c in _load(out, "confidence.json")}
    return {
        "topic": out.name,
        "conclusions": [
            {
                "question_id": q["question_id"],
                "question": q["question"],
                "conclusion": q["conclusion"],
                "confidence": confs.get(q["question_id"], {}).get("score"),
                "tier": confs.get(q["question_id"], {}).get("tier"),
                "supporting": len(q["supporting_facts"]),
                "conflicting": len(q["conflicting_facts"]),
            }
            for q in _load(out, "conclusions.json")
        ],
    }


def run_topic(topic: str, questions: Optional[List[Dict]] = None, mode: str = "multi") -> Dict:
    from duozhi.pipeline import TopicRun, load_questions

    td = _topic(topic)
    qs = questions or load_questions(td)
    old = os.environ.get("DUOZHI_MODE")
    os.environ["DUOZHI_MODE"] = "single" if mode == "single" else ""
    try:
        TopicRun(td, [{"question_id": q["question_id"], "question": q["question"]} for q in qs]).run(RUNS / td.name)
    finally:
        os.environ["DUOZHI_MODE"] = old or ""
    return get_conclusions(td.name) | {"audit": verify_audit(td.name)}


def trace_conclusion(topic: str, question_id: str) -> Dict:
    from duozhi.corpus import TopicCorpus

    td = _topic(topic)
    out = RUNS / td.name
    q = next((x for x in _load(out, "conclusions.json") if x["question_id"] == question_id), None)
    if not q:
        raise ValueError(f"没有题号 {question_id}")
    ev = {e["fact_id"]: e for e in _load(out, "evidence.json")}
    corpus = TopicCorpus.load(td)

    def link(f, side):
        e = ev.get(f["fact_id"], {})
        d = corpus.docs.get(e.get("doc_id"), {})
        return {
            "side": side,
            "fact_id": f["fact_id"],
            "verdict_label": f.get("verdict_label"),
            "resolution_type": f.get("resolution_type"),
            "fact_des": e.get("fact_des"),
            "argument": e.get("argument"),
            "source": {
                "doc_id": e.get("doc_id"),
                "para_id": e.get("para_id"),
                "title": d.get("title"),
                "publish_time": d.get("publish_time"),
                "url": d.get("content_url"),
                "source_credibility": d.get("source_credibility"),
                "char_start": e.get("char_start"),
                "char_end": e.get("char_end"),
                "paragraph": d.get("content", "")[e.get("char_start", 0) : e.get("char_end", 0)],
            },
        }

    return {
        "question": q["question"],
        "conclusion": q["conclusion"],
        "evidence": [link(f, "support") for f in q["supporting_facts"]]
        + [link(f, "conflict") for f in q["conflicting_facts"]],
    }


def get_resolution(topic: str, question_id: Optional[str] = None) -> Dict:
    out = RUNS / _topic(topic).name
    recs = _load(out, "resolution.json")
    return {"resolution": [r for r in recs if not question_id or r.get("question_id") == question_id]}


def verify_audit(topic: str) -> Dict:
    ok, problems, summary = audit.verify(RUNS / _topic(topic).name)
    return {"ok": ok, "problems": problems, **summary}


def _s(props: Dict, required: List[str] = ()) -> Dict:
    return {"type": "object", "properties": props, "required": list(required)}


TOPIC = {"type": "string", "description": "专题名（可写部分名称）"}
QID = {"type": "string", "description": "题号，如 q_001"}
TOOLS = [
    Tool("list_topics", "列出可研判的专题、素材数及是否已有研判结果", _s({}), list_topics),
    Tool(
        "run_topic",
        "对一个专题运行多智能体可信研判（辩护人、核查员、仲裁者、证据挑选员、审校员），返回各题结论、置信度与审计校验结果。耗时数分钟。",
        _s(
            {
                "topic": TOPIC,
                "questions": {
                    "type": "array",
                    "description": "可选，自定义问题；缺省用专题自带的问题",
                    "items": _s(
                        {"question_id": {"type": "string"}, "question": {"type": "string"}}, ["question_id", "question"]
                    ),
                },
                "mode": {
                    "type": "string",
                    "enum": ["multi", "single"],
                    "description": "multi=多智能体（默认），single=单智能体基线",
                },
            },
            ["topic"],
        ),
        run_topic,
    ),
    Tool("get_conclusions", "读取专题已有的结论、置信度与证据数", _s({"topic": TOPIC}, ["topic"]), get_conclusions),
    Tool(
        "trace_conclusion",
        "三级溯源：给出某题结论的每条支撑/冲突证据及其来源文档、段落原文与字符位置",
        _s({"topic": TOPIC, "question_id": QID}, ["topic", "question_id"]),
        trace_conclusion,
    ),
    Tool(
        "get_resolution",
        "冲突消解记录：冲突点、消解类型、排除理由、少数意见与重启条件",
        _s({"topic": TOPIC, "question_id": QID}, ["topic"]),
        get_resolution,
    ),
    Tool(
        "verify_audit",
        "校验研判过程哈希链与输出文件摘要，确认结果未被篡改",
        _s({"topic": TOPIC}, ["topic"]),
        verify_audit,
    ),
]


def main():
    global DATA, RUNS
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(DATA))
    ap.add_argument("--runs", default=str(RUNS))
    a = ap.parse_args()
    DATA, RUNS = Path(a.data), Path(a.runs)
    logger.remove()
    logger.add(sys.stderr, level="INFO")  # stdout 只留给 MCP 消息
    serve("claim-arbiter", TOOLS)


if __name__ == "__main__":
    main()
