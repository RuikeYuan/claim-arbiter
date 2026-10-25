"""
第三方智能体接入：在仲裁前征询外部智能体的意见，交给仲裁者参考，并写入推理轨迹与审计链。

配置文件：环境变量 DUOZHI_AGENTS 指定路径，缺省读当前目录 agents.json（样例见 agents.example.json）
  {"agents": [
    {"id": "source-auditor", "name": "来源独立性审计员", "transport": "mcp-stdio",
     "command": ["python", "tools/demo_agent_mcp.py"], "tool": "review_claims", "timeout": 120},
    {"id": "risk-desk", "name": "某业务研判智能体", "transport": "http",
     "url": "http://10.0.0.8:9000/review", "headers": {"Authorization": "Bearer ..."}}
  ]}
  transport = mcp-stdio：按 MCP 协议启动子进程并调用 tool；http：POST JSON，响应体为 JSON。
输入（AGENT_INPUT_SCHEMA）与输出（AGENT_OUTPUT_SCHEMA）约定见 docs/智能体接入.md。
外部智能体失败、超时或输出不合约定时只记录错误，不影响本系统研判。
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from pathlib import Path
from typing import Dict, List

from loguru import logger

from duozhi.mcp import StdioClient

INPUT_VERSION = "claim-arbiter/agent-input@1"
QUOTE_MAX = 400
STANCES = ("support", "oppose", "uncertain")


def load_agents() -> List[Dict]:
    p = Path(os.getenv("DUOZHI_AGENTS") or "agents.json")
    if not p.exists():
        return []
    cfg = json.loads(p.read_text(encoding="utf-8"))
    agents = [a for a in cfg.get("agents", []) if a.get("enabled", True)]
    for a in agents:
        a.setdefault("id", a.get("name", "agent"))
        a.setdefault("name", a["id"])
    return agents


def build_input(topic: str, q: Dict, evidence: List[Dict], advocates: List, checker: Dict) -> Dict:
    return {
        "version": INPUT_VERSION,
        "topic": topic,
        "question_id": q["question_id"],
        "question": q["question"],
        "claims": [{"claim_id": c["claim_id"], "text": c["text"]} for c in q["claims"]],
        "evidence": [
            {
                "para_id": e["para_id"],
                "doc_id": e["doc_id"],
                "publish_time": e["publish_time"],
                "source_level": e["source_level"],
                "source_credibility": e["source_credibility"],
                "cluster": e["cluster"],
                "fact_des": e["fact_des"],
                "quote": e["quote"][:QUOTE_MAX],
                "links": e["links"],
            }
            for e in evidence
        ],
        "advocates": advocates,
        "checker": checker,
    }


def normalize(out, claim_ids: set) -> Dict:
    """只保留约定字段；不认识的说法编号、立场丢弃，置信度截到 [0, 1]"""
    if not isinstance(out, dict):
        raise ValueError(f"输出应为 JSON 对象，实际为 {type(out).__name__}")
    ops = []
    for o in out.get("opinions") or []:
        if not isinstance(o, dict) or o.get("claim_id") not in claim_ids:
            continue
        stance = o.get("stance") if o.get("stance") in STANCES else "uncertain"
        try:
            conf = min(1.0, max(0.0, float(o.get("confidence", 0.5))))
        except (TypeError, ValueError):
            conf = 0.5
        ops.append(
            {
                "claim_id": o["claim_id"],
                "stance": stance,
                "confidence": conf,
                "reason": str(o.get("reason", ""))[:1000],
                "key_evidence": [str(x) for x in o.get("key_evidence") or []][:10],
            }
        )
    return {
        "summary": str(out.get("summary", ""))[:1000],
        "opinions": ops,
        "risks": [str(x)[:300] for x in out.get("risks") or []][:10],
    }


def _call(agent: Dict, payload: Dict):
    timeout = float(agent.get("timeout", 120))
    if agent.get("transport", "mcp-stdio") == "http":
        req = urllib.request.Request(
            agent["url"],
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", **agent.get("headers", {})},
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    cmd = list(agent["command"])
    if cmd and cmd[0] in ("python", "python3"):  # 用本系统同一个解释器，避免落到别的 Python 环境
        cmd[0] = sys.executable
    with StdioClient(cmd, timeout=timeout, cwd=agent.get("cwd")) as c:
        return c.call(agent.get("tool", "review_claims"), {"input": payload})


def consult(agents: List[Dict], payload: Dict, audit=None) -> List[Dict]:
    """依次征询各外部智能体；返回每个智能体的意见或错误"""
    from duozhi.audit import canonical, sha256

    claim_ids = {c["claim_id"] for c in payload["claims"]}
    results = []
    for a in agents:
        t0 = time.time()
        rec = {"id": a["id"], "name": a["name"], "transport": a.get("transport", "mcp-stdio")}
        try:
            rec |= {"ok": True, "output": normalize(_call(a, payload), claim_ids)}
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[{payload['question_id']}] 第三方智能体 {a['id']} 失败：{str(e)[:200]}")
            rec |= {"ok": False, "error": f"{e.__class__.__name__}: {str(e)[:300]}"}
        rec["secs"] = round(time.time() - t0, 1)
        if audit is not None:
            audit.append(
                "external_agent",
                agent=a["id"],
                transport=rec["transport"],
                question_id=payload["question_id"],
                ok=rec["ok"],
                input_sha256=sha256(canonical(payload)),
                output_sha256=sha256(canonical(rec.get("output") or rec.get("error"))),
            )
        results.append(rec)
    return results


def format_for_arbiter(results: List[Dict]) -> str:
    rows = []
    for r in results:
        if not r.get("ok"):
            continue
        o = r["output"]
        rows.append(f"【{r['name']}】{o['summary']}")
        for op in o["opinions"]:
            ev = "、".join(op["key_evidence"])
            rows.append(
                f"  说法 {op['claim_id']}：{op['stance']}（{op['confidence']:.2f}）{op['reason']}"
                + (f" 依据 {ev}" if ev else "")
            )
        rows += [f"  风险：{x}" for x in o["risks"]]
    return "\n".join(rows)
