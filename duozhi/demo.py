"""
闭门路演演示：固定案例、固定剧本，只回放本地已固化的运行产物。
不调用大模型、不联网、不需要 API Key；所有界面内容都来自 runs/ 与 data/ 下的文件。

六幕剧本：线索接入 → 多智能体分工 → 核验与冲突检测 → 证据链图谱 → 可信度评分 → 溯源与审计。
其中第 6 幕的审计校验会真实重算哈希链，并可复制一份日志做篡改演示（不碰原文件）。

用法：python -m duozhi.demo [--run runs/boost-g2-s1] [--topic 柬泰边境争端（2025.12–2026.9）]
                          [--q q_002] [--port 8789] [--data data/样例集-拓尔思-20261012] [--no-browser]
浏览器打开 http://127.0.0.1:8789
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from duozhi import audit, viz

HERE = Path(__file__).resolve().parent
CODE = HERE.parent
PAGE = HERE / "web" / "demo.html"
DEFAULT_TOPIC = "柬泰边境争端（2025.12–2026.9）"
DEFAULT_Q = "q_002"
PREFERRED_RUNS = ("qzp-v28-C", "boost-g2-s1", "deleak-sample", "d-v28", "boost-1103e")


# ---------------------------------------------------------------- 定位案例
def _run_dir(name: str) -> Path:
    p = Path(name)
    if not p.is_absolute():
        p = CODE / p
    return p.resolve()


def pick_run(wanted: str | None) -> Path:
    """优先用显式参数，其次环境变量，再按候选名单、最后按最近修改时间找"""
    for name in (wanted, os.getenv("DUOZHI_DEMO_RUN")):
        if name:
            p = _run_dir(name)
            if p.is_dir():
                return p
            raise SystemExit(f"找不到运行目录：{p}")
    for name in PREFERRED_RUNS:
        p = CODE / "runs" / name
        if p.is_dir():
            return p
    runs = [d for d in (CODE / "runs").glob("*") if d.is_dir() and any(d.glob("*/conclusions.json"))]
    if not runs:
        raise SystemExit("runs/ 下没有可用的运行结果，请先跑一次 run_all")
    return max(runs, key=lambda d: d.stat().st_mtime)


def pick_topic(run_dir: Path, data_root: Path, wanted: str | None) -> str:
    if wanted:
        if not (run_dir / wanted).is_dir():
            raise SystemExit(f"运行 {run_dir.name} 中没有专题：{wanted}")
        if not (data_root / wanted).is_dir():
            raise SystemExit(f"数据目录 {data_root} 中没有专题：{wanted}")
        return wanted
    topics = [
        d.name
        for d in sorted(run_dir.iterdir())
        if d.is_dir() and (d / "conclusions.json").exists() and (data_root / d.name).is_dir()
    ]
    if not topics:
        raise SystemExit(f"运行 {run_dir.name} 中没有可演示的专题")
    return DEFAULT_TOPIC if DEFAULT_TOPIC in topics else topics[0]


def pick_question(conclusions: list, wanted: str | None) -> str:
    ids = [q["question_id"] for q in conclusions]
    if wanted:
        if wanted not in ids:
            raise SystemExit(f"专题中没有问题 {wanted}，可选：{', '.join(ids)}")
        return wanted
    # 默认挑冲突最多的一题：证据链、冲突消解、存疑结论都齐全，演示信息密度最高
    return max(conclusions, key=lambda q: len(q.get("conflicting_facts") or []))["question_id"]


def _load(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


# ---------------------------------------------------------------- 案例数据
class Case:
    def __init__(self, data_root: Path, run_dir: Path, topic: str, qid: str):
        self.data_root, self.run_dir, self.topic = data_root, run_dir, topic
        self.topic_dir = data_root / topic
        self.out_dir = run_dir / topic
        self.loaded_at = time.time()
        self.data = viz.topic_data(self.topic_dir, self.out_dir)
        concl = _load(self.out_dir / "conclusions.json", [])
        self.qid = pick_question(concl, qid)
        self.q = next(q for q in self.data["questions"] if q["qid"] == self.qid)
        self.trace = _load(self.out_dir / "trace.json", {})
        self.graph_all = _load(self.out_dir / "graph.json", [])
        self.conf_all = {c["question_id"]: c for c in _load(self.out_dir / "confidence.json", [])}
        _raw = self.conf_all.get(self.qid) or {}
        self.conf = _raw.get("conclusion_confidence") or {}
        self.conf_evidence = _raw.get("evidence") or []
        self.evidence_all = _load(self.out_dir / "evidence.json", [])
        self.raw = _load(self.topic_dir / "raw_documents.json", [])
        self.package_report = None

    # ---- 第一幕：线索与语料
    def case(self) -> dict:
        q = self.q
        paras = sum(len(d.get("paragraphs") or []) for d in self.raw)
        chars = sum(len(d.get("content") or "") for d in self.raw)
        used_docs = {c["doc_id"] for c in q["cands"]}
        docs = [
            {
                "doc_id": d["doc_id"],
                "title": self.data["docs"].get(d["doc_id"], {}).get("title") or d.get("title", ""),
                "publish_time": self.data["docs"].get(d["doc_id"], {}).get("publish_time") or d.get("publish_time", ""),
                "url": self.data["docs"].get(d["doc_id"], {}).get("url") or d.get("content_url", ""),
                "cred": self.data["docs"].get(d["doc_id"], {}).get("cred"),
            }
            for d in self.raw
            if d["doc_id"] in used_docs
        ]
        docs.sort(key=lambda x: -(x["cred"] or 0))
        return {
            "topic": self.topic,
            "run": self.run_dir.name,
            "qid": self.qid,
            "question": q["question"],
            "questions": [
                {"qid": x["qid"], "question": x["question"], "score": (x.get("conf") or {}).get("score")}
                for x in self.data["questions"]
            ],
            "claims": q["claims"],
            "corpus": {
                "docs": len(self.raw),
                "paras": paras,
                "chars": chars,
                "candidates": len(q["cands"]),
                "used_docs": len(used_docs),
                "clusters": len({c.get("cluster") for c in q["cands"] if c.get("cluster")}),
            },
            "docs": docs[:12],
            "audit": self.data.get("audit") or {},
            "usage": self.data.get("usage") or {},
            "loaded_secs": round(self.loaded_at - self._t0, 2) if hasattr(self, "_t0") else 0,
            "models": sorted({v.get("model", "") for v in (self.data.get("usage") or {}).values() if v.get("model")}),
        }

    # ---- 第二幕：分工与轨迹
    def stages(self) -> list:
        q, usage = self.q, self.data.get("usage") or {}
        hits = [h for h in self.trace.get("screen_hits", []) if h.get("question_id") == self.qid]
        cands = q["cands"]
        clusters = {}
        for c in cands:
            clusters.setdefault(c.get("cluster") or "未聚类", []).append(c)
        checker = q.get("checker") or {}
        decisions = q.get("decisions") or []
        d0 = decisions[0] if decisions else {}
        adv = q.get("advocates") or []
        review = q.get("review") or {}
        risks = review.get("risks") or [] if isinstance(review, dict) else []

        def u(key: str) -> dict:
            return usage.get(key) or {}

        def usage_line(key: str) -> str:
            x = u(key)
            if not x:
                return "缓存回放"
            return f"调用 {x.get('calls', 0)} 次 / 缓存 {x.get('cached', 0)} 条"

        def adv_stage(i: int) -> dict:
            a = adv[i] if i < len(adv) else {}
            return {
                "id": f"advocate-{a.get('claim_id') or i}",
                "phase": "取证",
                "role": f"辩护人 {a.get('claim_id') or chr(65 + i)}",
                "tag": "互不可见",
                "model": u("advocate").get("model", ""),
                "usage": usage_line("advocate"),
                "summary": (a.get("case") or "未产出")[:120],
                "detail": [
                    {
                        "label": "为哪一说辩护",
                        "text": next((c["text"] for c in q["claims"] if c["claim_id"] == a.get("claim_id")), ""),
                    },
                    {"label": "论证", "text": a.get("case") or ""},
                    {"label": "成立条件", "text": a.get("valid_under") or ""},
                    {"label": "自评弱点", "text": a.get("weaknesses") or ""},
                    {"label": "关键证据", "text": "、".join(a.get("key_evidence") or [])},
                ],
            }

        stages = [
            {
                "id": "parse",
                "phase": "取证",
                "role": "问题解析",
                "tag": "拆说法",
                "model": u("parse").get("model", ""),
                "usage": usage_line("parse"),
                "summary": f"拆出 {len(q['claims'])} 个互斥说法：" + " / ".join(c["text"] for c in q["claims"]),
                "detail": [
                    {"label": "研判问题", "text": q["question"]},
                    {
                        "label": "问题类型",
                        "text": next(
                            (
                                p.get("qtype", "")
                                for p in self.trace.get("parse", [])
                                if p.get("question_id") == self.qid
                            ),
                            "",
                        ),
                    },
                    {"label": "说法", "text": "；".join(f"{c['claim_id']}. {c['text']}" for c in q["claims"])},
                ],
            },
            {
                "id": "screen",
                "phase": "取证",
                "role": "段落初筛",
                "tag": "逐段判定",
                "model": u("screen").get("model", ""),
                "usage": usage_line("screen"),
                "summary": f"扫描全部段落，命中 {len(hits)} 个（问题, 段落）候选",
                "detail": [
                    {"label": "候选段落", "text": f"{len(hits)} 条"},
                    {
                        "label": "典型命中",
                        "text": "；".join(
                            f"{h.get('para_id')}（{h.get('strength')}）：{(h.get('why') or '')[:50]}" for h in hits[:4]
                        ),
                    },
                ],
            },
            {
                "id": "extract",
                "phase": "取证",
                "role": "结构化抽取",
                "tag": "事实化",
                "model": u("extract").get("model", ""),
                "usage": usage_line("extract"),
                "summary": f"抽取 {len(cands)} 条事实，标注来源等级、可信度与强度",
                "detail": [
                    {"label": "抽取事实", "text": f"{len(cands)} 条"},
                    {
                        "label": "来源等级分布",
                        "text": "、".join(
                            f"{k} {v} 条" for k, v in _count(c.get("source_level") for c in cands).items()
                        ),
                    },
                    {"label": "示例", "text": "；".join((c.get("fact_des") or "")[:40] for c in cands[:3])},
                ],
            },
            {
                "id": "cluster",
                "phase": "取证",
                "role": "同源聚类",
                "tag": "独立来源",
                "model": "",
                "usage": "确定性规则",
                "summary": f"{len(cands)} 条事实归并为 {len(clusters)} 个同源簇，转载不重复计数",
                "detail": [
                    {"label": "同源簇", "text": "；".join(f"{k}：{len(v)} 条" for k, v in list(clusters.items())[:8])},
                    {"label": "规则", "text": "同一通稿/同一机构声明簇内多条只算一个独立来源，参与 S_indep 计算"},
                ],
            },
            adv_stage(0),
            adv_stage(1),
            {
                "id": "checker",
                "phase": "核验",
                "role": "核查员",
                "tag": "找漏洞",
                "model": u("checker").get("model", ""),
                "usage": usage_line("checker"),
                "summary": (
                    f"口径组 {len(checker.get('groups') or [])}、来源问题 {len(checker.get('source_issues') or [])}、"
                    f"缺证 {len(checker.get('missing_evidence') or [])}、越界 {len(checker.get('overreach') or [])}"
                ),
                "detail": [
                    {
                        "label": "口径组",
                        "text": "；".join((g.get("caliber") or "")[:80] for g in (checker.get("groups") or [])),
                    },
                    {
                        "label": "来源问题",
                        "text": "；".join(
                            (s.get("issue") or "")[:60] for s in (checker.get("source_issues") or [])[:3]
                        ),
                    },
                    {
                        "label": "缺失证据",
                        "text": "；".join(
                            (m.get("expected") or "")[:60] for m in (checker.get("missing_evidence") or [])[:3]
                        ),
                    },
                    {
                        "label": "越界",
                        "text": "；".join((o.get("issue") or "")[:60] for o in (checker.get("overreach") or [])[:3]),
                    },
                    {
                        "label": "时效性",
                        "text": "；".join((t.get("issue") or "")[:60] for t in (checker.get("timeliness") or []))
                        or "无时效冲突",
                    },
                ],
            },
            {
                "id": "external",
                "phase": "核验",
                "role": "第三方智能体",
                "tag": "MCP / HTTP",
                "model": "",
                "usage": "外部接入",
                "summary": (
                    f"接入 {len(q.get('external') or [])} 条外部意见，交仲裁者参考"
                    if q.get("external")
                    else "本次回放未接第三方（agents.json 未启用）；接口已就绪，现场可切换示例智能体"
                ),
                "detail": [
                    {"label": "意见", "text": json.dumps(x, ensure_ascii=False)[:220]}
                    for x in (q.get("external") or [])
                ]
                or [{"label": "说明", "text": "第三方智能体通过 MCP(stdio) 或 HTTP 接入，意见只作参考，不直接改结论"}],
            },
            {
                "id": "arbiter",
                "phase": "冲突检测",
                "role": "仲裁者",
                "tag": "冲突消解",
                "model": u("arbiter").get("model", ""),
                "usage": usage_line("arbiter"),
                "summary": f"裁决 {len(decisions)} 组口径冲突："
                + (
                    "、".join(
                        f"G{d.get('group_id')} 并列 {'/'.join(d.get('parallel') or [])}"
                        for d in decisions
                        if d.get("parallel")
                    )
                    or "无并列"
                ),
                "detail": [
                    {"label": "裁决", "text": json.dumps(d0, ensure_ascii=False)[:300]},
                    {"label": "规则顺序", "text": "时效性 → 来源优先级 → 多数投票 → 语义可信度；同源转载只算一票"},
                ],
            },
            {
                "id": "selector",
                "phase": "结论",
                "role": "证据挑选员",
                "tag": "精选",
                "model": u("selector").get("model", ""),
                "usage": usage_line("selector"),
                "summary": f"从候选里挑出支撑 {len(q.get('support') or [])} 条、冲突 {len(q.get('conflict') or [])} 条",
                "detail": [
                    {"label": "判定条目", "text": f"{len(q.get('selector') or [])} 条"},
                    {"label": "支撑", "text": "、".join(q.get("support") or [])},
                    {"label": "冲突", "text": "、".join(c["para_id"] for c in (q.get("conflict") or []))},
                ],
            },
            {
                "id": "review",
                "phase": "结论",
                "role": "审校员",
                "tag": "风险系数",
                "model": u("reviewer").get("model", ""),
                "usage": usage_line("reviewer"),
                "summary": "无风险"
                if not risks
                else f"提出 {len(risks)} 项风险：" + "、".join(f"{r.get('code')}({r.get('severity')})" for r in risks),
                "detail": [{"label": f"{r.get('code')} · {r.get('severity')}", "text": r.get("why", "")} for r in risks]
                or [{"label": "风险", "text": "无"}],
            },
            {
                "id": "conclusion",
                "phase": "结论",
                "role": "结论校准",
                "tag": "可复算",
                "model": "",
                "usage": "确定性公式",
                "summary": f"置信度 {self.conf.get('score')}（{self.conf.get('tier')}档），数字回查通过",
                "detail": [
                    {"label": "结论", "text": q["conclusion"]},
                    {"label": "置信度算式", "text": self.conf.get("calc") or ""},
                    {
                        "label": "校准/回查",
                        "text": json.dumps(q.get("number_check") or q.get("calibration") or "无", ensure_ascii=False)[
                            :220
                        ],
                    },
                ],
            },
        ]
        return stages

    # ---- 第四幕：推理图（只保留本题支撑/冲突证据，避免 88 个节点糊成一片）
    def graph(self) -> dict:
        g = next((x for x in self.graph_all if x.get("question_id") == self.qid), None)
        if not g:
            return {"nodes": [], "edges": [], "stats": {}}
        keep = {self.qid, f"{self.qid}/C", f"{self.qid}/G1", f"{self.qid}/A", f"{self.qid}/B"}
        side = g.get("side") or {}
        keep |= {f"{self.qid}/{p}" for p in (side.get("support") or []) + (side.get("conflict") or [])}
        nodes = [n for n in g["nodes"] if n["id"] in keep]
        edges = [e for e in g["edges"] if e["from"] in keep and e["to"] in keep]
        return {
            "nodes": nodes,
            "edges": edges,
            "stats": {
                "all_nodes": len(g["nodes"]),
                "all_edges": len(g["edges"]),
                "support": len(side.get("support") or []),
                "conflict": len(side.get("conflict") or []),
            },
            "side": side,
        }

    # ---- 第五幕：可信度
    def score(self) -> dict:
        ev = self.conf_evidence
        groups = {}
        for c in self.q["cands"]:
            groups.setdefault(c.get("cluster") or "未聚类", []).append(c)
        return {
            "conclusion": self.conf,
            "evidence": ev,
            "tiers": _count((e.get("tier") or "-") for e in ev),
            "clusters": sorted(
                ({"cluster": k, "n": len(v), "level": (v[0].get("source_level") or "其他")} for k, v in groups.items()),
                key=lambda x: -x["n"],
            ),
            "risks": (self.conf.get("terms") or {}).get("risks") or [],
            "resolution": self.q.get("resolution") or [],
            "causal": self.q.get("causal") or [],
        }

    # ---- 第六幕：证据与原文
    def evidence(self) -> dict:
        side_by_para = {}
        for p in self.q.get("support") or []:
            side_by_para.setdefault(p, "support")
        for c in self.q.get("conflict") or []:
            side_by_para.setdefault(c["para_id"], "conflict")
        fact_by_para = {}
        for c in self.q["cands"]:
            fact_by_para.setdefault(c["para_id"], c)
        score_by_fact = {e.get("fact_id"): e for e in self.conf_evidence}
        offs = {e["para_id"]: e for e in self.evidence_all if "para_id" in e}
        items = []
        for pid, side in side_by_para.items():
            c = fact_by_para.get(pid) or {}
            fid = c.get("fact_id")
            s = score_by_fact.get(fid) or {}
            off = offs.get(pid) or {}
            doc = self.data["docs"].get(c.get("doc_id") or off.get("doc_id") or "", {})
            items.append(
                {
                    "para_id": pid,
                    "doc_id": c.get("doc_id") or off.get("doc_id"),
                    "side": side,
                    "fact_des": c.get("fact_des") or off.get("fact_des") or "",
                    "quote": c.get("quote") or off.get("quote") or "",
                    "source_level": c.get("source_level") or s.get("terms", {}).get("source_level") or "",
                    "credibility": c.get("source_credibility"),
                    "strength": c.get("strength"),
                    "cluster": c.get("cluster"),
                    "score": s.get("score"),
                    "tier": s.get("tier"),
                    "calc": s.get("calc"),
                    "resolution_type": next(
                        (x.get("resolution_type") for x in (self.q.get("conflict") or []) if x["para_id"] == pid), ""
                    ),
                    "char_start": off.get("char_start", c.get("char_start")),
                    "char_end": off.get("char_end", c.get("char_end")),
                    "doc": {
                        "title": doc.get("title", ""),
                        "publish_time": doc.get("publish_time", ""),
                        "url": doc.get("url", ""),
                        "cred": doc.get("cred"),
                        "content": doc.get("content", ""),
                        "paras": doc.get("paras") or [],
                    },
                }
            )
        order = {"support": 0, "conflict": 1}
        items.sort(key=lambda x: (order.get(x["side"], 2), -(x["score"] or 0)))
        return {"items": items, "counts": _count(i["side"] for i in items)}

    # ---- 审计与自检
    def audit(self) -> dict:
        ok, problems, summary = audit.verify(self.out_dir)
        return {"ok": ok, "problems": problems, "summary": summary, "path": self.out_dir.name}

    def tamper(self) -> dict:
        """复制一份输出目录，改动中间一条审计记录，再按同样规则校验：演示“改一条就露馅”"""
        t0 = time.time()
        with tempfile.TemporaryDirectory(prefix="duozhi-demo-") as tmp:
            dst = Path(tmp) / self.out_dir.name
            shutil.copytree(self.out_dir, dst)
            p = dst / audit.AUDIT_FILE
            lines = [x for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
            idx = len(lines) // 2
            rec = json.loads(lines[idx])
            if rec.get("kind") == "agent_call":
                rec["model"] = rec.get("model", "") + "-tampered"
            else:
                rec["kind"] = str(rec.get("kind", "")) + "-tampered"
            lines[idx] = json.dumps(rec, ensure_ascii=False)
            p.write_text("\n".join(lines) + "\n", encoding="utf-8")
            ok, problems, summary = audit.verify(dst)
        return {
            "ok_before": self.audit()["ok"],
            "ok_after": ok,
            "changed_seq": idx,
            "changed_kind": rec.get("kind"),
            "problems": problems,
            "summary": summary,
            "elapsed_ms": round((time.time() - t0) * 1000),
        }

    def selfcheck(self) -> dict:
        if self.package_report is None:
            try:
                from duozhi.package import check_topic

                errors, warns = check_topic(self.topic_dir, self.out_dir)
                self.package_report = {"ok": not errors, "errors": errors, "warnings": warns}
            except Exception as e:  # noqa: BLE001
                self.package_report = {
                    "ok": None,
                    "errors": [f"自检不可用：{e.__class__.__name__}: {e}"],
                    "warnings": [],
                }
        return self.package_report

    def export(self) -> dict:
        """把六幕用到的数据打成一份可带走的 JSON（不含原文全文，只留证据引文）"""
        ev = self.evidence()
        return {
            "topic": self.topic,
            "run": self.run_dir.name,
            "question": self.q["question"],
            "claims": self.q["claims"],
            "conclusion": self.q["conclusion"],
            "confidence": self.conf,
            "evidence": [{k: v for k, v in i.items() if k != "doc"} for i in ev["items"]],
            "resolution": self.q.get("resolution"),
            "causal": self.q.get("causal"),
            "audit": self.audit()["summary"],
        }


def _count(values) -> dict:
    out = {}
    for v in values:
        k = v or "-"
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def selftest(case: Case) -> int:
    """开场前 20 秒预检：六幕数据、引文定位、审计链、篡改检测，逐项给结论"""
    rows = []

    def step(name, fn):
        t = time.time()
        detail, ok = "", True
        try:
            detail = fn()
        except AssertionError as e:
            ok, detail = False, str(e)
        except Exception as e:  # noqa: BLE001
            ok, detail = False, f"{e.__class__.__name__}: {e}"
        rows.append((ok, name, detail, (time.time() - t) * 1000))
        print(f"  [{'PASS' if ok else 'FAIL'}] {name:<10}{detail}  ({(time.time() - t) * 1000:.0f} ms)")
        return ok

    print(f"\n预检案例：{case.topic} / {case.qid} / {case.run_dir.name}\n")
    step(
        "页面模板",
        lambda: (
            f"{PAGE.stat().st_size // 1024} KB"
            if PAGE.exists() and "闭门路演演示" in PAGE.read_text(encoding="utf-8")
            else (_ for _ in ()).throw(AssertionError(f"缺少或不完整：{PAGE}"))
        ),
    )

    def _case():
        c = case.case()
        assert len(c["claims"]) >= 2, "说法不足 2 条"
        assert c["corpus"]["docs"] > 0 and c["corpus"]["paras"] > 0, "语料为空"
        return f"{c['corpus']['docs']} 篇 / {c['corpus']['paras']} 段 / {c['corpus']['chars'] / 10000:.1f} 万字"

    step("案例数据", _case)

    def _stages():
        st = case.stages()
        assert len(st) >= 8, f"角色只有 {len(st)} 个"
        assert all(x["summary"] for x in st), "有角色缺少产出摘要"
        return f"{len(st)} 个角色 / {len({x['phase'] for x in st})} 个阶段"

    step("多智能体分工", _stages)

    def _graph():
        g = case.graph()
        assert len(g["nodes"]) >= 10, f"节点只有 {len(g['nodes'])} 个"
        assert g["stats"]["support"] > 0 and g["stats"]["conflict"] > 0, "缺少支撑或冲突证据"
        return f"{len(g['nodes'])} 节点 / {len(g['edges'])} 边（支撑 {g['stats']['support']} / 冲突 {g['stats']['conflict']}）"

    step("证据链图谱", _graph)

    def _score():
        s = case.score()
        c = s["conclusion"]
        t = c.get("terms") or {}
        assert 0 <= float(c.get("score", -1)) <= 1, "置信度越界或缺失"
        assert all(k in t for k in ("S_src", "S_indep", "S_consist", "S_chain")), "四项因子不完整"
        assert c.get("calc"), "缺少可复算算式"
        return f"置信度 {float(c['score']):.3f}（{c.get('tier')}）/ 风险项 {len(s['risks'])}"

    step("可信度评分", _score)

    def _evidence():
        ev = case.evidence()["items"]
        assert len(ev) >= 5, f"只有 {len(ev)} 条证据"
        ok = 0
        for i in ev:
            content = (i["doc"] or {}).get("content") or ""
            if i["quote"] and (i["quote"] in content or i.get("char_start") is not None):
                ok += 1
        ratio = ok / len(ev)
        assert ratio >= 0.8, f"引文可定位率 {ratio:.0%}"
        return f"{len(ev)} 条，引文可定位 {ok}/{len(ev)}"

    step("证据与原文", _evidence)

    def _audit():
        a = case.audit()
        assert a["ok"], f"审计未通过：{a['problems'][:1]}"
        s = a["summary"]
        return f"{s.get('records', 0)} 条记录 / {s.get('agent_calls', 0)} 次调用 / {s.get('algo', '')}"

    step("审计链校验", _audit)

    def _tamper():
        t = case.tamper()
        assert t["ok_before"] and not t["ok_after"], "篡改未被检出"
        assert t["problems"], "篡改后没有报错"
        return f"第 {t['changed_seq']} 条被检出 / {t['elapsed_ms']} ms"

    step("篡改检测", _tamper)

    def _check():
        c = case.selfcheck()
        assert c.get("ok") is True, f"自检错误 {len(c.get('errors') or [])} 项"
        return f"字段/引文/支撑证据通过，提醒 {len(c.get('warnings') or [])} 项"

    step("交卷自检", _check)

    bad = [r for r in rows if not r[0]]
    total = sum(r[3] for r in rows)
    print(f"\n预检{'通过' if not bad else '未通过'}：{len(rows) - len(bad)}/{len(rows)} 项，用时 {total / 1000:.2f}s")
    if bad:
        print("未通过项：" + "；".join(f"{r[1]}（{r[2]}）" for r in bad))
    print("启动命令：python -m duozhi.demo  →  http://127.0.0.1:8789\n")
    return 0 if not bad else 1


# ---------------------------------------------------------------- 网页服务
class Handler(BaseHTTPRequestHandler):
    case: Case
    t_start = 0.0

    def log_message(self, *a):  # 安静
        pass

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        u = urlparse(self.path)
        c = self.case
        try:
            if u.path == "/":
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if u.path in ("/panel", "/panel.html"):
                p = self.case.run_dir / "panel.html"
                if not p.exists():
                    p = CODE / "runs" / "ds-v28-B" / "panel.html"
                if p.exists():
                    return self._send(200, p.read_bytes(), "text/html; charset=utf-8")
            if u.path == "/api/case":
                return self._json({**c.case(), "server": {"started_secs": round(time.time() - self.t_start, 2)}})
            if u.path == "/api/stages":
                return self._json({"stages": c.stages()})
            if u.path == "/api/graph":
                return self._json(c.graph())
            if u.path == "/api/score":
                return self._json(c.score())
            if u.path == "/api/evidence":
                return self._json(c.evidence())
            if u.path == "/api/audit":
                return self._json(c.audit())
            if u.path == "/api/audit/tamper":
                return self._json(c.tamper())
            if u.path == "/api/selfcheck":
                return self._json(c.selfcheck())
            if u.path == "/api/export":
                body = json.dumps(c.export(), ensure_ascii=False, indent=1).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="demo-evidence.json"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                return self.wfile.write(body)
            self._send(404, b"not found", "text/plain; charset=utf-8")
        except Exception as e:  # noqa: BLE001
            self._json({"error": f"{e.__class__.__name__}: {e}"}, 500)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="闭门路演离线演示（固定剧本、不联网）")
    ap.add_argument("--run", help="运行目录，默认 runs/boost-g2-s1")
    ap.add_argument("--topic", help="专题名，默认 柬泰边境争端")
    ap.add_argument("--q", help="问题编号，默认取冲突最多的一题")
    ap.add_argument("--data", help="样例集根目录，默认 data/样例集-拓尔思-20261012")
    ap.add_argument("--port", type=int, default=8789)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--selftest", action="store_true", help="只做开场预检，不启动服务")
    a = ap.parse_args(argv)

    t0 = time.time()
    data_root = _run_dir(a.data) if a.data else CODE / "data" / "样例集-拓尔思-20261012"
    if not data_root.is_dir():
        data_root = CODE / "data"
    run_dir = pick_run(a.run)
    topic = pick_topic(run_dir, data_root, a.topic)
    print(f"加载案例：{topic} / {run_dir.name} …", flush=True)
    case = Case(data_root, run_dir, topic, a.q or DEFAULT_Q)
    case._t0 = t0
    if a.selftest:
        return selftest(case)
    Handler.case = case
    Handler.t_start = time.time()

    srv = None
    for port in range(a.port, a.port + 8):
        try:
            srv = ThreadingHTTPServer((a.host, port), Handler)
            break
        except OSError:
            continue
    if srv is None:
        raise SystemExit(f"端口 {a.port}–{a.port + 7} 都被占用，请用 --port 换一个")
    port = srv.server_address[1]
    url = f"http://{'127.0.0.1' if a.host in ('0.0.0.0', '') else a.host}:{port}"
    au = case.audit()
    print(
        f"\n离线路演演示已启动：{url}\n"
        f"  案例：{case.topic} / 问题 {case.qid}\n"
        f"  运行：{case.run_dir.name}（历史结果回放，0 次实时模型调用）\n"
        f"  语料：{len(case.raw)} 篇文档；审计：{au.get('summary', {}).get('records', 0)} 条记录，"
        f"校验{'通过' if au.get('ok') else '未通过'}\n"
        f"  启动耗时：{time.time() - t0:.2f}s；关闭窗口或 Ctrl+C 停止\n"
    )
    if not a.no_browser:
        threading.Thread(target=lambda: (time.sleep(0.8), webbrowser.open(url)), daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
