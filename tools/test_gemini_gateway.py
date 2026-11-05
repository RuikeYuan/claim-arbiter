"""连通性测试：秦的 Gemini 局域网网关（不经过任何代理）。"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request

BASE = "http://192.168.196.100:8099"
KEY = "cpf-gemini-lan-key"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def health() -> bool:
    t0 = time.time()
    try:
        with OPENER.open(BASE + "/health", timeout=8) as r:
            print(f"health    HTTP {r.status}  {time.time()-t0:.2f}s  {r.read()[:120].decode('utf-8', 'ignore')}")
            return True
    except Exception as e:  # noqa: BLE001
        print(f"health    FAIL {type(e).__name__}: {e}")
        return False


def chat(model: str = "gemini-3.5-flash") -> bool:
    body = json.dumps(
        {"model": model, "messages": [{"role": "user", "content": "请只回复四个字：测试成功"}], "temperature": 0}
    ).encode()
    req = urllib.request.Request(
        BASE + "/v1/chat/completions",
        data=body,
        headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json"},
    )
    t0 = time.time()
    try:
        with OPENER.open(req, timeout=180) as r:
            d = json.loads(r.read())
        msg = (d.get("choices") or [{}])[0].get("message", {}).get("content")
        print(f"chat      HTTP {r.status}  {time.time()-t0:.1f}s  model={d.get('model')}  回复={msg!r}")
        print(f"usage     {d.get('usage')}")
        return True
    except urllib.error.HTTPError as e:
        print(f"chat      HTTP {e.code}  {e.read()[:300].decode('utf-8', 'ignore')}")
    except Exception as e:  # noqa: BLE001
        print(f"chat      FAIL {type(e).__name__}: {e}")
    return False


if __name__ == "__main__":
    model = sys.argv[1] if len(sys.argv) > 1 else "gemini-3.5-flash"
    ok = health() and chat(model)
    raise SystemExit(0 if ok else 1)
