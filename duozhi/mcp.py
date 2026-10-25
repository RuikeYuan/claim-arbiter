"""
最小 MCP（Model Context Protocol）实现：stdio 传输，JSON-RPC 2.0，每行一条消息。

只用标准库，不依赖 mcp SDK；与官方 SDK 及 Claude Desktop、Cursor 等客户端互通。
  serve(name, tools)                 作为 MCP 服务器运行（本系统对外提供研判能力）
  StdioClient(command).call(...)     作为 MCP 客户端调用第三方智能体
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from typing import Any, Callable, Dict, List

PROTOCOL_VERSION = "2025-06-18"


class Tool:
    def __init__(self, name: str, description: str, schema: Dict, fn: Callable[..., Any]):
        self.name, self.description, self.schema, self.fn = name, description, schema, fn

    def spec(self) -> Dict:
        return {"name": self.name, "description": self.description, "inputSchema": self.schema}


def _text_result(value: Any, is_error: bool = False) -> Dict:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=1)
    out = {"content": [{"type": "text", "text": text}], "isError": is_error}
    if isinstance(value, dict) and not is_error:
        out["structuredContent"] = value
    return out


def handle(msg: Dict, name: str, version: str, tools: Dict[str, Tool]) -> Dict | None:
    """处理一条 JSON-RPC 消息；通知（无 id）返回 None"""
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None:
        return None
    if method == "initialize":
        result = {
            "protocolVersion": params.get("protocolVersion") or PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": name, "version": version},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [t.spec() for t in tools.values()]}
    elif method == "tools/call":
        t = tools.get(params.get("name"))
        if not t:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"未知工具 {params.get('name')}"}}
        try:
            result = _text_result(t.fn(**(params.get("arguments") or {})))
        except Exception as e:  # noqa: BLE001  工具出错按 MCP 约定放在结果里，而不是协议错误
            result = _text_result(f"{e.__class__.__name__}: {e}", is_error=True)
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"不支持的方法 {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def serve(name: str, tools: List[Tool], version: str = "1.0") -> None:
    """从 stdin 读请求、向 stdout 写响应；日志必须写 stderr，不能污染 stdout"""
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    out, sys.stdout = sys.stdout, sys.stderr  # 工具里任何 print 都转到 stderr，不会混进协议消息
    by_name = {t.name: t for t in tools}
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "JSON 解析失败"}}
        else:
            resp = handle(msg, name, version, by_name)
        if resp is not None:
            out.write(json.dumps(resp, ensure_ascii=False) + "\n")
            out.flush()


class StdioClient:
    """启动一个 MCP 服务器子进程并与之对话；用作上下文管理器，退出时关闭子进程"""

    def __init__(self, command: List[str], timeout: float = 300, env: Dict[str, str] | None = None, cwd=None):
        self.command, self.timeout, self.env, self.cwd = command, timeout, env, cwd
        self._id = 0

    def __enter__(self):
        self.proc = subprocess.Popen(
            self.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
            env=self.env,
            cwd=self.cwd,
        )
        try:
            info = self.request(
                "initialize",
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "claim-arbiter", "version": "1.0"},
                },
            )
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except BaseException:
            self.__exit__()
            raise
        self.server_info = info.get("serverInfo", {})
        return self

    def __exit__(self, *exc):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            self.proc.kill()
        self.proc.stdout.close()

    def _send(self, msg: Dict) -> None:
        self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def request(self, method: str, params: Dict | None = None) -> Dict:
        self._id += 1
        mid = self._id
        self._send({"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}})
        box: Dict[str, Any] = {}

        def read():
            for line in self.proc.stdout:
                if not line.strip():
                    continue
                msg = json.loads(line)
                if msg.get("id") == mid:  # 跳过服务器发来的通知
                    box["msg"] = msg
                    return

        t = threading.Thread(target=read, daemon=True)
        t.start()
        t.join(self.timeout)
        if "msg" not in box:
            exited = not t.is_alive()  # 读线程已结束说明 stdout 已关闭，即子进程提前退出
            self.proc.kill()
            if exited:
                raise ConnectionError(f"MCP 服务器 {self.command[0]} 未响应 {method} 就已退出")
            raise TimeoutError(f"MCP 服务器 {self.command[0]} 在 {self.timeout}s 内未响应 {method}")
        if "error" in box["msg"]:
            raise RuntimeError(f"MCP 错误：{box['msg']['error'].get('message')}")
        return box["msg"]["result"]

    def list_tools(self) -> List[Dict]:
        return self.request("tools/list")["tools"]

    def call(self, tool: str, arguments: Dict) -> Any:
        """调用工具；优先取 structuredContent，否则把文本内容按 JSON 解析（解析不了就返回原文）"""
        r = self.request("tools/call", {"name": tool, "arguments": arguments})
        text = "\n".join(c.get("text", "") for c in r.get("content", []) if c.get("type") == "text")
        if r.get("isError"):
            raise RuntimeError(f"工具 {tool} 返回错误：{text[:300]}")
        if isinstance(r.get("structuredContent"), dict):
            return r["structuredContent"]
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
