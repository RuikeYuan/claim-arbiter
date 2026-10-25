"""
第三方智能体示例：来源独立性审计员（MCP 服务器，只用标准库，不依赖本项目代码）

演示外部团队如何按 docs/智能体接入.md 的约定把自己的智能体接进研判流程：
实现一个 MCP 工具 review_claims，输入 {"input": <claim-arbiter/agent-input@1>}，输出意见 JSON。
本示例不调用大模型，按规则审计每个说法的证据来源：独立来源（同源簇）数量、最高来源等级、是否只有转述。
真实接入时把 review(...) 换成自己的模型或业务逻辑即可。

在 agents.json 中登记：
  {"id": "source-auditor", "name": "来源独立性审计员", "transport": "mcp-stdio",
   "command": ["python", "tools/demo_agent_mcp.py"], "tool": "review_claims"}
"""

import json
import sys

# 来源等级从高到低（与本系统 source_level 取值一致，未知等级排在最后）
LEVELS = ["官方程序记录", "官方表态", "权威媒体", "主流媒体", "当事人自述", "匿名信源", "自媒体转述"]


def review(inp: dict) -> dict:
    by_claim = {c["claim_id"]: {"asserts": [], "refutes": []} for c in inp.get("claims", [])}
    for e in inp.get("evidence", []):
        for lk in e.get("links", []):
            side = by_claim.get(lk.get("claim_id"), {}).get(lk.get("relation"))
            if side is not None:
                side.append(e)
    opinions, risks = [], []
    for cid, s in by_claim.items():
        pro, con = s["asserts"], s["refutes"]
        clusters = {e.get("cluster") for e in pro}
        best = min(
            (LEVELS.index(e["source_level"]) if e.get("source_level") in LEVELS else len(LEVELS) for e in pro),
            default=len(LEVELS),
        )
        if not pro:
            stance, conf, why = "uncertain", 0.3, "没有主张该说法的证据"
        elif len(clusters) >= 2 and best <= 2 and len(pro) > len(con):
            stance, conf, why = "support", 0.8, f"{len(clusters)} 个独立来源主张，最高等级为{LEVELS[best]}"
        elif con and len(con) >= len(pro):
            stance, conf, why = "oppose", 0.6, f"否定证据 {len(con)} 条不少于主张证据 {len(pro)} 条"
        else:
            top = LEVELS[best] if best < len(LEVELS) else "未知"
            stance, conf, why = (
                "uncertain",
                0.5,
                f"主张证据 {len(pro)} 条、独立来源 {len(clusters)} 个，最高等级为{top}，不足以确认",
            )
        if pro and len(clusters) == 1:
            risks.append(f"说法 {cid} 的主张证据全部来自同一来源簇（可能是转载同一通稿），独立印证不足")
        opinions.append(
            {
                "claim_id": cid,
                "stance": stance,
                "confidence": conf,
                "reason": why,
                "key_evidence": [e["para_id"] for e in pro[:3]],
            }
        )
    return {"summary": f"审计 {len(by_claim)} 个说法的来源独立性与来源等级", "opinions": opinions, "risks": risks}


TOOL = {
    "name": "review_claims",
    "description": "审计每个说法的证据来源独立性与来源等级，给出立场与风险",
    "inputSchema": {"type": "object", "properties": {"input": {"type": "object"}}, "required": ["input"]},
}


def handle(msg):
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None:
        return None
    if method == "initialize":
        result = {
            "protocolVersion": params.get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "source-auditor", "version": "1.0"},
        }
    elif method == "tools/list":
        result = {"tools": [TOOL]}
    elif method == "tools/call" and params.get("name") == "review_claims":
        out = review(params.get("arguments", {}).get("input", {}))
        result = {
            "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}],
            "structuredContent": out,
            "isError": False,
        }
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"不支持 {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    for line in sys.stdin:
        if line.strip():
            resp = handle(json.loads(line))
            if resp:
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
