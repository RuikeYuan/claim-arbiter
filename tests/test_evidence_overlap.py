import unittest
from unittest.mock import patch

from duozhi.pipeline import TopicRun, vote_arbiters


class EvidenceOverlapTest(unittest.TestCase):
    def test_vote_preserves_evidence_selected_for_both_sides(self):
        samples = [
            {
                "supporting_evidence": ["doc_001#p1"],
                "conflicting_evidence": [{"para_id": "doc_001#p1", "resolution_type": "Credibility"}],
            },
            {
                "supporting_evidence": ["doc_001#p1"],
                "conflicting_evidence": [{"para_id": "doc_001#p1", "resolution_type": "Credibility"}],
            },
        ]

        result = vote_arbiters(samples)

        self.assertEqual(result["supporting_evidence"], ["doc_001#p1"])
        self.assertEqual(result["conflicting_evidence"][0]["para_id"], "doc_001#p1")

    def test_assemble_preserves_evidence_selected_for_both_sides(self):
        run = TopicRun.__new__(TopicRun)
        run.evidence = {
            "q_001": [
                {
                    "fact_id": "fact_001",
                    "doc_id": "doc_001",
                    "para_id": "doc_001#p1",
                    "quote": "报道了官方数字，也转述另一未经证实的数字。",
                    "fact_des": "同段包含采信口径和未证实口径",
                    "strength": "full",
                    "confidence": {"score": 0.9},
                    "links": [],
                }
            ]
        }
        question = {"question_id": "q_001", "question": "两种口径如何判断？", "claims": []}
        deliberation = {
            "arbiter": {
                "conclusion": "两种口径并存。",
                "decisions": [],
                "supporting_evidence": ["doc_001#p1"],
                "conflicting_evidence": [
                    {"para_id": "doc_001#p1", "resolution_type": "Credibility", "why": "另一口径未证实"}
                ],
                "selector_items": [{"para_id": "doc_001#p1", "directness": "direct"}],
                "causal": [],
            }
        }

        with patch("duozhi.pipeline.claim_confidence", return_value={"score": 0.9, "tier": "高"}):
            result = run.assemble(question, deliberation)["conclusion"]

        self.assertEqual([fact["para_id"] for fact in result["supporting_facts"]], ["doc_001#p1"])
        self.assertEqual([fact["para_id"] for fact in result["conflicting_facts"]], ["doc_001#p1"])

    def test_norm_arg_normalizes_date(self):
        from duozhi.pipeline import _norm_arg

        arg2 = _norm_arg({"时间": "9月1日"}, "2026-09-10 12:00", "9月1日，刘翔递交了自愿选择自主择业申请表。")
        self.assertEqual(arg2["时间"], "2026-09-01")

    def test_assemble_fills_resolution_and_fallback_causal(self):
        run = TopicRun.__new__(TopicRun)
        run.evidence = {
            "q_001": [
                {
                    "fact_id": "fact_001",
                    "doc_id": "doc_001",
                    "para_id": "doc_001#p1",
                    "quote": "双方各自发表声明，无第三方核查。",
                    "fact_des": "双方单方声明对立",
                    "source_level": "官方表态",
                    "cluster": "S1",
                    "strength": "full",
                    "confidence": {"score": 0.85, "tier": "高"},
                    "links": [{"claim_id": "A", "relation": "asserts"}, {"claim_id": "B", "relation": "asserts"}],
                }
            ]
        }
        question = {
            "question_id": "q_001",
            "question": "谁先开火？",
            "claims": [{"claim_id": "A", "text": "泰方先开火"}, {"claim_id": "B", "text": "柬方先开火"}],
        }
        deliberation = {
            "arbiter": {
                "conclusion": "公开信息层面不可判定。",
                "decisions": [
                    {
                        "group_id": "G1",
                        "adopted": [],
                        "rejected": [],
                        "parallel": ["A", "B"],
                        "why_adopted": "双方均只有单方声明，缺乏第三方记录",
                        "intermediate_conclusion": "不可判定",
                        "minority_opinion": "",
                        "reopen_if": "",
                    }
                ],
                "supporting_evidence": ["doc_001#p1"],
                "conflicting_evidence": [],
                "selector_items": [{"para_id": "doc_001#p1", "directness": "direct"}],
                "causal": [],
            }
        }

        out = run.assemble(question, deliberation)
        self.assertEqual(len(out["resolution"]), 1)
        res = out["resolution"][0]
        self.assertEqual(res["resolution_type"], "Credibility")
        self.assertTrue(len(res["minority_opinion"]) > 0)
        self.assertTrue(len(res["reopen_if"]) > 0)
        self.assertEqual(len(out["causal"]), 1)
        self.assertEqual(out["causal"][0]["type"], "仅相关")
        self.assertEqual(out["confidence"]["evidence"][0]["source_level"], "官方表态")


if __name__ == "__main__":
    unittest.main()
