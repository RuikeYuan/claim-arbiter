"""
自建练习专题：按配置文件里的链接下载公开报道，整理成与样例集同构的目录（raw_documents.json + conclusions.json）。
只供本地开发自测使用，不要上传或外传下载的原文。

用法：
  python tools/build_practice_topic.py <配置.json> <输出根目录>
  python tools/build_practice_topic.py tools/practice_topics/山西留神峪煤矿事故.json ../data/练习集-自建

下载失败的链接会列出来；可在浏览器里打开该页面，另存为 .html 放进 <输出根目录>/<专题>/manual_html/，
再运行一次本工具，会一并读入。

依赖：pip install trafilatura requests
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import requests
import trafilatura

UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
}

# 来源可信度（样例集 source_credibility 的取值习惯：0.5–0.95），按域名粗分
CRED = [
    (r"\.gov\.cn$", 0.95),
    (r"(news\.cn|xinhuanet\.com|cctv\.(cn|com)|people\.com\.cn)$", 0.9),
    (r"(chinadaily\.com\.cn|chinanews\.com\.cn|thepaper\.cn|stdaily\.com|yicai\.com|jiemian\.com)$", 0.8),
    (r"(caixin\.com|cnr\.cn|cls\.cn|bjd\.com\.cn|ctdsb\.net|huxiu\.com)$", 0.8),
    (r"(aljazeera\.com|washingtonexaminer\.com|timesofisrael\.com|jpost\.com|worldpoliticsreview\.com)$", 0.8),
    (r"(sina\.(cn|com\.cn)|qq\.com|ifeng\.com|163\.com|jstv\.com|yzwb\.net)$", 0.7),
    (r"(sohu\.com|eastmoney\.com|china\.com|ithome\.com|eet-china\.com|voc\.com\.cn|stnn\.cc)$", 0.7),
    (r"(cna\.com\.tw|udn\.com|gulfnews\.com|newarab\.com|wionews\.com|yahoo\.com|aol\.com|ms\.now)$", 0.7),
    (r"(lavocedinewyork\.com|novaramedia\.com|mediaite\.com|iranintl\.com|wikipedia\.org)$", 0.6),
    (r"(rfa\.org|renminbao\.com|chinadigitaltimes\.net|hk01\.com)$", 0.55),
    (r"(epochtimes\.com|ntdtv\.com|secretchina\.com|szhgh\.com|newstarget\.com|militaryspend\.org)$", 0.45),
    (r"(smzdm\.com|autohome\.com\.cn|zhihu\.com|weibo\.com)$", 0.45),
]


def credibility(url: str) -> float:
    host = urlparse(url).netloc.lower()
    for pat, c in CRED:
        if re.search(pat, host):
            return c
    return 0.75


def to_doc(doc_id: str, html: str, url: str) -> dict | None:
    text = trafilatura.extract(html, include_comments=False, include_tables=False, favor_precision=True)
    if not text or len(text) < 80:
        return None
    meta = trafilatura.extract_metadata(html)
    title = (meta.title if meta and meta.title else "").strip()
    date = (meta.date if meta and meta.date else "") or ""
    paras, pos = [], 0
    for line in text.split("\n"):
        start = text.find(line, pos)
        end = start + len(line)
        pos = end
        if line.strip():
            paras.append({"para_id": f"{doc_id}#p{len(paras) + 1}", "char_start": start, "char_end": end})
    return {
        "doc_id": doc_id,
        "title": title,
        "publish_time": date,
        "content": text,
        "paragraphs": paras,
        "source_credibility": str(credibility(url)),
        "content_url": url,
    }


def main(spec_path: str, out_root: str):
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    out = Path(out_root) / spec["topic"]
    out.mkdir(parents=True, exist_ok=True)
    docs, failed = [], []
    for url in spec["urls"]:
        doc_id = f"doc_{len(docs) + 1:03d}"
        try:
            r = requests.get(url, headers=UA, timeout=20)
            r.encoding = r.apparent_encoding or r.encoding
            d = to_doc(doc_id, r.text, url) if r.ok else None
        except Exception as e:  # noqa: BLE001
            d = None
            print(f"  ✗ {url}  {e.__class__.__name__}")
        if d:
            docs.append(d)
            print(f"  ✓ {doc_id} {d['title'][:40]}  {len(d['paragraphs'])} 段")
        else:
            failed.append(url)
        time.sleep(0.5)
    manual = out / "manual_html"
    if manual.exists():
        for f in sorted(manual.glob("*.htm*")):
            d = to_doc(f"doc_{len(docs) + 1:03d}", f.read_text(encoding="utf-8", errors="ignore"), f"file://{f.name}")
            if d:
                docs.append(d)
                print(f"  ✓ {d['doc_id']}（手动保存）{d['title'][:40]}")
    (out / "raw_documents.json").write_text(json.dumps(docs, ensure_ascii=False, indent=1), encoding="utf-8")
    concl = [
        {
            "question_id": q["question_id"],
            "question": q["question"],
            "conclusion_id": f"CL{i + 1}",
            "conclusion": q.get("conclusion", ""),
            "supporting_facts": [],
            "conflicting_facts": [],
        }
        for i, q in enumerate(spec["questions"])
    ]
    (out / "conclusions.json").write_text(json.dumps(concl, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "README.txt").write_text(spec.get("note", "") + "\n", encoding="utf-8")
    print(f"\n{spec['topic']}：成功 {len(docs)} 篇，失败 {len(failed)} 篇 → {out}")
    if failed:
        (out / "failed_urls.txt").write_text("\n".join(failed), encoding="utf-8")
        print(f"失败的链接已写入 {out / 'failed_urls.txt'}，可用浏览器另存为 html 放进 manual_html/ 后重跑。")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
