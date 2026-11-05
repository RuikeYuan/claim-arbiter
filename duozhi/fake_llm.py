"""
离线假模型：不调用任何接口，按启发式返回结构正确的 JSON，仅用于验证流水线管道与输出格式。
（结果质量没有意义，不能用于评估方法效果。）
"""

from __future__ import annotations

import os
import re
from collections import Counter

from duozhi.corpus import tokenize


class FakeLLM:
    def __init__(self):
        self.usage = {"calls": 0, "cached": 0, "prompt_tokens": 0, "completion_tokens": 0, "fake": True}

    def json(self, task, system, user, **_):
        self.usage["calls"] += 1
        return getattr(self, f"_{task}")(system, user)

    def _parse(self, system, user):
        qs = []
        for qid, text in re.findall(r"^(q_\d+): (.+)$", user, re.M):
            parts = [p for p in re.split("还是|，", text.strip("？?")) if len(p) > 3][:3]
            if len(parts) < 2:
                parts = [text + "（属实）", text + "（不属实或无证据）"]
            qs.append(
                {
                    "question_id": qid,
                    "qtype": "数值口径",
                    "claims": [{"claim_id": chr(65 + i), "text": p} for i, p in enumerate(parts)],
                    "dims": ["时点"],
                }
            )
        return {"questions": qs}

    def _screen(self, system, user):
        head, body = user.split("===段落===", 1)
        qs = {m.group(1): set(tokenize(m.group(2))) for m in re.finditer(r"^Q (q_\d+): (.+)$", head, re.M)}
        hits = []
        for pid, text in re.findall(r"【([^】]+)】[^\n]*\n(.*?)(?=\n\n【|\Z)", body, re.S):
            toks = Counter(tokenize(text))
            for qid, qt in qs.items():
                ov = sum(1 for t in qt if t in toks)
                if qt and ov / len(qt) >= 0.5:
                    hits.append(
                        {
                            "para_id": pid,
                            "question_id": qid,
                            "strength": "full" if ov / len(qt) >= 0.8 else "partial",
                            "why": "fake",
                        }
                    )
        return {"hits": hits}

    def _extract(self, system, user):
        facts = []
        cids = re.findall(r"^\s+说法 (\w+): ", user, re.M) or ["A"]
        for i, (pid, meta, text) in enumerate(re.findall(r"【([^】]+)】\(([^)]*)\)\n(.*?)(?=\n\n【|\Z)", user, re.S)):
            date = re.search(r"\d{4}-\d{2}-\d{2}", meta)
            facts.append(
                {
                    "para_id": pid,
                    "links": [{"claim_id": cids[i % len(cids)], "relation": "asserts", "strength": "full"}],
                    "fact_des": text[:60],
                    "argument": {
                        "时间": date.group(0) if date else "",
                        "主体": "",
                        "地点": "",
                        "内容": text[:40],
                        "影响": "",
                        "数值口径": "",
                    },
                    "entities": list(dict.fromkeys(tokenize(text)))[:5],
                    "source_level": "主流媒体",
                    "reported_via": "",
                }
            )
        return {"facts": facts}

    def _advocate(self, system, user):
        cid = re.search(r"说法【(\w+)】", system).group(1)
        ev = re.findall(r"【([^】]+)】时间", user)[:2]
        return {
            "claim_id": cid,
            "case": "fake",
            "key_evidence": ev,
            "valid_under": "",
            "weaknesses": "",
            "self_assessment": "moderate",
        }

    def _claims(self, user):
        return re.findall(r"^\s+(\w): ", user.split("===证据===")[0], re.M)

    def _checker(self, system, user):
        cs = self._claims(user)
        return {
            "groups": [{"group_id": "G1", "caliber": "fake", "claims": cs, "is_real_conflict": True, "note": ""}],
            "timeliness": [],
            "source_issues": [],
            "overreach": [],
        }

    def _single(self, system, user):
        return self._arbiter(system, user)

    def _reviewer(self, system, user):
        # DUOZHI_FAKE_RISK=1：首次审校报一条中风险的"选边无据"，用于离线测试结论校准路径（校准后的复审不再报）
        if os.getenv("DUOZHI_FAKE_RISK") == "1" and "fake 校准" not in user:
            return {"risks": [{"code": "R1", "severity": "medium", "why": "fake"}]}
        return {"risks": []}

    def _calibrator(self, system, user):
        return {"conclusion": "公开信息层面不可判定（fake 校准）", "changes": ["fake"], "parallel_groups": []}

    def _ranker(self, system, user):
        return {"support": [], "conflict": [], "why": "fake"}

    def _selector(self, system, user):
        pids = re.findall(r"【([^】]+)】", user.split("===候选证据===")[-1])
        labs = ["support", "conflict", "none", "both", "unknown-label"]
        return {
            "items": [
                {"para_id": p, "label": labs[i % 3], "weight": "core", "resolution_type": "Credibility", "why": "fake"}
                for i, p in enumerate(pids)
            ]
        }

    def _arbiter(self, system, user):
        cs = self._claims(user)
        return {
            "decisions": [
                {
                    "group_id": "G1",
                    "adopted": cs[:1],
                    "rejected": [
                        {"claim_id": c, "resolution_type": "Credibility", "why_rejected": "fake"} for c in cs[1:]
                    ],
                    "parallel": [],
                    "why_adopted": "fake",
                    "intermediate_conclusion": "fake",
                    "minority_opinion": "fake",
                    "reopen_if": "fake",
                }
            ],
            "conclusion": "离线假模型生成的占位结论 99999",
            "depends_on": ["G1"],
            "causal": [],
            "supporting_evidence": re.findall(r"【([^】]+)】时间", user)[:3],
            "conflicting_evidence": [
                {"para_id": p, "resolution_type": "Credibility", "why": "fake"}
                for p in re.findall(r"【([^】]+)】时间", user)[3:5]
            ],
        }

    def _rewrite(self, system, user):
        return {"conclusion": "离线假模型生成的占位结论"}
