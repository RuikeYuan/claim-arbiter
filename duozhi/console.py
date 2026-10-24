"""
演示操作台：本地网页，选专题（或上传新专题）→ 运行 → 实时查看各智能体的调用与输出 → 研判面板 → 评分 → 下载提交包。
只用 Python 标准库提供网页服务，不需要额外依赖；同一时间只运行一个任务。

用法：python -m duozhi.console [--data ../data] [--port 8765]
浏览器打开 http://127.0.0.1:8765
"""

from __future__ import annotations

import argparse
import base64
import hmac
import io
import json
import os
import sys
import threading
import time
import traceback
import webbrowser
import zipfile
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from loguru import logger

from duozhi import llm as llm_mod
from duozhi import model_config, package, viz
from duozhi.pipeline import TopicRun, load_questions

HERE = Path(__file__).resolve().parent
CODE = HERE.parent
PAGE = HERE / "web" / "console.html"
BJ = timezone(timedelta(hours=8))

# DeepSeek 价格（元 / 百万 token）：工作日 9–12、14–18 为高峰，其余为闲时
PRICE = {"闲时": (1.0, 4.0), "高峰": (2.0, 8.0)}


def period(now: datetime | None = None) -> str:
    now = now or datetime.now(BJ)
    peak = now.weekday() < 5 and (9 <= now.hour < 12 or 14 <= now.hour < 18)
    return "高峰" if peak else "闲时"


class Aborted(BaseException):
    """继承 BaseException：越过大模型客户端的重试逻辑，直接中止"""


