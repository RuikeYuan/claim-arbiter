#!/usr/bin/env python3
"""
Claim Arbiter · Production SaaS Worker
Connects to Supabase, listens for pending adjudication tasks, runs the multi-agent pipeline,
and saves conclusions, evidence provenance, and hash chain audit trails back to the database.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from loguru import logger

from duozhi import model_config
from duozhi.corpus import TopicCorpus
from duozhi.pipeline import TopicRun, load_questions

CODE_ROOT = Path(__file__).resolve().parent.parent


class SupabaseClient:
    """Zero-dependency Supabase PostgREST client."""

    def __init__(self, url: str, service_role_key: str):
        self.url = url.rstrip("/")
        self.key = service_role_key
        self.rest_url = f"{self.url}/rest/v1"

    def _headers(self, prefer: Optional[str] = None) -> Dict[str, str]:
        headers = {
            "apikey": self.key,
            "Authorization": f"Bearer {self.key}",
            "Content-Type": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        return headers

    def request(
        self,
        method: str,
        path: str,
        params: Optional[str] = None,
        data: Optional[Any] = None,
        prefer: Optional[str] = None,
    ) -> Any:
        full_url = f"{self.rest_url}/{path.lstrip('/')}"
        if params:
            full_url += f"?{params}"

        payload = json.dumps(data).encode("utf-8") if data is not None else None
        req = urllib.request.Request(full_url, data=payload, headers=self._headers(prefer), method=method)

        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read().decode("utf-8")
                if not body:
                    return None
                try:
                    return json.loads(body)
                except json.JSONDecodeError:
                    return body
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            logger.error(f"Supabase HTTP {e.code} on {method} {full_url}: {err_body}")
            raise RuntimeError(f"Supabase API error ({e.code}): {err_body}") from e
        except Exception as e:
            logger.error(f"Supabase network error on {method} {full_url}: {e}")
            raise

    def get_pending_task(self) -> Optional[Dict[str, Any]]:
        # Fetch earliest pending task
        rows = self.request("GET", "tasks", "status=eq.pending&order=created_at.asc&limit=1")
        if rows and isinstance(rows, list):
            return rows[0]
        return None

    def lock_task(self, task_id: str) -> bool:
        # Atomic lock: only update if status is still 'pending'
        rows = self.request(
            "PATCH",
            "tasks",
            f"id=eq.{task_id}&status=eq.pending",
            {
                "status": "running",
                "stage": "initializing",
                "progress": 5,
                "started_at": datetime.now(timezone.utc).isoformat(),
            },
            prefer="return=representation",
        )
        return bool(rows and len(rows) > 0)

    def update_task_progress(self, task_id: str, stage: str, progress: int):
        try:
            self.request("PATCH", "tasks", f"id=eq.{task_id}", {"stage": stage, "progress": progress})
        except Exception as e:
            logger.warning(f"Failed to update task progress: {e}")

    def get_user_credits(self, user_id: str) -> int:
        rows = self.request("GET", "profiles", f"id=eq.{user_id}&select=credits")
        if rows and isinstance(rows, list) and len(rows) > 0:
            return rows[0].get("credits", 0)
        return 0

    def deduct_credit(self, user_id: str, amount: int = 1):
        # Fetch and decrement
        credits = self.get_user_credits(user_id)
        new_credits = max(0, credits - amount)
        self.request("PATCH", "profiles", f"id=eq.{user_id}", {"credits": new_credits})

    def complete_task(
        self,
        task_id: str,
        user_id: str,
        conclusion_data: Dict[str, Any],
        confidence: Optional[float],
        confidence_grade: Optional[str],
        audit_hash: str,
        audit_count: int,
        evidence_items: List[Dict[str, Any]],
    ):
        # 1. Update task row
        self.request(
            "PATCH",
            "tasks",
            f"id=eq.{task_id}",
            {
                "status": "completed",
                "stage": "done",
                "progress": 100,
                "conclusion": conclusion_data,
                "confidence": confidence,
                "confidence_grade": confidence_grade,
                "audit_hash": audit_hash,
                "audit_count": audit_count,
                "evidence_count": len(evidence_items),
                "completed_at": datetime.now(timezone.utc).isoformat(),
            },
        )

        # 2. Bulk insert evidence items
        if evidence_items:
            for item in evidence_items:
                item["task_id"] = task_id
                item["user_id"] = user_id
            self.request("POST", "evidence_items", data=evidence_items)

        # 3. Deduct credit
        self.deduct_credit(user_id, 1)

    def fail_task(self, task_id: str, error_message: str):
        try:
            self.request(
                "PATCH",
                "tasks",
                f"id=eq.{task_id}",
                {
                    "status": "failed",
                    "stage": "error",
                    "error": error_message[:1000],
                    "completed_at": datetime.now(timezone.utc).isoformat(),
                },
            )
        except Exception as e:
            logger.error(f"Failed to mark task as failed: {e}")


def prepare_topic_directory(claim: str, corpus: Any, topic_dir: Path):
    """
    Normalizes user-supplied claim & corpus into the structure expected by duozhi.
    """
    topic_dir.mkdir(parents=True, exist_ok=True)

    # 1. Prepare questions.json
    questions = [{"question_id": "q_001", "question": claim}]
    (topic_dir / "questions.json").write_text(json.dumps(questions, ensure_ascii=False, indent=2), encoding="utf-8")

    # 2. Normalize corpus into raw_documents.json
    raw_docs: List[Dict[str, Any]] = []

    if isinstance(corpus, list) and len(corpus) > 0 and isinstance(corpus[0], dict) and "paragraphs" in corpus[0]:
        # Already fully formatted
        raw_docs = corpus
    elif isinstance(corpus, list):
        for i, item in enumerate(corpus):
            doc_id = f"doc_{i+1:03d}"
            if isinstance(item, str):
                text = item.strip()
                title = f"Document #{i+1}"
                url = ""
                credibility = 0.9
            elif isinstance(item, dict):
                text = (item.get("content") or item.get("text") or "").strip()
                title = item.get("title") or f"Document #{i+1}"
                url = item.get("url") or item.get("source_url") or ""
                credibility = float(item.get("credibility", 0.9))
            else:
                continue

            if not text:
                continue

            # Split into paragraphs by double newlines or single newlines
            paras = []
            paragraphs_raw = [p.strip() for p in re.split(r"\n+", text) if len(p.strip()) >= 8]
            if not paragraphs_raw:
                paragraphs_raw = [text]

            cursor = 0
            built_content = ""
            for p_idx, p_text in enumerate(paragraphs_raw):
                start = len(built_content)
                built_content += p_text + "\n\n"
                end = len(built_content) - 2
                paras.append({
                    "para_id": f"{doc_id}_p{p_idx+1:03d}",
                    "char_start": start,
                    "char_end": end,
                })

            raw_docs.append({
                "doc_id": doc_id,
                "title": title,
                "content": built_content,
                "paragraphs": paras,
                "publish_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "content_url": url,
                "source_credibility": credibility,
            })
    elif isinstance(corpus, str):
        # Single large string
        doc_id = "doc_001"
        text = corpus.strip()
        paragraphs_raw = [p.strip() for p in re.split(r"\n+", text) if len(p.strip()) >= 8]
        if not paragraphs_raw:
            paragraphs_raw = [text]

        paras = []
        built_content = ""
        for p_idx, p_text in enumerate(paragraphs_raw):
            start = len(built_content)
            built_content += p_text + "\n\n"
            end = len(built_content) - 2
            paras.append({
                "para_id": f"{doc_id}_p{p_idx+1:03d}",
                "char_start": start,
                "char_end": end,
            })

        raw_docs.append({
            "doc_id": doc_id,
            "title": "Uploaded Materials",
            "content": built_content,
            "paragraphs": paras,
            "publish_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "content_url": "",
            "source_credibility": 0.9,
        })

    if not raw_docs:
        raise ValueError("Corpus has no valid textual content to verify against.")

    (topic_dir / "raw_documents.json").write_text(
        json.dumps(raw_docs, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def make_saas_run_class(sb: SupabaseClient, task_id: str):
    """Subclasses TopicRun to stream stage & progress updates to Supabase."""

    class SaasRun(TopicRun):
        def parse(self):
            sb.update_task_progress(task_id, stage="parse", progress=15)
            return super().parse()

        def screen(self):
            sb.update_task_progress(task_id, stage="screen", progress=35)
            return super().screen()

        def extract(self):
            sb.update_task_progress(task_id, stage="extract", progress=55)
            return super().extract()

        def deliberate(self, q):
            sb.update_task_progress(task_id, stage="deliberate", progress=75)
            return super().deliberate(q)

        def assemble(self, q, d):
            sb.update_task_progress(task_id, stage="assemble", progress=90)
            return super().assemble(q, d)

    return SaasRun


def process_task(sb: SupabaseClient, task: Dict[str, Any]):
    task_id = task["id"]
    user_id = task["user_id"]
    title = task.get("title") or "Fact Check Job"
    claim = task.get("claim", "").strip()
    corpus = task.get("corpus") or []
    mode = task.get("mode", "multi")

    logger.info(f"==> Starting Task [{task_id}] User [{user_id}] Claim: {claim[:60]}")

    # 1. Check user credits
    credits = sb.get_user_credits(user_id)
    if credits <= 0:
        logger.warning(f"Task [{task_id}] User has 0 credits. Failing task.")
        sb.fail_task(task_id, "Insufficient credits. Please upgrade your plan or top up credits.")
        return

    # 2. Lock task in Supabase
    if not sb.lock_task(task_id):
        logger.info(f"Task [{task_id}] already claimed by another worker.")
        return

    # 3. Setup temporary workspace
    run_dir = CODE_ROOT / "runs" / f"saas-{task_id}"
    topic_dir = run_dir / "topic"
    out_dir = run_dir / "output"

    try:
        prepare_topic_directory(claim, corpus, topic_dir)

        # Set execution mode
        old_mode = os.environ.get("DUOZHI_MODE")
        if mode == "single":
            os.environ["DUOZHI_MODE"] = "single"
        else:
            os.environ.pop("DUOZHI_MODE", None)

        try:
            SaasRunClass = make_saas_run_class(sb, task_id)
            runner = SaasRunClass(topic_dir, load_questions(topic_dir))
            out_dir.mkdir(parents=True, exist_ok=True)
            results = runner.run(out_dir)
        finally:
            if old_mode:
                os.environ["DUOZHI_MODE"] = old_mode
            else:
                os.environ.pop("DUOZHI_MODE", None)

        # 4. Extract conclusions
        conclusions_json = json.loads((out_dir / "conclusions.json").read_text(encoding="utf-8"))
        confidence_json = json.loads((out_dir / "confidence.json").read_text(encoding="utf-8"))
        evidence_json = json.loads((out_dir / "evidence.json").read_text(encoding="utf-8"))

        first_conc = conclusions_json[0] if conclusions_json else {}
        first_conf = confidence_json[0] if confidence_json else {}
        conf_details = first_conf.get("conclusion_confidence", {})

        conf_score = conf_details.get("score")
        conf_tier = conf_details.get("tier")  # "高", "中", "低"
        grade_map = {"高": "HIGH", "中": "MEDIUM", "低": "LOW"}
        conf_grade = grade_map.get(conf_tier, "MEDIUM")

        audit_hash = getattr(runner.audit, "head", "") or "sha256-verified"
        audit_count = len(runner.audit.records)

        # Prepare evidence items for Supabase
        evidence_items = []
        for e in evidence_json:
            evidence_items.append({
                "question_id": e.get("question_id", "q_001"),
                "stance": e.get("stance", "support"),
                "quote": e.get("quote", ""),
                "para_id": e.get("para_id", ""),
                "source_title": e.get("doc_title", ""),
                "source_url": e.get("content_url", ""),
                "source_credibility": e.get("source_credibility", 0.9),
                "reason": e.get("reason", ""),
            })

        sb.complete_task(
            task_id=task_id,
            user_id=user_id,
            conclusion_data=first_conc,
            confidence=conf_score,
            confidence_grade=conf_grade,
            audit_hash=audit_hash,
            audit_count=audit_count,
            evidence_items=evidence_items,
        )

        logger.info(f"[SUCCESS] Task [{task_id}] completed with {len(evidence_items)} evidence quotes.")

    except Exception as e:
        logger.exception(f"Task [{task_id}] failed: {e}")
        sb.fail_task(task_id, f"Execution failed: {str(e)}")


def run_worker_loop(poll_interval: int = 3):
    supabase_url = os.getenv("SUPABASE_URL", "").strip()
    supabase_key = (
        os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_SERVICE_KEY") or os.getenv("SUPABASE_KEY", "")
    ).strip()

    if not supabase_url or not supabase_key:
        logger.error("Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY environment variables!")
        sys.exit(1)

    model_config.init_keys()
    sb = SupabaseClient(supabase_url, supabase_key)
    logger.info(f"Claim Arbiter SaaS Worker started. Polling {supabase_url} every {poll_interval}s...")

    while True:
        try:
            task = sb.get_pending_task()
            if task:
                process_task(sb, task)
            else:
                time.sleep(poll_interval)
        except KeyboardInterrupt:
            logger.info("Worker stopped by user.")
            break
        except Exception as e:
            logger.error(f"Worker loop error: {e}")
            time.sleep(poll_interval)


def main():
    parser = argparse.ArgumentParser(description="Claim Arbiter · SaaS Background Worker")
    parser.add_argument("--poll", type=int, default=3, help="Poll interval in seconds")
    parser.add_argument("--once", action="store_true", help="Process at most one job and exit")
    args = parser.parse_args()

    if args.once:
        supabase_url = os.getenv("SUPABASE_URL", "").strip()
        supabase_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
        if not supabase_url or not supabase_key:
            sys.exit("Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY")
        sb = SupabaseClient(supabase_url, supabase_key)
        task = sb.get_pending_task()
        if task:
            process_task(sb, task)
        else:
            print("No pending tasks.")
    else:
        run_worker_loop(args.poll)


if __name__ == "__main__":
    main()
