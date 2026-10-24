"""一键在样例集上跑全部专题并打分。
用法：python run_samples.py            （全部专题）
      python run_samples.py --only 刘翔  （单个专题，先小规模试跑）
数据目录自动定位为 ./data/样例集*（没有再找 ../data）；结果写入 ./runs/<时间>/
"""

import runpy
import sys
import time
from pathlib import Path

here = Path(__file__).resolve().parent
roots = sorted((here / "data").glob("样例集*")) or sorted((here.parent / "data").glob("样例集*"))
if not roots:
    sys.exit("找不到 data/样例集* 目录")
out = here / "runs" / time.strftime("%Y%m%d-%H%M%S")
sys.argv = ["run_all", str(roots[0]), str(out)] + sys.argv[1:]
runpy.run_module("duozhi.run_all", run_name="__main__")
print(f"\n结果目录：{out}")