# ---------------------------------------------------------------- 专题
def list_topics(data_root: Path):
    out = []
    for raw in sorted(data_root.glob("**/raw_documents.json")):
        td = raw.parent
        qf = td / "questions.json" if (td / "questions.json").exists() else td / "conclusions.json"
        if not qf.exists():
            continue
        try:
            qs = json.loads(qf.read_text(encoding="utf-8"))
            docs = json.loads(raw.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        out.append(
            {
                "key": str(td.relative_to(data_root)),
                "name": td.name,
                "group": str(td.parent.relative_to(data_root)) if td.parent != data_root else data_root.name,
                "docs": len(docs),
                "paras": sum(len(d.get("paragraphs", [])) for d in docs),
                "questions": [{"question_id": q["question_id"], "question": q["question"]} for q in qs],
                "has_gold": (td / "evidence_samples.json").exists(),
            }
        )
    return out


def save_upload(data_root: Path, body: dict) -> str:
    name = "".join(c for c in body["name"].strip() if c not in '\\/:*?"<>|') or "未命名专题"
    td = data_root / "上传" / name
    td.mkdir(parents=True, exist_ok=True)
    raw = json.loads(body["raw_documents"])
    qs = json.loads(body["questions"])
    if not isinstance(raw, list) or not all("doc_id" in d and "content" in d for d in raw):
        raise ValueError("raw_documents.json 格式不对：应为文档数组，每篇含 doc_id、content、paragraphs")
    if isinstance(qs, dict):
        qs = qs.get("questions", [])
    qs = [
        {"question_id": q.get("question_id") or f"q_{i + 1:03d}", "question": q["question"]} for i, q in enumerate(qs)
    ]
    (td / "raw_documents.json").write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
    (td / "questions.json").write_text(json.dumps(qs, ensure_ascii=False, indent=1), encoding="utf-8")
    return str(td.relative_to(data_root))


# ---------------------------------------------------------------- 任务
def summarize(rec: dict) -> str:
    """给事件流用的一句话摘要"""
    o, t = rec["output"], rec["task"]
    try:
        if t == "parse":
            return "；".join(
                f"{q.get('question_id')} 拆出 {len(q.get('claims', []))} 个说法" for q in o.get("questions", [])
            )
        if t == "screen":
            return f"命中 {len(o.get('hits', []))} 个（问题, 段落）"
        if t == "extract":
            fs = o.get("facts", []) if isinstance(o, dict) else o
            return f"抽出 {len(fs)} 条事实" + (
                f"：{fs[0].get('fact_des', '')[:40]}…" if fs and isinstance(fs[0], dict) else ""
            )
        if t == "advocate":
            return f"说法{o.get('claim_id', '')}：" + (o.get("case") or json.dumps(o, ensure_ascii=False))[:90]
        if t == "checker":
            return (
                f"口径组 {len(o.get('groups', []))}、时效 {len(o.get('timeliness', []))}、来源问题 {len(o.get('source_issues', []))}、"
                f"缺证 {len(o.get('missing_evidence', []))}、越界 {len(o.get('overreach', []))}"
            )
        if t.startswith("arbiter") or t in ("single", "rewrite"):
            return "结论：" + (o.get("conclusion") or "")[:90]
        if t == "selector":
            items = o.get("items", []) if isinstance(o, dict) else o
            lab = [i.get("label") for i in items if isinstance(i, dict)]
            return f"判定 {len(lab)} 条：支撑 {lab.count('support')}、冲突 {lab.count('conflict')}、无关 {lab.count('none')}"
        if t == "ranker":
            return f"精选 支撑 {len(o.get('support') or [])} 条、冲突 {len(o.get('conflict') or [])} 条：{(o.get('why') or '')[:60]}"
        if t == "reviewer":
            rs = o.get("risks", []) if isinstance(o, dict) else o
            return (
                "无风险"
                if not rs
                else "风险 " + "、".join(f"{r.get('code')}({r.get('severity')})" for r in rs if isinstance(r, dict))
            )
        if t in ("semjudge", "concljudge"):
            return (
                (o.get("label", "") + " " + o.get("why", ""))[:90]
                if "label" in o
                else f"语义匹配 {len(o.get('pairs', []))} 对"
            )
    except Exception:  # noqa: BLE001
        pass
    return json.dumps(o, ensure_ascii=False)[:90]


class Job:
    def __init__(self, kind: str, topics: list, data_root: Path, mode: str = "multi", run_dir: Path | None = None):
        self.id = datetime.now(BJ).strftime("%Y%m%d-%H%M%S")
        self.kind, self.topics, self.data_root, self.mode = kind, topics, data_root, mode
        self.run_dir = run_dir or CODE / "runs" / (f"console-{self.id}" + ("" if mode == "multi" else "-single"))
        self.events: list = []  # {"i","t","type",...}
        self.calls: list = []  # 完整输入输出，按需取
        self.status, self.error = "running", ""
        self.topic, self.question, self.stage = "", "", ""
        self.abort = False
        self.started = time.time()
        self.results: dict = {}
        self.lock = threading.Lock()

    def emit(self, type_: str, **kw):
        with self.lock:
            self.events.append({"i": len(self.events), "t": round(time.time() - self.started, 1), "type": type_, **kw})

    def on_call(self, rec: dict):
        if self.abort:
            raise Aborted()
        with self.lock:
            n = len(self.calls)
            self.calls.append({**rec, "topic": self.topic, "question": self.question})
        self.emit(
            "call",
            n=n,
            role=rec["role"],
            task=rec["task"],
            cached=rec["cached"],
            secs=rec["secs"],
            pt=rec["prompt_tokens"],
            ct=rec["completion_tokens"],
            topic=self.topic,
            question=self.question,
            stage=self.stage,
            summary=summarize(rec),
            in_len=len(rec["user"]),
        )

    def snapshot(self, since: int) -> dict:
        with self.lock:
            ev = self.events[since:]
            calls = self.calls
            pt = sum(c["prompt_tokens"] for c in calls)
            ct = sum(c["completion_tokens"] for c in calls)
        pin, pout = PRICE[period()]
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "error": self.error,
            "events": ev,
            "topic": self.topic,
            "question": self.question,
            "stage": self.stage,
            "elapsed": round(time.time() - self.started),
            "run": self.run_dir.name,
            "stats": {
                "calls": len(calls),
                "cached": sum(c["cached"] for c in calls),
                "prompt_tokens": pt,
                "completion_tokens": ct,
                "cost": round((pt * pin + ct * pout) / 1e6, 2),
                "period": period(),
            },
            "results": self.results,
        }


