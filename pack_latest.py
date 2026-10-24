"""交卷打包：自检最近一次运行结果并生成提交压缩包。
用法：python pack_latest.py                 （数据目录默认 ../data/ 下最新的“测试集*”，没有则用“样例集*”）
      python pack_latest.py <数据目录>       （指定测试集目录）
"""

import sys
from pathlib import Path

from duozhi.package import main

here = Path(__file__).resolve().parent
if len(sys.argv) > 1:
    root = Path(sys.argv[1])
else:
    roots = [here / "data", here.parent / "data"]
    cands = [p for r in roots for p in sorted(r.glob("测试集*"))] or [
        p for r in roots for p in sorted(r.glob("样例集*"))
    ]
    if not cands:
        sys.exit("找不到 ../data/测试集* 或 样例集* 目录，请在命令后写上数据目录")
    root = cands[-1]
runs = sorted(p for p in (here / "runs").glob("*") if p.is_dir())
if not runs:
    sys.exit("runs 目录下没有运行结果，请先运行 run.bat")
print(f"数据目录：{root}\n运行结果：{runs[-1]}\n")
sys.exit(main(str(root), str(runs[-1])))
