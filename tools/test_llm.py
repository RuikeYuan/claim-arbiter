"""连通性自测：用当前 .env.local 的配置发一个最小请求，打印结果。

用法：
    python tools/test_llm.py                 # 读 .env.local
    python tools/test_llm.py --model gemini-2.5-flash
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_env() -> dict:
    cfg = {}
    env_file = ROOT / ".env.local"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip()
    for k, v in os.environ.items():
        if k.startswith("DUOZHI_"):
            cfg[k] = v
    return cfg


def main() -> None:
    cfg = load_env()
    base = cfg.get("DUOZHI_LLM_BASE_URL", "")
    key = cfg.get("DUOZHI_LLM_API_KEY", "")
    model = cfg.get("DUOZHI_LLM_MODEL", "")
    for i, a in enumerate(__import__("sys").argv[1:]):
        if a == "--model":
            model = __import__("sys").argv[i + 2]

    if not base or not key:
        print("缺少 DUOZHI_LLM_BASE_URL / DUOZHI_LLM_API_KEY，先填 .env.local")
        raise SystemExit(2)

    print(f"端点  {base}")
    print(f"模型  {model}")
    print(f"Key   {key[:8]}…（{len(key)} 字符）")

    body = json.dumps({"model": model, "messages": [{"role": "user", "content": "只回复两个字：连通"}], "max_tokens": 16}).encode()
    req = urllib.request.Request(
        base.rstrip("/") + "/chat/completions",
        data=body,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.loads(r.read())
        dt = time.time() - t0
        msg = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
        print(f"\n✓ 连通  {r.status}  {dt:.1f}s  返回模型 {data.get('model')}")
        print(f"  回复：{msg!r}")
    except urllib.error.HTTPError as e:
        print(f"\n✗ HTTP {e.code}")
        print("  " + e.read()[:400].decode("utf-8", "ignore"))
        raise SystemExit(1)
    except Exception as e:  # noqa: BLE001
        print(f"\n✗ 连接失败：{type(e).__name__}: {e}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
