"""
研判过程防篡改日志：哈希链（可选 HMAC 签名）

每个专题运行时把每一步写成一条记录：运行开始（输入文件摘要、问题）、各阶段、每次智能体调用
（角色、任务、模型、输入摘要、输出摘要）、第三方智能体意见，最后一条 seal 记录全部输出文件的摘要。
每条记录的 hash = SHA-256(规范化 JSON(记录去掉 hash 字段))，记录中带上一条的 hash（prev_hash），
任何一条被改、删、插、换序，或任何输出文件在运行后被改，校验都会指出位置。
设置环境变量 DUOZHI_AUDIT_KEY 时改用 HMAC-SHA256（签名），没有密钥的人无法伪造整条链。

用法：python -m duozhi.audit <专题输出目录>...      # 校验，返回码 0 = 全部通过
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

AUDIT_FILE = "audit.jsonl"
GENESIS = "0" * 64


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sha256(data: bytes | str) -> str:
    return hashlib.sha256(data.encode("utf-8") if isinstance(data, str) else data).hexdigest()


def _digest(rec: Dict, key: Optional[str]) -> str:
    body = canonical({k: v for k, v in rec.items() if k != "hash"})
    if key:
        return hmac.new(key.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hashlib.sha256(body).hexdigest()


class AuditLog:
    """线程安全的追加式哈希链；智能体并发调用时按完成顺序入链"""

    def __init__(self, key: Optional[str] = None):
        self.key = key if key is not None else os.getenv("DUOZHI_AUDIT_KEY") or None
        self.records: List[Dict] = []
        self._lock = threading.Lock()

    def append(self, kind: str, **fields) -> Dict:
        with self._lock:
            rec = {
                "seq": len(self.records),
                "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "kind": kind,
                **fields,
                "algo": "hmac-sha256" if self.key else "sha256",
                "prev_hash": self.records[-1]["hash"] if self.records else GENESIS,
            }
            rec["hash"] = _digest(rec, self.key)
            self.records.append(rec)
            return rec

    def llm_call(self, role: str, task: str, model: str, system: str, user: str, output: Any) -> None:
        self.append(
            "agent_call",
            role=role,
            task=task,
            model=model,
            input_sha256=sha256(f"{system}\n{user}"),
            output_sha256=sha256(canonical(output)),
        )

    def seal(self, out_dir: Path, names: List[str]) -> str:
        """对输出文件取摘要并写出 audit.jsonl，返回链头 hash"""
        files = {n: sha256((out_dir / n).read_bytes()) for n in names if (out_dir / n).exists()}
        head = self.append("seal", files=files)["hash"]
        with open(out_dir / AUDIT_FILE, "w", encoding="utf-8") as f:
            for r in self.records:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        return head


class AuditedLLM:
    """包一层模型客户端：每次 json() 调用（含缓存命中）都记入哈希链，其余属性原样转发"""

    def __init__(self, inner, log: AuditLog, role: str):
        self._inner, self._log, self._role = inner, log, role

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def json(self, task, system, user, **kw):
        out = self._inner.json(task, system, user, **kw)
        self._log.llm_call(self._role, task, getattr(self._inner, "model", "fake"), system, user, out)
        return out


def verify(out_dir: Path, key: Optional[str] = None) -> Tuple[bool, List[str], Dict]:
    """校验一个专题输出目录；返回 (是否通过, 问题列表, 摘要)"""
    key = key if key is not None else os.getenv("DUOZHI_AUDIT_KEY") or None
    p = Path(out_dir) / AUDIT_FILE
    if not p.exists():
        return False, [f"缺少 {AUDIT_FILE}"], {}
    problems: List[str] = []
    try:
        recs = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    except json.JSONDecodeError as e:
        return False, [f"{AUDIT_FILE} 不是合法 JSONL：{e}"], {}
    prev = GENESIS
    unsigned = False
    for i, r in enumerate(recs):
        if r.get("seq") != i:
            problems.append(f"第 {i} 条序号为 {r.get('seq')}（记录被删除、插入或调换）")
        if r.get("prev_hash") != prev:
            problems.append(f"第 {i} 条 prev_hash 与上一条不符（链在此断开）")
        if r.get("algo") == "hmac-sha256" and not key:
            unsigned = True
        elif r.get("hash") != _digest(r, key if r.get("algo") == "hmac-sha256" else None):
            problems.append(f"第 {i} 条（{r.get('kind')} {r.get('task', '')}）内容被修改，hash 不符")
        prev = r.get("hash")
    seal = recs[-1] if recs and recs[-1].get("kind") == "seal" else None
    if not seal:
        problems.append("最后一条不是 seal 记录（日志被截断或运行未完成）")
    else:
        for name, h in seal.get("files", {}).items():
            fp = Path(out_dir) / name
            if not fp.exists():
                problems.append(f"{name} 已被删除")
            else:
                raw = fp.read_bytes()
                # 兼容 Windows 跨平台换行符（Git 自动将 LF 检出为 CRLF）
                if sha256(raw) != h and sha256(raw.replace(b"\r\n", b"\n")) != h:
                    problems.append(f"{name} 在运行结束后被修改")
    if unsigned:
        problems.append("日志使用 HMAC 签名，未提供 DUOZHI_AUDIT_KEY，只校验了链接关系，未校验签名")
    summary = {
        "records": len(recs),
        "agent_calls": sum(r.get("kind") == "agent_call" for r in recs),
        "head": prev,
        "algo": recs[0].get("algo") if recs else "",
    }
    ok = not [x for x in problems if not x.startswith("日志使用 HMAC")]
    return ok, problems, summary


def main(argv: List[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    if not argv:
        print(__doc__)
        return 2
    bad = 0
    for d in argv:
        ok, problems, s = verify(Path(d))
        print(f"{'✓' if ok else '✗'} {d}：{s.get('records', 0)} 条记录，链头 {s.get('head', '')[:16]}")
        for x in problems:
            print(f"    {x}")
        bad += not ok
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
