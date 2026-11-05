"""
可视化面板：把一次运行的输出生成一个可离线打开的单文件 HTML。
  - 推理图：结论 → 口径组中间结论 → 说法（采信/排除/并列，标注冲突点与消解类型）→ 证据
  - 结论 → 证据 → 原文下钻（原文段落高亮）
  - 推理轨迹：辩护人、核查员、仲裁者、证据挑选员、审校员的完整发言
  - 冲突消解记录、因果关系
  - 人工干预：调整证据归属（支撑/冲突/剔除）、修改来源等级与陈述完整度、改判说法裁决、修改结论（自动数字回查）、驳回审校风险，
    置信度按与系统相同的公式即时重算，可导出修改后的 JSON

用法：python -m duozhi.viz <样例集或测试集根目录> <运行输出根目录> [输出html路径]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from duozhi import audit
from duozhi.corpus import TopicCorpus
from duozhi.deterministic import (
    HIGH_MIN_INDEP,
    HIGH_THRESHOLD,
    LEVEL_WEIGHT,
    OPP_LAMBDA,
    R_FLOOR_V2,
    RISK_FACTOR,
    STRENGTH_WEIGHT,
    UNRESOLVED_FACTOR,
    W,
    conf_v2_enabled,
)

TEMPLATE = Path(__file__).parent / "web" / "panel_template.html"


def _load(p: Path, default):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def topic_data(topic_dir: Path, out_dir: Path) -> dict:
    corpus = TopicCorpus.load(topic_dir)
    trace = _load(out_dir / "trace.json", {})
    cands = _load(out_dir / "evidence_candidates.json", [])
    concl = _load(out_dir / "conclusions.json", [])
    confs = {c["question_id"]: c for c in _load(out_dir / "confidence.json", [])}
    res = _load(out_dir / "resolution.json", [])
    causal = _load(out_dir / "causal.json", [])
    parsed = {q["question_id"]: q for q in trace.get("parse", [])}
    fid2pid = {c["fact_id"]: c["para_id"] for c in cands}
    used_docs = set()
    questions = []
    for q in concl:
        qid = q["question_id"]
        d = trace.get("deliberation", {}).get(qid, {})
        arb = d.get("arbiter", {})
        qc = [c for c in cands if c.get("question_id") == qid]
        used_docs |= {c["doc_id"] for c in qc}
        questions.append(
            {
                "qid": qid,
                "question": q["question"],
                "conclusion": q["conclusion"],
                "claims": parsed.get(qid, {}).get("claims", []),
                "conf": confs.get(qid, {}).get("conclusion_confidence", {}),
                "support": [
                    fid2pid.get(f["fact_id"]) for f in q.get("supporting_facts", []) if fid2pid.get(f["fact_id"])
                ],
                "conflict": [
                    {"para_id": fid2pid.get(f["fact_id"]), "resolution_type": f.get("resolution_type", "Other")}
                    for f in q.get("conflicting_facts", [])
                    if fid2pid.get(f["fact_id"])
                ],
                "decisions": arb.get("decisions", []),
                "advocates": d.get("advocates", []),
                "checker": d.get("checker", {}),
                "external": d.get("external", []),
                "review": arb.get("review", {}),
                "calibration": arb.get("calibration"),
                "selector": arb.get("selector_items", []),
                "number_check": arb.get("number_check"),
                "votes": arb.get("votes"),
                "resolution": [r for r in res if r.get("question_id") == qid],
                "causal": [c for c in causal if c.get("question_id") == qid],
                "cands": [
                    {
                        k: c.get(k)
                        for k in (
                            "fact_id",
                            "para_id",
                            "doc_id",
                            "fact_des",
                            "quote",
                            "source_level",
                            "source_credibility",
                            "strength",
                            "cluster",
                            "links",
                            "publish_time",
                            "argument",
                            "entities",
                        )
                    }
                    for c in qc
                ],
            }
        )
    docs = {}
    for did in used_docs:
        dd = corpus.docs.get(did, {})
        docs[did] = {
            "title": dd.get("title", ""),
            "publish_time": dd.get("publish_time", ""),
            "url": dd.get("content_url", ""),
            "cred": dd.get("source_credibility"),
            "content": dd.get("content", ""),
        }
    paras = {}
    for p in corpus.paragraphs:
        if p.doc_id in used_docs:
            paras.setdefault(p.doc_id, []).append([p.para_id, p.char_start, p.char_end])
    for did in docs:
        docs[did]["paras"] = paras.get(did, [])
    ok, problems, summary = audit.verify(out_dir)
    return {
        "name": topic_dir.name,
        "questions": questions,
        "docs": docs,
        "usage": trace.get("llm_usage", {}),
        "audit": {"ok": ok, "problems": problems, **summary} if summary else None,
    }


def render(topics: list, run_name: str, dest: Path) -> Path:
    """把若干专题的面板数据写成单文件 HTML"""
    data = {
        "topics": topics,
        "run": run_name,
        "params": {
            "LEVEL_WEIGHT": LEVEL_WEIGHT,
            "STRENGTH_WEIGHT": STRENGTH_WEIGHT,
            "RISK_FACTOR": RISK_FACTOR,
            "UNRESOLVED_FACTOR": UNRESOLVED_FACTOR,
            "HIGH_MIN_INDEP": HIGH_MIN_INDEP,
            "HIGH_THRESHOLD": HIGH_THRESHOLD,
            "W": W,
            # 置信度 v2（DUOZHI_CONF_V2=1）：面板按 v2 公式复算；系统输出带 formula_version=v2 的题也自动按 v2 复算。
            # v2 所需的挑选员 label/directness（selector）、问题原文、候选证据原文与关联说法已在每题数据里
            "CONF_V2": conf_v2_enabled(),
            "OPP_LAMBDA": OPP_LAMBDA,
            "R_FLOOR_V2": R_FLOOR_V2,
        },
    }
    html = TEMPLATE.read_text(encoding="utf-8").replace(
        "/*__DATA__*/null", json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    )
    dest.write_text(html, encoding="utf-8")
    return dest


def build(root: str, out: str, html_path: str | None = None) -> Path:
    topics = []
    for td in sorted(Path(root).iterdir()):
        od = Path(out) / td.name
        if (od / "conclusions.json").exists() and (td / "raw_documents.json").exists():
            topics.append(topic_data(td, od))
    return render(topics, Path(out).name, Path(html_path) if html_path else Path(out) / "panel.html")


if __name__ == "__main__":
    p = build(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
    print(f"已生成：{p}")
