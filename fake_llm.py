"""
离线假模型：不调用任何接口，按启发式返回结构正确的 JSON，仅用于验证流水线管道与输出格式。
（结果质量没有意义，不能用于评估方法效果。）
"""
from __future__ import annotations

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
            qs.append({"question_id": qid, "qtype": "数值口径",
                       "claims": [{"claim_id": chr(65 + i), "text": p} for i, p in enumerate(parts)],
                       "dims": ["时点"]})
        return {"questions": qs}

    def _screen(self, system, user):
        head, body = user.split("===段落===", 1)
        claims = {}
        cur_q = None
        for line in head.splitlines():
            m = re.match(r"Q (q_\d+):", line)
            if m:
                cur_q = m.group(1)
            m = re.match(r"\s+说法 (\w+): (.+)", line)
            if m and cur_q:
                claims[(cur_q, m.group(1))] = set(tokenize(m.group(2)))
        hits = []
        for pid, text in re.findall(r"【([^】]+)】[^\n]*\n(.*?)(?=\n\n【|\Z)", body, re.S):
            toks = Counter(tokenize(text))
            for (qid, cid), ct in claims.items():
                ov = sum(1 for t in ct if t in toks)
                if ct and ov / len(ct) >= 0.6:
                    hits.append({"para_id": pid, "question_id": qid, "claim_id": cid, "relation": "asserts",
                                 "strength": "full" if ov == len(ct) else "partial", "why": "fake"})
        return {"hits": hits}

    def _extract(self, system, user):
        facts = []
        for pid, meta, text in re.findall(r"【([^】]+)】\(([^)]*)\)\n(.*?)(?=\n\n【|\Z)", user, re.S):
            date = re.search(r"\d{4}-\d{2}-\d{2}", meta)
            facts.append({"para_id": pid, "fact_des": text[:60],
                          "argument": {"时间": date.group(0) if date else "", "主体": "", "地点": "",
                                       "内容": text[:40], "影响": "", "数值口径": ""},
                          "entities": list(dict.fromkeys(tokenize(text)))[:5],
                          "source_level": "主流媒体", "reported_via": ""})
        return {"facts": facts}

    def _advocate(self, system, user):
        cid = re.search(r"说法【(\w+)】", system).group(1)
        ev = re.findall(r"【([^】]+)】时间", user)[:2]
        return {"claim_id": cid, "case": "fake", "key_evidence": ev, "valid_under": "",
                "weaknesses": "", "self_assessment": "moderate"}

    def _claims(self, user):
        return re.findall(r"^\s+(\w): ", user.split("===证据===")[0], re.M)

    def _checker(self, system, user):
        cs = self._claims(user)
        return {"groups": [{"group_id": "G1", "caliber": "fake", "claims": cs, "is_real_conflict": True, "note": ""}],
                "timeliness": [], "source_issues": [], "overreach": []}

    def _arbiter(self, system, user):
        cs = self._claims(user)
        return {"decisions": [{"group_id": "G1", "adopted": cs[:1],
                               "rejected": [{"claim_id": c, "resolution_type": "Credibility", "why_rejected": "fake"}
                                            for c in cs[1:]],
                               "parallel": [], "why_adopted": "fake", "intermediate_conclusion": "fake",
                               "minority_opinion": "fake", "reopen_if": "fake"}],
                "conclusion": "离线假模型生成的占位结论 99999", "depends_on": ["G1"], "causal": []}

    def _rewrite(self, system, user):
        return {"conclusion": "离线假模型生成的占位结论"}