def make_run_class(job: Job):
    class ConsoleRun(TopicRun):
        def _stage(self, name, fn, *a):
            job.stage = name
            job.emit("stage", stage=name, topic=job.topic)
            return fn(*a)

        def parse(self):
            return self._stage("问题解析", super().parse)

        def screen(self):
            return self._stage("初筛", super().screen)

        def extract(self):
            r = self._stage("事实抽取", super().extract)
            job.emit("info", text="候选证据：" + "，".join(f"{q} {len(v)} 条" for q, v in self.evidence.items()))
            return r

        def deliberate(self, q):
            job.question = q["question_id"]
            job.emit(
                "question",
                question=q["question_id"],
                text=q["question"],
                claims=[f"{c['claim_id']}：{c['text']}" for c in q.get("claims", [])],
            )
            return self._stage("研判", super().deliberate, q)

        def assemble(self, q, d):
            out = super().assemble(q, d)
            c = out["conclusion"]
            conf = out["confidence"].get("conclusion_confidence", {})
            job.emit(
                "conclusion",
                question=q["question_id"],
                text=c.get("conclusion", ""),
                score=conf.get("score"),
                tier=conf.get("tier"),
                calc=conf.get("calc", ""),
                sup=len(c.get("supporting_facts", [])),
                conf=len(c.get("conflicting_facts", [])),
            )
            return out

    return ConsoleRun


def run_job(job: Job):
    llm_mod.HOOKS.append(job.on_call)
    sink = logger.add(
        lambda m: job.emit("log", level=m.record["level"].name, text=m.record["message"][:300]),
        level="INFO",
        format="{message}",
    )
    old_mode = os.environ.get("DUOZHI_MODE")
    try:
        if job.mode == "single":
            os.environ["DUOZHI_MODE"] = "single"
        else:
            os.environ.pop("DUOZHI_MODE", None)
        if job.kind == "run":
            Run = make_run_class(job)
            job.run_dir.mkdir(parents=True, exist_ok=True)
            (job.run_dir / "console_models.json").write_text(
                json.dumps(model_config.snapshot(), ensure_ascii=False, indent=1), encoding="utf-8"
            )
            job.emit("models", models=model_config.snapshot())
            for key in job.topics:
                td = job.data_root / key
                job.topic, job.question = td.name, ""
                job.emit("topic", topic=td.name)
                Run(
                    td, load_questions(td, str(td / "questions.json") if (td / "questions.json").exists() else None)
                ).run(job.run_dir / td.name)
                job.emit("topic_done", topic=td.name)
            (job.run_dir / "console_topics.json").write_text(
                json.dumps(job.topics, ensure_ascii=False), encoding="utf-8"
            )
            job.results = {"run": job.run_dir.name}
        elif job.kind == "score":
            job.results = score_run(job)
        job.status = "done"
        job.emit("done")
    except Aborted:
        job.status, job.error = "stopped", "已手动停止"
        job.emit("stopped")
    except Exception as e:  # noqa: BLE001
        job.status, job.error = "error", f"{e.__class__.__name__}: {e}"
        job.emit("error", text=traceback.format_exc()[-1500:])
    finally:
        llm_mod.HOOKS.remove(job.on_call)
        logger.remove(sink)
        if old_mode is None:
            os.environ.pop("DUOZHI_MODE", None)
        else:
            os.environ["DUOZHI_MODE"] = old_mode


