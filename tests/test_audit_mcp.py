"""防篡改审计链、MCP 服务器与第三方智能体接入的离线测试（不需要 API Key）

运行：python -m unittest discover tests
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = sorted((ROOT / "data").glob("样例集*"))


def smallest_topic():
    return min(
        (p for p in SAMPLES[0].iterdir() if (p / "raw_documents.json").exists()),
        key=lambda p: (p / "raw_documents.json").stat().st_size,
    )


class AuditChainTest(unittest.TestCase):
    def make(self, tmp, key=None):
        from duozhi.audit import AuditLog

        d = Path(tmp)
        (d / "a.json").write_text('{"x": 1}', encoding="utf-8")
        log = AuditLog(key=key or "")
        log.append("run_start", topic="t")
        log.llm_call("ARBITER", "arbiter", "m", "sys", "user", {"conclusion": "c"})
        log.seal(d, ["a.json"])
        return d

    def test_intact_chain_passes(self):
        from duozhi.audit import verify

        with tempfile.TemporaryDirectory() as tmp:
            ok, problems, s = verify(self.make(tmp), key="")
            self.assertTrue(ok, problems)
            self.assertEqual(s["records"], 3)

    def test_edited_record_detected(self):
        from duozhi.audit import verify

        with tempfile.TemporaryDirectory() as tmp:
            d = self.make(tmp)
            lines = (d / "audit.jsonl").read_text(encoding="utf-8").splitlines()
            r = json.loads(lines[1])
            r["output_sha256"] = "0" * 64
            lines[1] = json.dumps(r, ensure_ascii=False)
            (d / "audit.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
            ok, problems, _ = verify(d, key="")
            self.assertFalse(ok)
            self.assertTrue(any("第 1 条" in p for p in problems), problems)

    def test_deleted_record_and_edited_output_detected(self):
        from duozhi.audit import verify

        with tempfile.TemporaryDirectory() as tmp:
            d = self.make(tmp)
            lines = (d / "audit.jsonl").read_text(encoding="utf-8").splitlines()
            (d / "audit.jsonl").write_text("\n".join([lines[0], lines[2]]) + "\n", encoding="utf-8")
            (d / "a.json").write_text('{"x": 2}', encoding="utf-8")
            ok, problems, _ = verify(d, key="")
            self.assertFalse(ok)
            self.assertTrue(any("序号" in p for p in problems), problems)
            self.assertTrue(any("a.json 在运行结束后被修改" in p for p in problems), problems)

    def test_hmac_needs_key(self):
        from duozhi.audit import verify

        with tempfile.TemporaryDirectory() as tmp:
            d = self.make(tmp, key="secret")
            self.assertTrue(verify(d, key="secret")[0])
            self.assertFalse(verify(d, key="wrong")[0])


class McpTest(unittest.TestCase):
    def test_demo_agent_over_stdio(self):
        from duozhi.mcp import StdioClient

        inp = {
            "question_id": "q_001",
            "claims": [{"claim_id": "A", "text": "a"}, {"claim_id": "B", "text": "b"}],
            "evidence": [
                {
                    "para_id": "d1#p1",
                    "cluster": 1,
                    "source_level": "官方表态",
                    "links": [{"claim_id": "A", "relation": "asserts"}],
                },
                {
                    "para_id": "d2#p1",
                    "cluster": 2,
                    "source_level": "主流媒体",
                    "links": [{"claim_id": "A", "relation": "asserts"}],
                },
            ],
        }
        with StdioClient([sys.executable, str(ROOT / "tools" / "demo_agent_mcp.py")], timeout=30) as c:
            self.assertEqual([t["name"] for t in c.list_tools()], ["review_claims"])
            out = c.call("review_claims", {"input": inp})
        stance = {o["claim_id"]: o["stance"] for o in out["opinions"]}
        self.assertEqual(stance, {"A": "support", "B": "uncertain"})

    def test_server_lists_tools_and_reports_errors(self):
        from duozhi.mcp import StdioClient

        with StdioClient(
            [sys.executable, "-m", "duozhi.mcp_server", "--data", str(ROOT / "data")], timeout=60, cwd=ROOT
        ) as c:
            names = {t["name"] for t in c.list_tools()}
            self.assertTrue({"list_topics", "run_topic", "trace_conclusion", "verify_audit"} <= names)
            if SAMPLES:
                self.assertTrue(c.call("list_topics", {})["topics"])
            with self.assertRaises(RuntimeError):
                c.call("get_conclusions", {"topic": "不存在的专题"})


@unittest.skipUnless(SAMPLES, "缺少 data/样例集*")
class PipelineIntegrationTest(unittest.TestCase):
    def test_external_agent_and_audit_in_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "agents.json"
            cfg.write_text(
                json.dumps(
                    {
                        "agents": [
                            {
                                "id": "source-auditor",
                                "name": "来源独立性审计员",
                                "command": ["python", str(ROOT / "tools" / "demo_agent_mcp.py")],
                                "tool": "review_claims",
                            },
                            {"id": "broken", "name": "坏掉的智能体", "command": ["python", "-c", "pass"], "timeout": 5},
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            os.environ.update(DUOZHI_LLM_FAKE="1", DUOZHI_CACHE_DIR=str(Path(tmp) / "cache"), DUOZHI_AGENTS=str(cfg))
            try:
                from duozhi import package
                from duozhi.audit import verify
                from duozhi.pipeline import TopicRun, load_questions

                topic = smallest_topic()
                out = Path(tmp) / topic.name
                TopicRun(topic, load_questions(topic, None)).run(out)
            finally:
                os.environ.pop("DUOZHI_AGENTS")
            trace = json.loads((out / "trace.json").read_text(encoding="utf-8"))
            ext = next(iter(trace["deliberation"].values()))["external"]
            self.assertEqual([e["ok"] for e in ext], [True, False])  # 坏掉的智能体不影响研判
            ok, problems, s = verify(out, key="")
            self.assertTrue(ok, problems)
            recs = [json.loads(x) for x in (out / "audit.jsonl").read_text(encoding="utf-8").splitlines()]
            kinds = {r["kind"] for r in recs}
            self.assertTrue({"run_start", "agent_call", "external_agent", "seal"} <= kinds)
            concl = json.loads((out / "conclusions.json").read_text(encoding="utf-8"))
            self.assertTrue(all("para_id" in f for q in concl for f in q["supporting_facts"]))
            self.assertEqual(package.check_topic(topic, out)[0], [])


if __name__ == "__main__":
    unittest.main()
