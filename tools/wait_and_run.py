"""等 Gemini 网关就绪后，按顺序一个一个跑专题（每个跑完即停，便于逐个检查）。

用法：
    python tools/wait_and_run.py --topic 神木            # 等到网关就绪后跑这一个
    python tools/wait_and_run.py --topic 神木 --wait-min 20
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "http://192.168.196.100:8099"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def healthy(timeout: float = 5.0) -> bool:
    try:
        with OPENER.open(BASE + "/health", timeout=timeout) as r:
            return r.status == 200 and b'"ok"' in r.read()
    except Exception:  # noqa: BLE001
        return False


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--topic", required=True)
    ap.add_argument("--data", default="data/练习集-自建")
    ap.add_argument("--out", default="runs/practice-gemini")
    ap.add_argument("--wait-min", type=int, default=20)
    args = ap.parse_args()

    if not healthy():
        print(f"网关 {BASE} 当前不可达，最多等 {args.wait_min} 分钟…", flush=True)
        deadline = time.time() + args.wait_min * 60
        while time.time() < deadline:
            time.sleep(30)
            if healthy():
                print("网关已就绪，开始跑", flush=True)
                break
        else:
            print("等待超时，网关仍不可达；未执行任何运行", flush=True)
            raise SystemExit(2)

    cmd = [
        sys.executable,
        "-m",
        "duozhi.run_all",
        args.data,
        args.out,
        "--only",
        args.topic,
    ]
    print("执行：", " ".join(cmd), flush=True)
    raise SystemExit(subprocess.call(cmd, cwd=ROOT))


if __name__ == "__main__":
    main()