def score_run(job: Job) -> dict:
    """客观分（精确 + 语义匹配）与结论一致性（大模型判定）"""
    from duozhi.eval.conclusion import PROMPT
    from duozhi.eval.scorer import score
    from duozhi.llm import get_llm

    judge = get_llm("judge")
    out = {}
    for key in job.topics:
        td, od = job.data_root / key, job.run_dir / Path(key).name
        if not (td / "evidence_samples.json").exists() or not (od / "evidence.json").exists():
            continue
        job.topic = td.name
        job.stage = "评分"
        job.emit("topic", topic=td.name)
        s = score(td, od, judge)
        gold = json.loads((td / "conclusions.json").read_text(encoding="utf-8"))
        mine = {q["question_id"]: q for q in json.loads((od / "conclusions.json").read_text(encoding="utf-8"))}
        labels = []
        for g in gold:
            job.question = g["question_id"]
            r = judge.json(
                "concljudge",
                PROMPT,
                f"问题：{g['question']}\n\n标准结论：{g['conclusion']}\n\n系统结论：{mine.get(g['question_id'], {}).get('conclusion', '')}",
            )
            labels.append(
                {"question_id": g["question_id"], "label": r.get("label"), "why": r.get("why"), "gold": g["conclusion"]}
            )
        out[td.name] = {
            "objective": s.get("exact_match_points_of_32"),
            "evidence": s.get("evidence"),
            "supporting": s.get("supporting"),
            "conflicting": s.get("conflicting"),
            "labels": labels,
        }
    (job.run_dir / "console_score.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"score": out}


# ---------------------------------------------------------------- 历史运行
def run_topics(run_dir: Path, data_root: Path) -> list:
    f = run_dir / "console_topics.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    keys = {Path(t["key"]).name: t["key"] for t in list_topics(data_root)}
    return [
        keys[d.name]
        for d in sorted(run_dir.iterdir())
        if d.is_dir() and d.name in keys and (d / "conclusions.json").exists()
    ]


def list_runs(data_root: Path) -> list:
    runs = []
    root = CODE / "runs"
    if not root.exists():
        return runs
    dirs = []
    for d in root.iterdir():
        tops = [t for t in d.iterdir() if t.is_dir() and (t / "conclusions.json").exists()] if d.is_dir() else []
        if tops:
            dirs.append((max((t / "conclusions.json").stat().st_mtime for t in tops), d, tops))
    for mt, d, tops in sorted(dirs, key=lambda x: x[0], reverse=True):
        sc = d / "console_score.json"
        mf = d / "console_models.json"
        models = json.loads(mf.read_text(encoding="utf-8")) if mf.exists() else None
        runs.append(
            {
                "run": d.name,
                "topics": [t.name for t in tops],
                "models": models,
                "time": datetime.fromtimestamp(mt, BJ).strftime("%m-%d %H:%M"),
                "score": json.loads(sc.read_text(encoding="utf-8")) if sc.exists() else None,
            }
        )
    return runs[:40]


def run_detail(run_dir: Path, data_root: Path) -> dict:
    out = []
    for key in run_topics(run_dir, data_root):
        od = run_dir / Path(key).name
        concl = json.loads((od / "conclusions.json").read_text(encoding="utf-8"))
        confs = (
            {
                c["question_id"]: c.get("conclusion_confidence", {})
                for c in json.loads((od / "confidence.json").read_text(encoding="utf-8"))
            }
            if (od / "confidence.json").exists()
            else {}
        )
        trace = json.loads((od / "trace.json").read_text(encoding="utf-8")) if (od / "trace.json").exists() else {}
        out.append(
            {
                "key": key,
                "name": od.name,
                "usage": trace.get("llm_usage", {}),
                "questions": [
                    {
                        "question_id": q["question_id"],
                        "question": q["question"],
                        "conclusion": q["conclusion"],
                        "sup": len(q.get("supporting_facts", [])),
                        "conf": len(q.get("conflicting_facts", [])),
                        "score": confs.get(q["question_id"], {}).get("score"),
                        "tier": confs.get(q["question_id"], {}).get("tier")
                        or confs.get(q["question_id"], {}).get("level"),
                    }
                    for q in concl
                ],
            }
        )
    sc = run_dir / "console_score.json"
    return {
        "run": run_dir.name,
        "topics": out,
        "score": json.loads(sc.read_text(encoding="utf-8")) if sc.exists() else None,
    }


def panel_html(run_dir: Path, data_root: Path) -> bytes:
    topics = [viz.topic_data(data_root / k, run_dir / Path(k).name) for k in run_topics(run_dir, data_root)]
    dest = run_dir / "panel.html"
    viz.render(topics, run_dir.name, dest)
    return dest.read_bytes()


def submission_zip(run_dir: Path, data_root: Path) -> tuple[bytes, list]:
    buf, report = io.BytesIO(), []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        if package.DOC.exists():
            z.write(package.DOC, "字段说明.docx")
        for key in run_topics(run_dir, data_root):
            td, od = data_root / key, run_dir / Path(key).name
            errs, warns = package.check_topic(td, od)
            report.append({"topic": td.name, "errors": errs, "warnings": warns})
            for f in package.FILES:
                if (od / f).exists():
                    z.write(od / f, f"{td.name}/{f}")
    return buf.getvalue(), report


# ---------------------------------------------------------------- 网页服务
class State:
    job: Job | None = None
    data_root: Path = CODE / "data" if (CODE / "data").exists() else CODE.parent / "data"


def api_key_status() -> dict:
    roles = [r for r in llm_mod.ROLES if os.getenv(f"DUOZHI_{r}_API_KEY")]
    return {
        "default": bool(os.getenv("DUOZHI_LLM_API_KEY")),
        "roles": roles,
        "model": os.getenv("DUOZHI_LLM_MODEL", ""),
        "base_url": os.getenv("DUOZHI_LLM_BASE_URL", ""),
        "fake": os.getenv("DUOZHI_LLM_FAKE") == "1",
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # 安静
        pass

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _run_dir(self, name: str) -> Path:
        p = (CODE / "runs" / unquote(name)).resolve()
        if p.parent != (CODE / "runs").resolve() or not p.is_dir():
            raise FileNotFoundError(name)
        return p

    def _authed(self) -> bool:
        """设置了 DUOZHI_CONSOLE_PASSWORD 时要求 HTTP Basic 认证（用户名任意）；部署到服务器时必须设置"""
        pw = os.getenv("DUOZHI_CONSOLE_PASSWORD", "")
        if not pw:
            return True
        h = self.headers.get("Authorization", "")
        if h.startswith("Basic "):
            try:
                given = base64.b64decode(h[6:]).decode("utf-8").split(":", 1)[1]
                if hmac.compare_digest(given.encode(), pw.encode()):
                    return True
            except Exception:  # noqa: BLE001
                pass
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="duozhi", charset="UTF-8"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def do_GET(self):
        if not self._authed():
            return
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path == "/":
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if u.path == "/api/status":
                j = State.job
                return self._json(
                    {
                        "key": api_key_status(),
                        "period": period(),
                        "price": PRICE[period()],
                        "data_root": str(State.data_root),
                        "job": j.snapshot(len(j.events)) if j else None,
                    }
                )
            if u.path == "/api/models":
                return self._json(model_config.current())
            if u.path == "/api/topics":
                return self._json(list_topics(State.data_root))
            if u.path == "/api/runs":
                return self._json(list_runs(State.data_root))
            if u.path == "/api/job":
                j = State.job
                return self._json(j.snapshot(int(q.get("since", ["0"])[0])) if j else None)
            if u.path.startswith("/api/call/"):
                j = State.job
                n = int(u.path.rsplit("/", 1)[1])
                return self._json(j.calls[n] if j and 0 <= n < len(j.calls) else {})
            if u.path.startswith("/api/run/"):
                return self._json(run_detail(self._run_dir(u.path[9:]), State.data_root))
            if u.path.startswith("/panel/"):
                return self._send(
                    200, panel_html(self._run_dir(u.path[7:]), State.data_root), "text/html; charset=utf-8"
                )
            if u.path.startswith("/zip/"):
                rd = self._run_dir(u.path[5:])
                body, report = submission_zip(rd, State.data_root)
                if q.get("check"):
                    return self._json(report)
                fn = f"提交-{rd.name}.zip"
                return self._send(
                    200,
                    body,
                    "application/zip",
                    {
                        "Content-Disposition": f"attachment; filename*=UTF-8''{__import__('urllib.parse').parse.quote(fn)}"
                    },
                )
            self._send(404, b"not found", "text/plain")
        except FileNotFoundError:
            self._send(404, b"not found", "text/plain")
        except Exception as e:  # noqa: BLE001
            self._json({"error": f"{e.__class__.__name__}: {e}"}, 500)

    def do_POST(self):
        if not self._authed():
            return
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        try:
            if u.path == "/api/upload":
                return self._json({"key": save_upload(State.data_root, body)})
            if u.path == "/api/key":
                k = (body.get("key") or "").strip()
                if k:
                    os.environ["DUOZHI_LLM_API_KEY"] = k  # 只在本进程内有效，不写盘
                    os.environ.setdefault("DUOZHI_LLM_BASE_URL", body.get("base_url") or "https://api.deepseek.com")
                    os.environ.setdefault("DUOZHI_LLM_MODEL", body.get("model") or "deepseek-flash")
                return self._json(api_key_status())
            if u.path == "/api/models":
                if State.job and State.job.status == "running":
                    return self._json({"error": "运行中不能改模型配置，请先停止或等待完成"}, 409)
                return self._json(model_config.apply(body))
            if u.path == "/api/models/test":
                return self._json(model_config.test(body.get("provider"), body.get("model"), body.get("key")))
            if u.path in ("/api/run", "/api/score"):
                if State.job and State.job.status == "running":
                    return self._json({"error": "已有任务在运行"}, 409)
                miss = model_config.problems()
                if miss:
                    return self._json({"error": "以下智能体所选厂商还没有 API Key：" + "、".join(miss)}, 400)
                if u.path == "/api/run":
                    topics = body.get("topics") or []
                    if not topics:
                        return self._json({"error": "请先选择专题"}, 400)
                    job = Job("run", topics, State.data_root, body.get("mode", "multi"))
                else:
                    rd = self._run_dir(body["run"])
                    job = Job("score", run_topics(rd, State.data_root), State.data_root, run_dir=rd)
                State.job = job
                threading.Thread(target=run_job, args=(job,), daemon=True).start()
                return self._json({"id": job.id})
            if u.path == "/api/stop":
                if State.job:
                    State.job.abort = True
                return self._json({"ok": True})
            self._send(404, b"not found", "text/plain")
        except Exception as e:  # noqa: BLE001
            self._json({"error": f"{e.__class__.__name__}: {e}"}, 500)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(State.data_root))
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    State.data_root = Path(a.data).resolve()
    State.data_root.mkdir(parents=True, exist_ok=True)
    model_config.init_keys()
    if a.host not in ("127.0.0.1", "localhost") and not os.getenv("DUOZHI_CONSOLE_PASSWORD"):
        sys.exit("对外监听（--host 非 127.0.0.1）时必须设置访问密码：环境变量 DUOZHI_CONSOLE_PASSWORD")
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    url = f"http://127.0.0.1:{a.port}"
    print(f"演示操作台已启动：{url}    数据目录：{State.data_root}    关闭此窗口即停止")
    if not a.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    srv.serve_forever()


if __name__ == "__main__":
    main()
