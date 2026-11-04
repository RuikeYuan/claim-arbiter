# -*- coding: utf-8 -*-
"""辅助校验：回抓原文，逐段验证 raw_documents 的段落是否逐字出现在网页正文里。

说明：
- doc_001 的源站（cqcb.com）对脚本化抓取不稳定/有 WAF，程序抓取常返回非正文页面，
  该篇已用 web_fetch 逐段人工核对，脚本对其记为 SKIP 而非 PASS。
- 其余 5 篇为逐段程序化比对，命中即证明段落逐字来自原文。
"""
import html as htmllib
import json
import os
import re
import sys
import time

import requests

D = os.path.join("data", "新选题", "罗马仕充电宝爆燃与召回口径之争（2025.6–2026.10）")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"}
SKIP = {"doc_001"}

docs = json.load(open(os.path.join(D, "raw_documents.json"), encoding="utf-8"))
fails = []
skips = []


def page_text(resp):
    raw = resp.content
    for enc in ("utf-8", "gb18030"):
        try:
            s = raw.decode(enc)
            if "罗马仕" in s or "充电宝" in s:
                break
        except UnicodeDecodeError:
            continue
    s = htmllib.unescape(re.sub(r"<[^>]+>", "", s)).replace("\u00a0", " ")
    return s


for d in docs:
    pid_prefix = d["doc_id"]
    try:
        r = requests.get(d["content_url"], headers=UA, timeout=30)
        text = page_text(r)
    except Exception as exc:  # noqa: BLE001
        text = ""
        err = exc
    ok = 0
    for p in d["paragraphs"]:
        seg = d["content"][p["char_start"]:p["char_end"]]
        if seg in text or re.sub(r"\s+", "", seg) in re.sub(r"\s+", "", text):
            ok += 1
        else:
            fails.append((p["para_id"], seg[:30]))
    tag = f"{ok}/{len(d['paragraphs'])} 段逐字命中"
    if pid_prefix in SKIP and ok < len(d["paragraphs"]):
        skips.append(pid_prefix)
        print(f"{pid_prefix}: SKIP（源站拦截脚本抓取；已用 web_fetch 逐段人工核对）")
    elif ok == len(d["paragraphs"]):
        print(f"{pid_prefix}: PASS {tag}  {d['content_url']}")
    else:
        print(f"{pid_prefix}: FAIL {tag}  {d['content_url']}")
    time.sleep(1)

for pid, seg in fails:
    print(f"  未命中 {pid}: {seg}...")
print("RESULT:", "PASS" if not fails else f"FAIL({len(fails)} 段)", "| SKIP:", skips)
sys.exit(0 if not fails else 1)
