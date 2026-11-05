"""
多智能体可信研判流水线（单个专题）

问题解析 → 段落初筛(按说法判定) → 结构化抽取 → 同源聚类
  → 辩护人(每个说法一个) → 核查员 → 仲裁者 → 数字回查
  → 说法映射为支撑/冲突 → 置信度 / 冲突消解 / 因果 / 推理图
配置了第三方智能体（agents.json）时，仲裁前征询其意见；全过程写入哈希链审计日志 audit.jsonl。

用法：
  python -m duozhi.pipeline <专题目录> <输出目录> [--questions questions.json] [--screen all|topk]
专题目录需含 raw_documents.json；问题取自 --questions，缺省时依次找专题目录下的 questions.json 等问题清单，
都没有时取 conclusions.json 中的 question 字段（样例集自测用）。问题清单格式兼容见 parse_questions。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Tuple
from urllib.parse import urlparse

from loguru import logger

from duozhi import agents as A
from duozhi import prompts as P
from duozhi.audit import AuditedLLM, AuditLog, canonical, sha256
from duozhi.corpus import TopicCorpus
from duozhi.deterministic import (
    LEVEL_WEIGHT,
    chain_coverage,
    claim_confidence,
    claim_confidence_v2,
    conf_v2_enabled,
    evidence_confidence,
    normalize_dates,
    same_source_clusters,
    unresolved_groups,
    unsupported_numbers,
)
from duozhi.llm import OutputTruncated, get_llm, pmap

SCREEN_BATCH_CHARS = int(os.getenv("DUOZHI_SCREEN_BATCH_CHARS", "12000"))
SCREEN_PARA_MAX = 1500  # 初筛时单段展示上限（quote 仍取整段原文）
EVID_SHOW_MAX = 400  # 智能体阅读证据时的原文展示上限


# 只校验"问人数"的题：题目里出现"人数/多少人"或并列的多个数字。"伤亡""遇难"等词在问口径、问定性的题里也常见，
# 不能据此触发；问金额性质的题（如"这笔钱是买断费还是补偿金"）正确的冲突证据也常不写数额，所以不校验金额
_Q_COUNT = re.compile(r"人数|多少人|几人|\d+\s*人|\d+\s*[、，,]\s*\d+")
_P_COUNT = re.compile(
    # 汉字数字后不认"名"：报道里"一名飞行员""两名机长"很常见，并不是在报人数
    r"\d+\s*(?:余|多)?\s*(?:人|名|具)|[一二两三四五六七八九十百千]+\s*(?:余|多)?\s*(?:人|具)"
    r"|\d+\s*(?:people|dead|killed|deaths|victims|passengers)|all but one",
    re.I,
)


def arbiter_prompt() -> str:
    """仲裁者提示词：默认加入子问题逐项判定规则（v26：结论一致率 83.3%→86.1%，语义匹配分 4.2→5.8）；DUOZHI_ARBITER_SUBQ=0 关闭"""
    if os.getenv("DUOZHI_ARBITER_SUBQ", "1") == "1":
        return P.ARBITER.replace("挑选证据规则（", P.ARBITER_SUBQ + "\n\n挑选证据规则（", 1)
    return P.ARBITER


def fact_gate(question: str):
    """问人数的题：返回段落必须匹配的数字模式；其他题返回 None（不校验）"""
    return _P_COUNT if _Q_COUNT.search(question) else None


def _fmt_questions(parsed: List[Dict]) -> str:
    lines = []
    for q in parsed:
        lines.append(f"Q {q['question_id']}: {q['question']}")
        for c in q["claims"]:
            lines.append(f"  说法 {c['claim_id']}: {c['text']}")
    return "\n".join(lines)


def _norm_decisions(decisions) -> List[Dict]:
    """仲裁输出容错：adopted/parallel 统一为说法编号列表，rejected 统一为对象列表"""
    cid = lambda x: x.get("claim_id") or x.get("id") if isinstance(x, dict) else x  # noqa: E731
    out = []
    for d in decisions if isinstance(decisions, list) else []:
        if not isinstance(d, dict):
            continue
        d = dict(d)
        for k in ("adopted", "parallel"):
            v = d.get(k) or []
            d[k] = [c for c in (cid(x) for x in (v if isinstance(v, list) else [v])) if isinstance(c, str)]
        rj = d.get("rejected") or []
        kept = []
        for r in rj if isinstance(rj, list) else [rj]:
            r = dict(r) if isinstance(r, dict) else {"claim_id": r}
            c = r.get("claim_id")
            if isinstance(c, list):  # 模型偶尔把 claim_id 写成列表
                c = next((x for x in c if isinstance(x, str) and x.strip()), None)
            if isinstance(c, str) and c.strip():
                r["claim_id"] = c.strip()
                kept.append(r)
        d["rejected"] = kept
        out.append(d)
    return out


def _norm_arg(arg, publish_time: str, quote: str = "") -> Dict:
    """argument 字段规范化：时间统一为 YYYY-MM-DD，地点与时间做原文可查校验，字段值统一为字符串"""
    arg = dict(arg) if isinstance(arg, dict) else {}
    for k, v in list(arg.items()):
        arg[k] = "；".join(map(str, v)) if isinstance(v, list) else ("" if v is None else str(v))
    if arg.get("时间"):
        arg["时间"] = _verify_time_in_quote(_single_time(normalize_dates(arg["时间"], publish_time or "")), quote, publish_time or "")
    if arg.get("地点"):
        arg["地点"] = _verify_loc_in_quote(arg["地点"], quote)
    if arg.get("主体"):
        name, _ch = _split_subject(arg["主体"])
        if name:
            arg["主体"] = _norm_subject(name)
    return arg


# 评分标准 2.2.2 的字段口径：主体只填主体（转述/发布渠道不算主体）、时间只填一个时点、实体去掉数量与时刻噪声
_ORG_ALIAS = {
    "中科院": "中国科学院",
    "国家卫健委": "国家卫生健康委员会",
    "卫健委": "卫生健康委员会",
    "东盟观察团": "东盟观察员小组",
}
_SRC_NOTE_KEYWORDS = ("转述", "报道", "据", "记者", "新闻", "日报", "新华社", "援引", "转自", "整理", "转载")
_PAREN_TAIL = re.compile(r"^(?P<name>[^（()）]{1,80}?)\s*[（(]\s*(?P<note>[^（()）]{1,80}?)\s*[)）]\s*$")
_ENTITY_NOISE = re.compile(
    r"^(?:海拔|约|近|超|达|共|计)?\s*\d+(?:\.\d+)?\s*(?:余|多)?\s*"
    r"(?:时|分|秒|米|千米|公里|平方米|平方公里|%|％|次|条|座|栋|处|家|个|名|人|具|架|辆)(?:/[秒分时]|[\u4e00-\u9fa5]{0,3})$"
)
_DATE_IN_QUOTE = re.compile(
    r"(\d+\s*[年月日号]|今[天日年]|昨[天日]|前[天日]|当[天日]|次日|翌日|\b(?:19|20)\d{2}\b|"
    r"Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)",
    re.I,
)
_HALLUC_SUBREGION = ("古吉拉特邦", "古杰拉特邦", "日喀则市吉隆县")


def _verify_time_in_quote(norm_t: str, quote: str, publish_time: str = "") -> str:
    """若 quote 原文无任何日期/时间词且无发布时间，则清空臆测年份；若段首明确写了报道日期（如 YYYY年M月D日消息），优先对齐"""
    if not norm_t or not quote:
        return norm_t
    m_lead = re.match(r"^\s*[|｜]?\s*(20\d{2})年(\d{1,2})月(\d{1,2})日(?:消息|电|讯|报道|，)", quote)
    if m_lead:
        y, mo, d = int(m_lead.group(1)), int(m_lead.group(2)), int(m_lead.group(3))
        return f"{y:04d}-{mo:02d}-{d:02d}"
    if not _DATE_IN_QUOTE.search(quote) and not (publish_time or "").strip():
        return ""
    return norm_t


def _verify_loc_in_quote(loc: str, quote: str) -> str:
    """剔除模型脑补但原文未出现的中间行政区（如原文只有'印度艾哈迈达巴德'却脑补'古吉拉特邦'），并过滤把机构名当成地点的情况"""
    if not loc or not quote:
        return loc
    cleaned = loc
    for sub_reg in _HALLUC_SUBREGION:
        if sub_reg in cleaned and sub_reg not in quote:
            cleaned = cleaned.replace(sub_reg, "")
    if cleaned.endswith(("体育局", "体育系统", "委员会", "办公室", "研究院")) and cleaned in quote:
        for city in ("上海", "北京", "西藏", "吉隆", "日喀则"):
            if cleaned.startswith(city):
                return city
    return cleaned.strip("；;、，, ")


def _split_subject(raw: str) -> tuple[str, str]:
    """「主体（XX转述）」→ (主体, 转述渠道)；若为「网站（转述XX）」则不剥离括号"""
    txt = (raw or "").strip()
    m = _PAREN_TAIL.match(txt)
    if m:
        note = m.group("note").strip()
        if not note.startswith(("转述", "引述", "援引")) and any(k in note for k in _SRC_NOTE_KEYWORDS):
            return m.group("name").strip(), note
    return txt, ""


def _norm_subject(txt: str) -> str:
    for short, full in _ORG_ALIAS.items():
        if txt.startswith(short) and not txt.startswith(full):
            return full + txt[len(short) :]
    return txt


def _single_time(txt: str) -> str:
    parts = [x.strip() for x in re.split(r"[；;、，,]", txt or "") if x.strip()]
    return parts[0] if parts else ""


def _clean_entities(items, quote: str = "") -> List[str]:
    """实体清洗：去噪、简称转全称，并只保留能在原文（quote）里找到的实体。"""
    out = []
    q = (quote or "").replace("\u2011", "-").replace("\u2010", "-")
    ql = q.lower()
    for x in items or []:
        s = str(x).strip().replace("\u2011", "-").replace("\u2010", "-")
        if not s or _ENTITY_NOISE.search(s):
            continue
        s = _norm_subject(s).strip()
        if not s:
            continue
        if q and s not in q and s.lower() not in ql:
            base = re.sub(r"[（(].*?[)）]", "", s).strip()
            if not base or (base not in q and base.lower() not in ql):
                continue
            s = base
        out.append(s)
    return list(dict.fromkeys(out))


def _fmt_para(p, limit: int, with_src: bool = False) -> str:
    t = p.text if len(p.text) <= limit else p.text[:limit] + "……(截断)"
    src = ""
    if with_src and p.url:
        src = " | 来源网站 " + urlparse(p.url).netloc.removeprefix("www.")
    return f"【{p.para_id}】({p.publish_time[:16]} | {p.title[:40]}{src})\n{t}"


def _as_dict(x) -> Dict:
    if isinstance(x, dict):
        return x
    if isinstance(x, list) and x and isinstance(x[0], dict):
        return x[0]
    return {}


def vote_arbiters(samples: List[Dict]) -> Dict:
    """多次仲裁结果投票：支撑/冲突证据保留过半数样本选中的段落；结论、裁决取证据选择与投票结果最接近的那一次"""
    samples = [_as_dict(s) for s in samples]
    if len(samples) == 1:
        return samples[0]
    need = len(samples) // 2 + 1
    sup_cnt, conf_cnt, conf_first = Counter(), Counter(), {}
    for s in samples:
        for pid in dict.fromkeys(p for p in s.get("supporting_evidence") or [] if isinstance(p, str)):
            sup_cnt[pid] += 1
        for c in s.get("conflicting_evidence") or []:
            if isinstance(c, dict) and c.get("para_id") and c["para_id"] not in conf_first:
                conf_first[c["para_id"]] = c
        for pid in {c.get("para_id") for c in s.get("conflicting_evidence") or [] if isinstance(c, dict)} - {None}:
            conf_cnt[pid] += 1
    sup = [p for p, k in sup_cnt.items() if k >= need]
    conf = [p for p, k in conf_cnt.items() if k >= need]

    def jac(a, b):
        a, b = set(a), set(b)
        return len(a & b) / len(a | b) if a | b else 1.0

    def agree(s):
        ss = [p for p in s.get("supporting_evidence") or [] if isinstance(p, str)]
        cc = [c.get("para_id") for c in s.get("conflicting_evidence") or [] if isinstance(c, dict)]
        return jac(ss, sup) + jac(cc, conf)

    best = dict(max(samples, key=agree))
    if sup or conf:
        best["supporting_evidence"] = sup
        best["conflicting_evidence"] = [conf_first[p] for p in conf]
    best["votes"] = {
        "n": len(samples),
        "support": dict(sup_cnt),
        "conflict": dict(conf_cnt),
        "conclusions": [s.get("conclusion", "") for s in samples],
    }
    return best


class TopicRun:
    def __init__(self, topic_dir: Path, questions: List[Dict], screen_mode: str = "all"):
        self.topic_dir = topic_dir
        self.corpus = TopicCorpus.load(topic_dir)
        self.questions = questions
        self.screen_mode = screen_mode
        self.audit = AuditLog()
        self.agents = A.load_agents()
        # 每个角色可配置不同模型（见 llm.get_llm），未单独配置的角色共用默认模型；每次调用都记入审计链
        self.llms = {
            r: AuditedLLM(get_llm(r), self.audit, r)
            for r in (
                "parse",
                "screen",
                "extract",
                "advocate",
                "checker",
                "arbiter",
                "selector",
                "ranker",
                "reviewer",
                "calibrator",
            )
        }
        # 冲突证据单独用另一个模型挑选（DUOZHI_CONFLICT_SELECTOR_MODEL 等，见 select_evidence）
        if os.getenv("DUOZHI_CONFLICT_SELECTOR_MODEL"):
            self.llms["conflict_selector"] = AuditedLLM(get_llm("conflict_selector"), self.audit, "conflict_selector")
        self.pmap = {p.para_id: p for p in self.corpus.paragraphs}
        self.trace: Dict = {"topic": topic_dir.name}

    # 1. 问题解析
    def parse(self):
        user = f"专题：{self.corpus.name}\n" + "\n".join(f"{q['question_id']}: {q['question']}" for q in self.questions)
        out = self.llms["parse"].json("parse", P.PARSE_QUESTION, user)
        qs = out.get("questions", []) if isinstance(out, dict) else out if isinstance(out, list) else []
        by_id = {q["question_id"]: q for q in qs if isinstance(q, dict) and q.get("question_id")}
        self.parsed = []
        for q in self.questions:
            pq = by_id.get(q["question_id"], {})
            claims = pq.get("claims") or [{"claim_id": "A", "text": q["question"]}]
            self.parsed.append({**q, "qtype": pq.get("qtype", ""), "claims": claims, "dims": pq.get("dims", [])})
        self.trace["parse"] = self.parsed

    # 2. 初筛：逐段对"说法"判定
    def screen(self):
        if self.screen_mode == "topk":
            k = int(os.getenv("DUOZHI_SCREEN_TOPK", "200"))
            keep = set()
            for q in self.parsed:
                qs = [q["question"]] + [c["text"] for c in q["claims"]]
                keep |= {h.para.para_id for h in self.corpus.search_multi(qs, k, k)}
            paras = [p for p in self.corpus.paragraphs if p.para_id in keep]
        else:
            paras = self.corpus.paragraphs
        batches, cur, size = [], [], 0
        for p in paras:
            block = _fmt_para(p, SCREEN_PARA_MAX)
            if cur and size + len(block) > SCREEN_BATCH_CHARS:
                batches.append(cur)
                cur, size = [], 0
            cur.append(block)
            size += len(block)
        if cur:
            batches.append(cur)
        # 初筛只给问题、不给说法：说法拆分改动时初筛缓存仍可复用
        qtext = "\n".join(f"Q {q['question_id']}: {q['question']}" for q in self.questions)
        logger.info(f"[{self.corpus.name}] 初筛 {len(paras)} 段，{len(batches)} 批")

        def screen_batch(b):
            try:
                return self.llms["screen"].json("screen", P.SCREEN, f"{qtext}\n\n===段落===\n" + "\n\n".join(b))
            except OutputTruncated as e:  # 思考过长把输出占满：拆成两半分别初筛，直到单段
                if len(b) > 1:
                    logger.warning(f"[{self.corpus.name}] 初筛输出被截断，{len(b)} 段拆成两批重做")
                    halves = [screen_batch(b[: len(b) // 2]), screen_batch(b[len(b) // 2 :])]
                    return {"hits": [h for r in halves if isinstance(r, dict) for h in r.get("hits", [])]}
                logger.error(f"[{self.corpus.name}] 初筛失败，跳过 1 段：{str(e)[:120]}")
                self.trace.setdefault("skipped_batches", []).append({"task": "screen", "n": 1})
                return {"hits": []}
            except RuntimeError as e:  # 同上：单批失败跳过
                logger.error(f"[{self.corpus.name}] 初筛失败，跳过一批 {len(b)} 段：{str(e)[:120]}")
                self.trace.setdefault("skipped_batches", []).append({"task": "screen", "n": len(b)})
                return {"hits": []}

        results = pmap(screen_batch, batches)
        valid_q = {q["question_id"] for q in self.parsed}
        self.hits = {}  # (qid, para_id) -> {strength, why}
        for r in results:
            for h in r.get("hits", []) if isinstance(r, dict) else r if isinstance(r, list) else []:
                if not isinstance(h, dict):
                    continue
                qid, pid = h.get("question_id"), h.get("para_id")
                if pid in self.pmap and qid in valid_q:
                    prev = self.hits.get((qid, pid))
                    if not prev or h.get("strength") == "full":
                        self.hits[(qid, pid)] = {"strength": h.get("strength", "partial"), "why": h.get("why", "")}
        n_llm = len(self.hits)
        self._recall_supplement()
        logger.info(
            f"[{self.corpus.name}] 初筛命中 {len(self.hits)} 个(问题,段落)对（大模型 {n_llm}，检索补召回 {len(self.hits) - n_llm}）"
        )
        self._cap_hits()
        self.trace["screen_hits"] = [{"question_id": q, "para_id": p, **v} for (q, p), v in self.hits.items()]

    def _cap_hits(self):
        """初筛收紧（DUOZHI_SCREEN_MAX_PER_Q，默认 150，0 关闭）：大专题单题命中过多时，全部保留 strength=full，
        其余按 1.2×BM25 名次 + 0.8×文档顺序先验 + 0.3×信源可信度 截到上限。
        回测（秦志佩，6 专题）：吉隆候选 -59.7%，标准证据召回 87.3%→84.0%；常规专题每题 55-106 段，不受影响"""
        cap = int(os.getenv("DUOZHI_SCREEN_MAX_PER_Q", "150"))
        if cap <= 0:
            return
        by_q = defaultdict(list)
        for (qid, pid), v in self.hits.items():
            by_q[qid].append((pid, v))
        if all(len(v) <= cap for v in by_q.values()):
            return
        doc_ids = sorted(self.corpus.docs)
        doc_q = {d: i / max(1, len(doc_ids) - 1) for i, d in enumerate(doc_ids)}
        n_paras = max(1, len(self.corpus.paragraphs))
        qtext = {q["question_id"]: q["question"] for q in self.parsed}
        kept = {}
        for qid, plist in by_q.items():
            if len(plist) <= cap:  # 未超上限的题保持原顺序，抽取批次不变，缓存可复用
                kept.update({(qid, pid): v for pid, v in plist})
                continue
            bm_rank = {h.para.para_id: i for i, h in enumerate(self.corpus.search(qtext.get(qid, ""), n_paras))}

            def score(item, bm_rank=bm_rank):
                pid, v = item
                p = self.pmap[pid]
                cred = p.source_credibility if p.source_credibility is not None else 0.5
                return (
                    (10.0 if v.get("strength") == "full" else 0.0)
                    + 1.2 * (1 - bm_rank.get(pid, n_paras) / n_paras)
                    + 0.8 * (1 - doc_q.get(p.doc_id, 1.0))
                    + 0.3 * cred
                )

            kept.update({(qid, pid): v for pid, v in sorted(plist, key=score, reverse=True)[:cap]})
        logger.info(f"[{self.corpus.name}] 初筛收紧（每题上限 {cap}）：{len(self.hits)} → {len(kept)} 个(问题,段落)对")
        self.trace["screen_cap"] = {"cap": cap, "before": len(self.hits), "after": len(kept)}
        self.hits = kept

    def _recall_supplement(self):
        """检索补召回：大模型初筛与关键词/向量检索漏掉的证据重叠很少，取并集可显著提高召回
        （Agnes 实测：大模型 60% → 并 BM25 前 100 为 78%、前 200 为 82%）。补进来的段落由抽取环节再判一次相关性。
        默认关闭：初筛模型强时（DeepSeek 召回约 89%）补进的大多是无关段落，吉隆专题候选由约 250 对涨到 993 对，
        辩护、仲裁、挑选都要读几百条证据，支撑证据精确匹配几乎归零。只在初筛模型召回低（如 agnes-2.5-flash）时打开。
        DUOZHI_SCREEN_BM25_K：每题按 BM25 补前 K 段，默认 0（关闭）
        DUOZHI_SCREEN_DENSE_K：每题按本地向量检索补前 K 段，默认 0（需 requirements-local.txt，见 duozhi/dense.py）"""
        from duozhi.eval.retrieval_recall import sub_queries

        bm25_k = int(os.getenv("DUOZHI_SCREEN_BM25_K", "0"))
        dense_k = int(os.getenv("DUOZHI_SCREEN_DENSE_K", "0"))
        index = None
        if dense_k:
            from duozhi.dense import DenseIndex

            index = DenseIndex(self.corpus)
        for q in self.parsed:
            qs = list(dict.fromkeys(sub_queries(q["question"]) + [c["text"] for c in q["claims"]]))
            found = []
            if bm25_k:
                found += [("bm25", h.para.para_id) for h in self.corpus.search_multi(qs, bm25_k, max(200, 2 * bm25_k))]
            if index is not None:
                found += [("dense", pid) for pid in index.search_multi(qs, dense_k)]
            for src, pid in found:
                if (q["question_id"], pid) not in self.hits:
                    self.hits[(q["question_id"], pid)] = {"strength": "partial", "why": f"检索补召回（{src}）"}

    # 3. 结构化抽取
    def extract(self):
        by_q = defaultdict(list)
        for qid, pid in self.hits:
            by_q[qid].append(pid)
        jobs = []
        for q in self.parsed:
            pids = by_q.get(q["question_id"], [])
            for i in range(0, len(pids), 6):
                jobs.append((q, pids[i : i + 6]))

        def run(job):
            q, pids = job
            try:
                return extract_batch(q, pids)
            except OutputTruncated as e:  # 同初筛：拆成两半重做，直到单段
                if len(pids) > 1:
                    logger.warning(f"[{self.corpus.name}] 抽取输出被截断，{len(pids)} 段拆成两批重做")
                    a, b = run((q, pids[: len(pids) // 2])), run((q, pids[len(pids) // 2 :]))
                    return q["question_id"], a[1] + b[1]
                logger.error(f"[{self.corpus.name}] 抽取失败，跳过 {pids[0]}：{str(e)[:120]}")
                self.trace.setdefault("skipped_batches", []).append({"task": "extract", "paras": pids})
                return q["question_id"], []

        def extract_batch(q, pids):
            claims = "\n".join(f"  说法 {c['claim_id']}: {c['text']}" for c in q["claims"])
            user = f"问题：{q['question']}\n候选说法：\n{claims}\n\n" + "\n\n".join(
                _fmt_para(self.pmap[p], 3000, with_src=True) for p in pids
            )
            try:
                r = self.llms["extract"].json("extract", P.EXTRACT, user)
            except OutputTruncated:
                raise
            except RuntimeError as e:  # 单批重试仍失败（模型持续返回空/坏 JSON）：跳过这一批，不让整个专题中断
                logger.error(f"[{self.corpus.name}] 抽取失败，跳过 {len(pids)} 段（{pids[0]} 起）：{str(e)[:120]}")
                self.trace.setdefault("skipped_batches", []).append({"task": "extract", "paras": pids})
                return q["question_id"], []
            return q["question_id"], (
                r if isinstance(r, list) else r.get("facts", []) if isinstance(r, dict) else []
            )  # 模型偶尔直接输出数组

        valid_c = {q["question_id"]: {c["claim_id"] for c in q["claims"]} for q in self.parsed}
        facts = {}
        for qid, fs in pmap(run, jobs):
            for f in fs:
                if not isinstance(f, dict) or (qid, f.get("para_id")) not in self.hits:
                    continue
                links = [
                    lk
                    for lk in f.get("links") or []
                    if lk.get("claim_id") in valid_c[qid] and lk.get("relation") in ("asserts", "refutes", "context")
                ]
                if links:  # 与任何说法都无关的段落在此丢弃（第二道精度过滤）
                    facts[(qid, f["para_id"])] = f | {"links": links}
        dropped = len(self.hits) - len(facts)
        logger.info(f"[{self.corpus.name}] 抽取后保留 {len(facts)} 个(问题,段落)对，丢弃 {dropped} 个无关段落")
        # 同源聚类（全专题证据段落）
        ev_pids = sorted({pid for (_, pid) in facts})
        clusters = same_source_clusters({pid: self.pmap[pid].text for pid in ev_pids})
        self.evidence = defaultdict(list)  # qid -> [evidence dict]
        n = 0
        for (qid, pid), f in sorted(facts.items()):
            p = self.pmap[pid]
            links = f["links"]
            strength = "full" if any(lk.get("strength") == "full" for lk in links) else "partial"
            n += 1
            self.evidence[qid].append(
                {
                    "fact_id": f"fact_{n:03d}",
                    "doc_id": p.doc_id,
                    "para_id": pid,
                    "quote": p.text,
                    "char_start": p.char_start,
                    "char_end": p.char_end,
                    "fact_des": f.get("fact_des", ""),
                    "argument": _norm_arg(f.get("argument", {}), p.publish_time, p.text),
                    "entities": f.get("entities", []),
                    "source_level": f.get("source_level", ""),
                    "reported_via": f.get("reported_via", ""),
                    "publish_time": p.publish_time,
                    "source_credibility": p.source_credibility,
                    "cluster": clusters[pid],
                    "links": links,
                    "strength": strength,
                    "confidence": evidence_confidence(p.source_credibility, f.get("source_level", ""), strength),
                }
            )

    def usage(self) -> Dict:
        """按角色汇总调用量与 token（同一模型实例被多个角色共用时只计一次）"""
        out = {}
        for role, llm in self.llms.items():
            out[role] = {"model": getattr(llm, "model", "fake"), **llm.usage}
        return out

    def _fmt_evidence(self, qid: str) -> str:
        rows = []
        for e in self.evidence[qid]:
            links = "; ".join(
                f"{lk.get('claim_id', '')}:{lk.get('relation', 'supports')}/{lk.get('strength', 'partial')}"
                for lk in e["links"]
            )
            rows.append(
                f"【{e['para_id']}】时间{e['publish_time'][:16]} 可信度{e['source_credibility']} "
                f"等级{e['source_level']} 同源簇{e['cluster']} 口径{e['argument'].get('数值口径', '')}\n"
                f"  关联说法 {links}\n  事实：{e['fact_des']}\n  原文：{e['quote'][:EVID_SHOW_MAX]}"
            )
        return "\n".join(rows) or "（无证据）"

    # 4. 多智能体研判
    def deliberate(self, q: Dict) -> Dict:
        qid = q["question_id"]
        head = f"问题：{q['question']}\n说法：\n" + "\n".join(f"  {c['claim_id']}: {c['text']}" for c in q["claims"])
        ev = self._fmt_evidence(qid)
        if os.getenv("DUOZHI_MODE") == "single":
            # 单智能体基线：一个智能体一次完成结论与证据挑选，用于和多智能体协同对比
            arbiter = self.llms["arbiter"].json("single", P.SINGLE_AGENT, f"{head}\n\n===证据===\n{ev}")
            return {"advocates": [], "checker": {}, "arbiter": arbiter if isinstance(arbiter, dict) else {}}
        advocates = pmap(
            lambda c: self.llms["advocate"].json(
                "advocate",
                P.ADVOCATE.replace("{claim_id}", c["claim_id"]).replace("{claim_text}", c["text"]),
                f"{head}\n\n===证据===\n{ev}",
            ),
            q["claims"],
        )
        adv_txt = json.dumps(advocates, ensure_ascii=False)
        checker = _as_dict(
            self.llms["checker"].json(
                "checker", P.CHECKER, f"{head}\n\n===证据===\n{ev}\n\n===辩护人论证===\n{adv_txt}"
            )
        )
        arb_user = (
            f"{head}\n\n===证据===\n{ev}\n\n===辩护人论证===\n{adv_txt}\n\n===核查报告===\n"
            f"{json.dumps(checker, ensure_ascii=False)}"
        )
        external = []
        if self.agents:
            payload = A.build_input(self.corpus.name, q, self.evidence[qid], advocates, checker)
            external = A.consult(self.agents, payload, self.audit)
            ext_txt = A.format_for_arbiter(external)
            if ext_txt:
                arb_user += f"\n\n===第三方智能体意见（仅供参考，须按证据原文核验，不能替代证据）===\n{ext_txt}"
        # 仲裁者独立裁决 N 次（DUOZHI_ARBITER_VOTES，默认 1，实验性），证据按多数票保留，结论取与投票结果最一致的一次
        n = max(1, int(os.getenv("DUOZHI_ARBITER_VOTES", "1")))
        samples = pmap(
            lambda i: self.llms["arbiter"].json("arbiter" if i == 0 else f"arbiter-v{i}", arbiter_prompt(), arb_user),
            list(range(n)),
            workers=n,
        )
        arbiter = vote_arbiters(samples)
        # 数字回查：结论中的数字必须出自证据原文
        texts = [e["quote"] for e in self.evidence[qid]]
        bad = unsupported_numbers(arbiter.get("conclusion", ""), texts, q["question"])
        if bad:
            logger.warning(f"[{qid}] 结论含原文不存在的数字 {bad}，要求重写")
            fix = _as_dict(
                self.llms["arbiter"].json(
                    "rewrite",
                    P.REWRITE_NUMBERS.replace("{bad}", "、".join(bad)),
                    f"原结论：{arbiter.get('conclusion', '')}\n\n===证据===\n{ev}",
                )
            )
            arbiter["conclusion_before_number_check"] = arbiter.get("conclusion", "")
            arbiter["conclusion"] = fix.get("conclusion", arbiter["conclusion"])
            arbiter["number_check"] = {
                "unsupported": bad,
                "after_rewrite": unsupported_numbers(arbiter["conclusion"], texts, q["question"]),
            }
        if os.getenv("DUOZHI_SELECTOR", "1") != "0":
            self.select_evidence(q, head, arbiter)
        arbiter["review"] = _as_dict(self.review(q, head, arbiter))
        if os.getenv("DUOZHI_CALIBRATE", "1") != "0":
            self.calibrate(q, head, ev, arbiter)
        return {"advocates": advocates, "checker": checker, "external": external, "arbiter": arbiter}

    # 审校员指出这些风险（中、高）时，由结论校准员改写越界的断言：在不可判定的子问题上选边是结论"部分一致"的主要原因
    CALIBRATE_RISKS = ("R1", "R2", "R3", "R6")

    def calibrate(self, q: Dict, head: str, ev: str, arbiter: Dict) -> None:
        risks = [
            r
            for r in (arbiter.get("review") or {}).get("risks", [])
            if isinstance(r, dict) and r.get("code") in self.CALIBRATE_RISKS and r.get("severity") in ("high", "medium")
        ]
        if not risks:
            return
        dec = json.dumps(
            [
                {k: d.get(k) for k in ("group_id", "adopted", "rejected", "parallel", "intermediate_conclusion")}
                for d in arbiter.get("decisions", [])
            ],
            ensure_ascii=False,
        )
        r = _as_dict(
            self.llms["calibrator"].json(
                "calibrator",
                P.CALIBRATOR,
                f"{head}\n\n===原结论===\n{arbiter.get('conclusion', '')}\n\n===裁决===\n{dec}\n\n"
                f"===审校员指出的风险===\n{json.dumps(risks, ensure_ascii=False)}\n\n===证据===\n{ev}",
            )
        )
        new = (r.get("conclusion") or "").strip() if isinstance(r, dict) else ""
        texts = [e["quote"] for e in self.evidence[q["question_id"]]]
        if not new or unsupported_numbers(new, texts, q["question"]):
            arbiter["calibration"] = {"skipped": "校准结果为空或引入了原文不存在的数字，保留原结论", "risks": risks}
            return
        # 结论改为并存时，相应口径组的裁决同步改为并列，否则消解记录、未消解冲突系数 U、推理图会与结论矛盾
        by_gid = {d.get("group_id"): d for d in arbiter.get("decisions", []) if isinstance(d, dict)}
        regrouped = []
        for g in r.get("parallel_groups") or []:
            d = by_gid.get(g.get("group_id")) if isinstance(g, dict) else None
            if not d or len(d.get("parallel") or []) > 1:
                continue
            claims = list(
                dict.fromkeys(
                    (d.get("adopted") or [])
                    + (d.get("parallel") or [])
                    + [x.get("claim_id") for x in d.get("rejected") or [] if isinstance(x, dict)]
                )
            )
            if len(claims) < 2:
                continue
            d["before_calibration"] = {k: d.get(k) for k in ("adopted", "rejected", "parallel", "why_adopted")}
            d.update(adopted=[], rejected=[], parallel=claims, why_adopted=g.get("why") or d.get("why_adopted", ""))
            if g.get("intermediate_conclusion"):
                d["intermediate_conclusion"] = g["intermediate_conclusion"]
            regrouped.append(d.get("group_id"))
        arbiter["calibration"] = {
            "before": arbiter.get("conclusion", ""),
            "risks": risks,
            "changes": r.get("changes", []),
            "parallel_groups": regrouped,
        }
        arbiter["conclusion"] = new
        # 证据按新结论重挑（例如原先被排除、现改为并存的一方，其证据应转为支撑），再重新审校
        if os.getenv("DUOZHI_SELECTOR", "1") != "0":
            self.select_evidence(q, head, arbiter)
        arbiter["review_before_calibration"] = arbiter["review"]
        arbiter["review"] = self.review(q, head, arbiter)

    def review(self, q: Dict, head: str, arbiter: Dict) -> Dict:
        """审校员：检查结论的风险项，结果用于置信度的风险系数"""
        by_pid = {e["para_id"]: e for e in self.evidence[q["question_id"]]}
        sup = [by_pid[p] for p in arbiter.get("supporting_evidence") or [] if p in by_pid]
        conf = [
            by_pid[c["para_id"]]
            for c in arbiter.get("conflicting_evidence") or []
            if isinstance(c, dict) and c.get("para_id") in by_pid
        ]
        chosen = {e["para_id"] for e in sup + conf}
        rest = [e for e in self.evidence[q["question_id"]] if e["para_id"] not in chosen]

        def fmt(es):
            return (
                "\n".join(
                    f"【{e['para_id']}】等级{e['source_level']} 时间{e['publish_time'][:10]} {e['fact_des']}"
                    for e in es
                )
                or "（无）"
            )

        dec = json.dumps(
            [
                {k: d.get(k) for k in ("adopted", "rejected", "parallel", "why_adopted")}
                for d in arbiter.get("decisions", [])
            ],
            ensure_ascii=False,
        )
        r = self.llms["reviewer"].json(
            "reviewer",
            P.REVIEWER,
            f"{head}\n\n===结论===\n{arbiter.get('conclusion', '')}\n\n===裁决===\n{dec}\n\n"
            f"===支撑证据===\n{fmt(sup)}\n\n===冲突证据===\n{fmt(conf)}\n\n"
            f"===其他候选证据（结论中的事实可能出自这里）===\n{fmt(rest)}",
        )
        return r if isinstance(r, dict) else {"risks": r if isinstance(r, list) else []}

    def select_evidence(self, q: Dict, head: str, arbiter: Dict) -> None:
        """证据挑选员：结论定下后逐条判定候选证据为 支撑/冲突/无关，替换仲裁者顺手挑选的证据"""
        qid = q["question_id"]
        cands = self.evidence[qid]
        if not cands:
            return
        concl = arbiter.get("conclusion", "")
        dec = json.dumps(
            [
                {k: d.get(k) for k in ("adopted", "rejected", "parallel", "intermediate_conclusion")}
                for d in arbiter.get("decisions", [])
            ],
            ensure_ascii=False,
        )
        size = int(os.getenv("DUOZHI_SELECT_BATCH", "20"))
        chunks = [cands[i : i + size] for i in range(0, len(cands), size)]

        def fmt(es):
            return "\n".join(
                f"【{e['para_id']}】时间{e['publish_time'][:16]} 等级{e['source_level']} 同源簇{e['cluster']}\n"
                f"  事实：{e['fact_des']}\n  原文：{e['quote'][:EVID_SHOW_MAX]}"
                for e in es
            )

        def label_all(llm) -> Dict:
            outs = pmap(
                lambda es: llm.json(
                    "selector",
                    P.SELECTOR,
                    f"{head}\n\n===最终结论===\n{concl}\n\n===各口径组裁决===\n{dec}\n\n===候选证据===\n{fmt(es)}",
                ),
                chunks,
            )
            got = {}
            for o in outs:
                for it in o.get("items", []) if isinstance(o, dict) else o:
                    if isinstance(it, dict) and it.get("para_id"):
                        got[it["para_id"]] = it
            return got

        items = label_all(self.llms["selector"])
        # 混合挑选：支撑证据沿用主挑选员的判定，冲突证据改用另一模型的判定（v25：agnes-3.0-flash 挑冲突证据
        # 召回 42%→50%、有效率 74%→81%，但挑支撑证据有效率 86%→65%，所以只取它的冲突一侧）
        if "conflict_selector" in self.llms:
            other = label_all(self.llms["conflict_selector"])
            merged = {}
            for p in set(items) | set(other):
                if items.get(p, {}).get("label") in ("support", "both"):
                    merged[p] = items[p]
                elif other.get(p, {}).get("label") == "conflict":
                    merged[p] = other[p]
                else:
                    merged[p] = {**(items.get(p) or other[p]), "label": "none"}
            items = merged
        valid = {e["para_id"] for e in cands}
        # both：同一段既支撑结论、又把结论质疑的内容当作定论（参考答案中约 8% 的冲突证据同时列为支撑），两侧都可入选
        sup = [p for p, it in items.items() if p in valid and it.get("label") in ("support", "both")]
        conf = [it for p, it in items.items() if p in valid and it.get("label") in ("conflict", "both")]
        # 排序：core 优先，其次证据置信度；同源簇只留一条；每题设上限
        by_pid = {e["para_id"]: e for e in cands}

        # 题型要素校验（v19 人工抽查：同专题不同题的段落互相串题）：问人数的题，段落里没有人数的冲突侧剔除、支撑侧降权
        gate = fact_gate(q["question"]) if os.getenv("DUOZHI_FACT_GATE", "1") != "0" else None

        def gate_ok(p):
            return gate is None or bool(gate.search(by_pid[p]["quote"]))

        n_conf = len(conf)
        conf = [c for c in conf if gate_ok(c["para_id"])]
        if len(conf) < n_conf:
            arbiter["fact_gate"] = {"pattern": gate.pattern, "dropped_conflict": n_conf - len(conf)}

        # 文档顺序先验：数据集文档编号靠前的多为整理者认定的核心报道（样例标准证据所在文档编号中位数位于前 18%）。
        # 测试集的文档顺序未必如此（v19 人工复核提示过拟合风险），可用 DUOZHI_DOC_PRIOR 调低。
        # DUOZHI_COVER_W：按"段落覆盖结论中的数字与实体"加分（v19 复核建议）。DeepSeek 吉隆专题消融：
        # 先验 0.3 + 覆盖 0.5 时支撑 P/R 0.02/0.06，恢复 0.6 + 0 时 0.17/0.22（覆盖加分偏向转载的综述长段），
        # 所以两者默认保持 v19 的取值，开关留作测试集文档顺序异常时使用
        doc_ids = sorted(self.corpus.docs)
        doc_q = {d: i / max(1, len(doc_ids) - 1) for i, d in enumerate(doc_ids)}
        prior = float(os.getenv("DUOZHI_DOC_PRIOR", "0.6"))
        cover_w = float(os.getenv("DUOZHI_COVER_W", "0"))
        concl_nums = set(re.findall(r"\d+(?:\.\d+)?", concl))

        def coverage(e):
            parts = []
            if concl_nums:
                parts.append(sum(n in e["quote"] for n in concl_nums) / len(concl_nums))
            ents = [x for x in e.get("entities") or [] if isinstance(x, str) and len(x) >= 2]
            if ents:
                parts.append(sum(x in concl for x in ents) / len(ents))
            return sum(parts) / len(parts) if parts else 0.0

        def rank_score(p):
            e = by_pid[p]
            return (
                (1.0 if items[p].get("weight") == "core" else 0.0)
                + prior * (1 - doc_q.get(e["doc_id"], 1.0))
                + 0.5 * e["confidence"]["score"]
                + cover_w * coverage(e)
                - (0.0 if gate_ok(p) else 1.0)
            )

        # 自适应证据选择上限：根据断言复杂度与高质量独立簇数量动态调整
        # 避免简单问题固定塞满 8 条稀释精确率（2.4.2 / 2.5.2），也避免复杂争议因 8 条硬截断丢失召回率（2.4.1 / 2.5.1）
        claims = next((p.get("claims", []) for p in self.trace.get("parse", []) if p.get("question_id") == qid), [])
        is_parallel = bool(any(d.get("parallel") for d in arbiter.get("decisions", []))) or any(
            w in concl for w in ("并列", "不可判定", "并存", "尚待")
        )

        sup_clusters = {by_pid[p]["cluster"] for p in sup if p in by_pid}
        conf_pids_raw = [c["para_id"] for c in conf if c["para_id"] in by_pid]
        conf_clusters = {by_pid[p]["cluster"] for p in conf_pids_raw}

        adaptive_on = os.getenv("DUOZHI_ADAPTIVE_CAP", "1") != "0"
        if adaptive_on:
            n_clm = max(2, len(claims))
            # 支撑侧：每个主要断言预留 2-3 条支撑，多断言/并列争议适当放宽；同时结合实际独立簇丰富度
            base_sup = max(3, n_clm * 2 + (2 if is_parallel else 1))
            sup_max = min(12, max(base_sup, min(len(sup_clusters) * 2, 10)))

            # 冲突侧：并列或双方各执一词时需要更多冲突证据展现分歧；单方确定的问题则精炼呈现被排除论据
            base_conf = max(3, n_clm * 2 if is_parallel else 4)
            conf_max = min(12, max(base_conf, min(len(conf_clusters) * 2, 10)))
        else:
            sup_max = int(os.getenv("DUOZHI_SELECT_SUP_MAX", "8"))
            conf_max = int(os.getenv("DUOZHI_SELECT_CONF_MAX", "8"))

        def pick(pids, cap, per_cluster=1, core_per_cluster=None, min_score_ratio=0.50):
            """按 rank_score 排序，每个同源簇最多留 per_cluster 条；core 优先；边际弱证据自然截断"""
            pids = sorted(pids, key=lambda p: -rank_score(p))
            if not pids:
                return []
            top_s = rank_score(pids[0])
            out, seen = [], {}
            for p in pids:
                # 超过保底 3 条后，若非 core 核心证据且得分相比最高分跌幅过大（<50%），自然截断不强行灌水
                if adaptive_on and len(out) >= 3 and items.get(p, {}).get("weight") != "core" and top_s > 0:
                    if rank_score(p) < top_s * min_score_ratio:
                        break
                cl = by_pid[p]["cluster"]
                lim = core_per_cluster if core_per_cluster and items.get(p, {}).get("weight") == "core" else per_cluster
                if seen.get(cl, 0) >= lim:
                    continue
                seen[cl] = seen.get(cl, 0) + 1
                out.append(p)
                if len(out) >= cap:
                    break
            return out

        conf_pc = int(os.getenv("DUOZHI_CONF_PER_CLUSTER", "2"))
        if os.getenv("DUOZHI_SUP_ONLY_CORE", "1") != "0":
            sup_cores = [p for p in sup if items[p].get("weight") == "core"]
            if len(sup_cores) >= 3:
                sup = sup_cores
            elif sup_cores:
                sup_minors = [p for p in sup if items[p].get("weight") != "core"]
                sup = sup_cores + sup_minors[: max(0, 3 - len(sup_cores))]
        # core 支撑证据每簇可留几条；设 1 恢复原行为
        sup_core_pc = int(os.getenv("DUOZHI_SUP_CORE_PER_CLUSTER", "2"))
        sup_sel = pick(sup, sup_max, core_per_cluster=sup_core_pc if sup_core_pc > 1 else None)
        # 保底补足：若有效支撑不足保底（自适应模式保底 3 条，否则为 sup_max），允许同簇再留 1 条补足
        min_floor = 3 if adaptive_on else sup_max
        if len(sup_sel) < min_floor and os.getenv("DUOZHI_SUP_FILL", "1") != "0":
            sup_sel += [p for p in pick(sup, min_floor, per_cluster=2) if p not in sup_sel][: min_floor - len(sup_sel)]
        # 冲突一侧：同一冲突说法常被多家媒体分别报道，参考答案会分别列出，所以同源簇允许多留一条、上限放宽
        conf_ids = pick(
            [c["para_id"] for c in conf if c["para_id"] not in sup_sel or c.get("label") == "both"], conf_max, conf_pc
        )
        # 证据精选员：挑选员判出的相关证据往往有几十条，按启发式排序取前几条丢掉了很多关键证据；
        # 改由精选员按"每个事实点一条最权威出处、每种冲突说法一条代表来源"挑选，启发式结果作兜底。
        # 默认关闭（C 组）：关闭后冲突召回更高；DUOZHI_RANKER=1 开启
        if os.getenv("DUOZHI_RANKER", "0") != "0" and (len(sup) > sup_max or len(conf) > conf_max):
            pool_n = int(os.getenv("DUOZHI_RANKER_POOL", "45"))
            sup_pool = pick(sup, pool_n)
            conf_pool = pick([c["para_id"] for c in conf if c["para_id"] not in sup_pool[:sup_max]], pool_n, conf_pc)

            def fmt_r(tag, pids):
                return (
                    "\n".join(
                        f"{tag}【{p}】[权重:{items.get(p, {}).get('weight', 'minor')}] {by_pid[p]['publish_time'][:10]}"
                        f" 等级{by_pid[p]['source_level']} 同源簇{by_pid[p]['cluster']}：{by_pid[p]['fact_des']}"
                        f"（挑选依据：{items.get(p, {}).get('why', '')}）"
                        for p in pids
                    )
                    or "（无）"
                )

            try:
                r = self.llms["ranker"].json(
                    "ranker",
                    P.RANKER.replace("{sup_max}", str(sup_max)).replace("{conf_max}", str(conf_max)),
                    f"{head}\n\n===最终结论===\n{concl}\n\n===各口径组裁决===\n{dec}\n\n"
                    f"===支撑证据候选===\n{fmt_r('S', sup_pool)}\n\n===冲突证据候选===\n{fmt_r('C', conf_pool)}",
                )
                rs = [p for p in dict.fromkeys(r.get("support") or []) if p in sup_pool][:sup_max]
                rc = [p for p in dict.fromkeys(r.get("conflict") or []) if p in conf_pool and p not in rs][:conf_max]
                arbiter["ranker"] = {
                    "support": rs,
                    "conflict": rc,
                    "why": r.get("why", ""),
                    "pool": {"support": len(sup_pool), "conflict": len(conf_pool)},
                }
                # v16 评测：精选员挑冲突证据更准（精确率 6 个专题中 4 个上升），挑支撑证据反而不如启发式排序，
                # 因此默认只用于冲突一侧（DUOZHI_RANKER_SIDES=support,conflict 可两侧都用）
                sides = os.getenv("DUOZHI_RANKER_SIDES", "conflict")
                if rs and "support" in sides:
                    sup_sel = rs
                if (rc or not conf_pool) and "conflict" in sides:
                    conf_ids = [p for p in rc if p not in sup_sel]
            except Exception as e:  # noqa: BLE001
                logger.warning(f"[{qid}] 证据精选失败，沿用启发式排序：{str(e)[:120]}")
        conf_sel = [items[p] for p in conf_ids]
        # 校准后会再挑一次：只在第一次记录仲裁者自己挑的证据
        arbiter.setdefault(
            "arbiter_selected",
            {
                "supporting_evidence": arbiter.get("supporting_evidence"),
                "conflicting_evidence": arbiter.get("conflicting_evidence"),
            },
        )
        arbiter["selector_items"] = list(items.values())
        if sup_sel or conf_sel:
            arbiter["supporting_evidence"] = sup_sel
            arbiter["conflicting_evidence"] = [
                {"para_id": c["para_id"], "resolution_type": c.get("resolution_type", "Other"), "why": c.get("why", "")}
                for c in conf_sel
            ]

    # 5. 说法 → 支撑/冲突 映射 + 各类输出
    def assemble(self, q: Dict, delib: Dict) -> Dict:
        qid = q["question_id"]
        arb = delib["arbiter"]
        decisions = _norm_decisions(arb.get("decisions", []))
        arb["decisions"] = decisions
        accepted, rejected = set(), {}
        for d in decisions:
            accepted |= set(d.get("adopted", [])) | set(d.get("parallel", []))
            for r in d.get("rejected", []):
                rejected[r["claim_id"]] = {**r, "group_id": d.get("group_id")}
        support, conflict = [], []
        by_pid = {e["para_id"]: e for e in self.evidence[qid]}
        sel_sup = [p for p in arb.get("supporting_evidence") or [] if p in by_pid]
        sel_conf = [
            c for c in arb.get("conflicting_evidence") or [] if isinstance(c, dict) and c.get("para_id") in by_pid
        ]
        # verdict_label 评价证据对最终结论的支持方式（主办方口径）：原文直出 = full_support；
        # 需要推理转化 = partial_support。由证据挑选员在结论定下后逐条判断；没有判断时退回抽取时的陈述完整度。
        directness = {
            it.get("para_id"): it.get("directness") for it in arb.get("selector_items") or [] if isinstance(it, dict)
        }

        def sup_label(e):
            d = directness.get(e["para_id"])
            if d in ("direct", "inferred"):
                return "full_support" if d == "direct" else "partial_support"
            return "full_support" if e["strength"] == "full" else "partial_support"

        if sel_sup or sel_conf:
            # 仲裁者亲自挑选的证据优先（只选直接陈述结论断言的段落）
            for pid in dict.fromkeys(sel_sup):
                e = by_pid[pid]
                label = sup_label(e)
                support.append(
                    {k: e[k] for k in ("fact_id", "doc_id", "para_id", "quote", "fact_des")} | {"verdict_label": label}
                )
            seen = set()
            for c in sel_conf:
                if c["para_id"] in seen:
                    continue
                seen.add(c["para_id"])
                e = by_pid[c["para_id"]]
                label = "partial_support"  # 冲突证据与结论相左，只能经推理（说明为何被排除）与结论发生关系
                conflict.append(
                    {k: e[k] for k in ("fact_id", "doc_id", "para_id", "quote", "fact_des")}
                    | {
                        "verdict_label": label,
                        "resolution_type": c.get("resolution_type", "Other"),
                        "why": c.get("why", ""),
                    }
                )
        for e in [] if (sel_sup or sel_conf) else self.evidence[qid]:  # 兜底：按说法映射
            s_score = c_score = 0
            c_type = None
            for lk in e["links"]:
                cid, rel = lk["claim_id"], lk["relation"]
                w = 2 if lk.get("strength") == "full" else 1
                if cid in accepted and rel in ("asserts", "context"):
                    s_score += w
                elif cid in rejected and rel == "refutes":
                    s_score += w
                elif cid in rejected and rel == "asserts":
                    c_score += w
                    c_type = rejected[cid].get("resolution_type", "Other")
                elif cid in accepted and rel == "refutes":
                    c_score += w
                    c_type = c_type or "Other"
            item = {k: e[k] for k in ("fact_id", "doc_id", "para_id", "quote", "fact_des")}
            if s_score and s_score >= c_score:  # 同一证据不同时进入两侧
                support.append(item | {"verdict_label": sup_label(e)})
            elif c_score:
                conflict.append(item | {"verdict_label": "partial_support", "resolution_type": c_type})

        # 置信度
        sup_ids = {s["para_id"] for s in support}
        sup_ev = [e for e in self.evidence[qid] if e["para_id"] in sup_ids]
        if conf_v2_enabled():  # DUOZHI_CONF_V2=1：截断前全量支撑池、反方强度、结论数字覆盖、审校风险去重
            conf = claim_confidence_v2(
                self.evidence[qid],
                arb.get("selector_items"),
                sup_ev,
                decisions,
                arb.get("conclusion", ""),
                q["question"],
                arb.get("review"),
            )
        else:
            unresolved = unresolved_groups(decisions)
            steps, with_ev = chain_coverage(decisions, sup_ev)
            conf = claim_confidence(sup_ev, unresolved, steps, with_ev, arb.get("review"))

        # 冲突消解记录：每条记录对应一个被排除的说法或一组并列说法
        claim_text = {c["claim_id"]: c["text"] for c in q["claims"]}
        ev_by_claim = defaultdict(list)
        for e in self.evidence[qid]:
            for lk in e["links"]:
                if lk.get("relation") == "asserts":
                    ev_by_claim[lk["claim_id"]].append(e["para_id"])
        chosen_sup = [s["para_id"] for s in support]
        chosen_conf = {c["para_id"]: c for c in conflict}

        def key_ev(cids, pool):
            linked = {p for c in cids for p in ev_by_claim[c]}
            return [p for p in pool if p in linked], len(linked)

        records = []
        default_reopen = "当相关主管部门或当事方公开原始档案、程序文件或第三方独立核查通报时应重新评估"
        for d in decisions:
            kept = d.get("adopted", []) + d.get("parallel", [])
            for r in d.get("rejected", []):
                a_ev, a_n = key_ev(kept, chosen_sup)
                r_ev, r_n = key_ev([r["claim_id"]], list(chosen_conf))
                rej_text = claim_text.get(r["claim_id"], r["claim_id"])
                why_rej = r.get("why_rejected", "")
                rt = r.get("resolution_type", "Other")
                if rt == "Other" and why_rej:
                    if any(
                        w in why_rej
                        for w in ("无证据", "缺席", "单方", "未出示", "无可核查", "缺乏", "转述", "推测", "反推")
                    ):
                        rt = "Credibility"
                    elif any(w in why_rej for w in ("后续", "更新", "更正", "早期", "最新")):
                        rt = "Most_Recent"
                    elif any(w in why_rej for w in ("官方", "权威", "程序记录", "通报")):
                        rt = "Source_Priority"
                records.append(
                    {
                        "question_id": qid,
                        "group_id": d.get("group_id"),
                        "record_type": "rejected",
                        "conflict_point": f"{'、'.join(claim_text.get(c, c) for c in kept)} ⟷ {rej_text}",
                        "adopted_claims": [{"claim_id": c, "text": claim_text.get(c, c)} for c in kept],
                        "rejected_claim": {
                            "claim_id": r["claim_id"],
                            "text": rej_text,
                        },
                        "resolution_type": rt,
                        "why_adopted": d.get("why_adopted", ""),
                        "why_rejected": why_rej,
                        "adopted_key_evidence": a_ev,
                        "rejected_key_evidence": r_ev,
                        "evidence_count": {"adopted_linked": a_n, "rejected_linked": r_n},
                        "intermediate_conclusion": d.get("intermediate_conclusion", ""),
                        "minority_opinion": d.get("minority_opinion")
                        or f"少数立场主张「{rej_text}」，当前因缺乏可核验客观记录或被高等级证据排除而未采纳",
                        "reopen_if": d.get("reopen_if") or default_reopen,
                    }
                )
            if len(d.get("parallel", [])) > 1:
                par_texts = [claim_text.get(c, c) for c in d["parallel"]]
                records.append(
                    {
                        "question_id": qid,
                        "group_id": d.get("group_id"),
                        "record_type": "parallel",
                        "conflict_point": " ⟷ ".join(par_texts),
                        "parallel_claims": [
                            {
                                "claim_id": c,
                                "text": claim_text.get(c, c),
                                "key_evidence": key_ev([c], chosen_sup + list(chosen_conf))[0],
                            }
                            for c in d["parallel"]
                        ],
                        "resolution_type": "Credibility",
                        "why_parallel": d.get("why_adopted", ""),
                        "intermediate_conclusion": d.get("intermediate_conclusion", ""),
                        "minority_opinion": d.get("minority_opinion")
                        or f"各方分别主张：{'；'.join(par_texts)}，均缺乏压倒性第三方或程序性客观凭据",
                        "reopen_if": d.get("reopen_if") or default_reopen,
                    }
                )

        raw_causal = [c for c in arb.get("causal", []) if isinstance(c, dict)]
        if not raw_causal:
            raw_causal = [self._fallback_causal(q, decisions, claim_text, support, conflict, arb.get("conclusion", ""))]

        return {
            "conclusion": {
                "question_id": qid,
                "question": q["question"],
                "conclusion_id": f"CL{qid[-1]}",
                "conclusion": arb.get("conclusion", ""),
                "supporting_facts": support,
                "conflicting_facts": conflict,
            },
            "confidence": {
                "question_id": qid,
                "conclusion_confidence": conf,
                "evidence": [
                    {
                        "fact_id": e["fact_id"],
                        "para_id": e["para_id"],
                        "source_level": e.get("source_level", ""),
                        **e["confidence"],
                    }
                    for e in self.evidence[qid]
                ],
            },
            "resolution": records,
            "causal": [self._causal(qid, c) for c in raw_causal if c],
            "graph": self._graph(q, decisions, claim_text, support, conflict, arb.get("conclusion", ""), conf),
        }

    def _fallback_causal(
        self,
        q: Dict,
        decisions: List[Dict],
        claim_text: Dict[str, str],
        support: List[Dict],
        conflict: List[Dict],
        concl: str,
    ) -> Dict:
        """仲裁者未输出因果条目时，按裁决与支撑证据生成因果/相关辨析条目（评分标准 4.1.1：区分直接因果/间接传导/仅相关并说明理由）"""
        ev_pids = [s["para_id"] for s in support[:3]] or [c["para_id"] for c in conflict[:2]]
        for d in decisions:
            if d.get("rejected"):
                r = d["rejected"][0]
                kept = [claim_text.get(c, c) for c in d.get("adopted", []) + d.get("parallel", [])]
                return {
                    "cause": claim_text.get(r["claim_id"], r["claim_id"]),
                    "effect": "；".join(kept) if kept else concl[:60],
                    "type": "仅相关",
                    "why": r.get("why_rejected")
                    or d.get("why_adopted")
                    or "被排除说法与核心结论虽涉同一事件，但缺乏客观记录或中间传导环节支撑，不构成因果定论",
                    "evidence": ev_pids,
                }
            if len(d.get("parallel", [])) > 1:
                pts = [claim_text.get(c, c) for c in d["parallel"]]
                return {
                    "cause": pts[0],
                    "effect": pts[1],
                    "type": "仅相关",
                    "why": d.get("why_adopted")
                    or "不同统计主体、时点或单方声明并存，中间核查环节缺失，仅属同一事件下的相关表述而非因果传导",
                    "evidence": ev_pids,
                }
        return {
            "cause": f"核心依据（{support[0]['fact_des'][:40]}）" if support else q["question"],
            "effect": concl[:60],
            "type": "直接因果" if support else "仅相关",
            "why": decisions[0].get("why_adopted", "由权威记录与核查证据直接支撑该研判结论")
            if decisions
            else "依据现有公开证据链推导",
            "evidence": ev_pids,
        }

    # ---------- 因果证据分 ----------
    # v1（现行，默认）：mean(来源等级权重 lw × 证据置信度 c) + 独立来源加成。c 本身已含 0.4×lw，等级被算了两遍。
    # v2（DUOZHI_CAUSAL_V2=1）：mean(c) + 独立来源加成，并要求所引证据原文有因果表述才可评"强"。
    # 说明与离线分布见 docs/dev/因果证据分v2说明.md，阈值由 tools/causal_offline_eval.py 在 7 轮存档上选定。
    CAUSAL_V1_STRONG, CAUSAL_V1_MID = 0.72, 0.52
    CAUSAL_V2_STRONG, CAUSAL_V2_MID = 0.84, 0.74
    CAUSAL_MIN_INDEP_STRONG = 2
    CAUSAL_CUE = re.compile(
        r"导致|造成|致使|引发|引起|由于|因为|因此|所以|使得|诱发|酿成|归因于|起因"
        r"|因而|从而|进而|以致|由此|源于|归咎于|促成|推动下"
        r"|(?<![A-Za-z])(?:caused by|causes|caused|cause|due to|because|results in|resulted in|result in"
        r"|led to|leads to|lead to|owing to|triggers|triggered|trigger|attributed to|as a result|contributed to)"
        r"(?![A-Za-z])",
        re.I,
    )
    _LEVEL_NOTE = "来源等级权重：官方程序记录 1.0 / 官方表态 0.9 / 权威媒体 0.8 / 主流媒体 0.65 / 当事人自述 0.55 / 匿名信源 0.4 / 自媒体转述 0.3"

    @staticmethod
    def causal_cue_terms(text: str) -> List[str]:
        """原文里命中的因果表述（去重、按首次出现顺序，英文统一小写）"""
        out: List[str] = []
        for m in TopicRun.CAUSAL_CUE.finditer(text or ""):
            w = m.group(0).lower()
            if w not in out:
                out.append(w)
        return out

    @staticmethod
    def causal_evidence(
        evs: List[Dict], ctype: str | None, v2: bool = False, strong: float | None = None, mid: float | None = None
    ) -> Dict:
        """因果证据分与分档。evs 为所引证据（含 para_id / fact_des / source_level / confidence.score / cluster / quote）。
        v2 由调用方传入（不在导入时读环境变量）；strong / mid 仅供离线评估扫阈值，缺省取对应版本的类常量"""
        T = TopicRun
        strong = (T.CAUSAL_V2_STRONG if v2 else T.CAUSAL_V1_STRONG) if strong is None else strong
        mid = (T.CAUSAL_V2_MID if v2 else T.CAUSAL_V1_MID) if mid is None else mid
        details, parts, weighted = [], [], 0.0
        for e in evs:
            level = e.get("source_level") or "主流媒体"
            lw = LEVEL_WEIGHT.get(level, 0.5)
            cs = e["confidence"]["score"]
            if v2:
                weighted += cs
                parts.append(f"{cs:.3f}({level})")
            else:
                weighted += lw * cs
                parts.append(f"{lw}({level})×{cs:.3f}")
            details.append(
                {
                    "para_id": e["para_id"],
                    "fact_des": e["fact_des"],
                    "source_level": level,
                    "level_weight": lw,
                    "confidence": cs,
                }
            )
        n_indep = len({e.get("cluster", e["para_id"]) for e in evs})
        bonus = round(min(0.15, 0.05 * max(0, n_indep - 1)), 3)
        score = round(min(1.0, (weighted / len(evs) if evs else 0.0) + bonus), 3)
        calc = f"mean({' + '.join(parts)}) + 独立来源加成 {bonus} = {score:.3f}" if parts else "0"
        cue_hits = [(e["para_id"], t) for e in evs if (t := T.causal_cue_terms(e.get("quote", "")))] if v2 else []
        capped = ""
        if ctype == "仅相关" or not evs:
            grade = "弱"
        elif score >= strong and n_indep >= T.CAUSAL_MIN_INDEP_STRONG:
            grade = "强"
            if v2 and not cue_hits:
                grade = "中"
                capped = f"分数 {score:.3f} ≥{strong} 且独立来源 {n_indep} 个，但所引证据原文均无因果表述，强→中"
        elif score >= mid:
            grade = "中"
        else:
            grade = "弱"
        out = {
            "evidence_detail": details,
            "independent_sources": n_indep,
            "causal_confidence_score": score,
            "causal_score_calc": calc,
            "evidence_grade": grade,
        }
        if not v2:
            out["grade_rule"] = (
                "因果证据分 = 各证据（来源等级权重 × 证据置信度）的均值 + 独立来源加成（每多一个独立来源 +0.05，最多 +0.15）；"
                f"强：分数 ≥{strong} 且独立来源 ≥{T.CAUSAL_MIN_INDEP_STRONG}；中：分数 ≥{mid}；弱：其余或类型为仅相关。"
                + T._LEVEL_NOTE
            )
            return out
        if capped:
            out["grade_capped"] = capped
        terms: List[str] = []
        for _, t in cue_hits:
            terms += [w for w in t if w not in terms]
        out |= {
            "causal_cue": bool(cue_hits),
            "causal_cue_terms": terms,
            "causal_cue_evidence": [p for p, _ in cue_hits],
            "grade_rule": "因果证据分（v2）= 各证据置信度 c 的均值 + 独立来源加成（每多一个独立来源 +0.05，最多 +0.15），上限 1.0；"
            "c = 0.4×信源可信度 + 0.4×来源等级权重 + 0.2×陈述完整度，来源等级已通过 c 参与加权、不再重复相乘"
            "（evidence_detail 照列等级与权重供核对）。"
            f"强：分数 ≥{strong} 且独立来源 ≥{T.CAUSAL_MIN_INDEP_STRONG} 且所引证据原文至少一条含因果表述"
            "（导致 / 造成 / 由于 / 因此 / because / due to / led to 等）；原文无因果表述时最高为中；"
            f"中：分数 ≥{mid}；弱：其余或类型为仅相关。" + T._LEVEL_NOTE,
        }
        return out

    def _causal(self, qid: str, c: Dict) -> Dict:
        """因果关系条目：所引证据按来源等级与证据置信度加权（评分标准 4.1.2：证据等级参与加权计算），
        加独立来源加成得因果证据分，再分强 / 中 / 弱三档；计算式随条目输出，可复算。
        DUOZHI_CAUSAL_V2=1 改用 v2 公式（去掉等级重复计权 + 原文因果词校验），默认 0 为现行公式"""
        by_pid = {e["para_id"]: e for e in self.evidence[qid]}
        evs = [by_pid[p] for p in c.get("evidence", []) if p in by_pid]
        v2 = os.getenv("DUOZHI_CAUSAL_V2", "0") == "1"
        return {
            "question_id": qid,
            "cause": c.get("cause", ""),
            "effect": c.get("effect", ""),
            "type": c.get("type", ""),
            "why": c.get("why", ""),
            "evidence": [e["para_id"] for e in evs],
            **self.causal_evidence(evs, c.get("type"), v2=v2),
        }

    def _graph(self, q, decisions, claim_text, support, conflict, conclusion="", conf=None) -> Dict:
        qid = q["question_id"]
        nodes = [
            {"id": qid, "type": "question", "label": q["question"]},
            {
                "id": f"{qid}/C",
                "type": "conclusion",
                "label": conclusion,
                "confidence": (conf or {}).get("score"),
                "tier": (conf or {}).get("tier"),
            },
        ]
        edges = [{"from": f"{qid}/C", "to": qid, "type": "answers"}]
        for d in decisions:
            gid = f"{qid}/{d.get('group_id')}"
            status = "parallel" if len(d.get("parallel", [])) > 1 else "decided"
            nodes.append(
                {"id": gid, "type": "intermediate", "label": d.get("intermediate_conclusion", ""), "status": status}
            )
            edges.append({"from": gid, "to": f"{qid}/C", "type": "supports_conclusion"})
            for c in d.get("adopted", []) + d.get("parallel", []):
                nodes.append({"id": f"{qid}/{c}", "type": "claim", "label": claim_text.get(c, c), "status": "adopted"})
                edges.append({"from": f"{qid}/{c}", "to": gid, "type": "adopted"})
            for r in d.get("rejected", []):
                c = r["claim_id"]
                nodes.append(
                    {
                        "id": f"{qid}/{c}",
                        "type": "claim",
                        "label": claim_text.get(c, c),
                        "status": "rejected",
                        "resolution_type": r.get("resolution_type"),
                        "why": r.get("why_rejected"),
                    }
                )
                edges.append({"from": f"{qid}/{c}", "to": gid, "type": "rejected"})
        for e in self.evidence[qid]:
            nodes.append(
                {
                    "id": f"{qid}/{e['para_id']}",
                    "type": "evidence",
                    "para_id": e["para_id"],
                    "doc_id": e["doc_id"],
                    "label": e["fact_des"],
                    "confidence": e["confidence"]["score"],
                }
            )
            for lk in e["links"]:
                edges.append(
                    {
                        "from": f"{qid}/{e['para_id']}",
                        "to": f"{qid}/{lk['claim_id']}",
                        "type": lk["relation"],
                        "strength": lk.get("strength"),
                    }
                )
        return {
            "question_id": qid,
            "nodes": nodes,
            "edges": edges,
            "side": {"support": [s["para_id"] for s in support], "conflict": [c["para_id"] for c in conflict]},
        }

    def recall_conflicts(self, q: Dict, delib: Dict) -> None:
        """反方检索：结论定了以后单独再找一次对立面，修补挑选员漏判的冲突。

        DUOZHI_CONFLICT_RECALL=0 关闭；DUOZHI_CONFLICT_RECALL_TOPK 控制最多补几条（默认 3）。
        """
        if os.getenv("DUOZHI_CONFLICT_RECALL", "1") == "0":
            return
        qid = q["question_id"]
        arb = delib.get("arbiter") or {}
        # 只为"一条冲突都没有"的题补漏：已有冲突的题保持挑选员原本的判断，避免稀释精确率
        if [c for c in (arb.get("conflicting_evidence") or []) if isinstance(c, dict)]:
            return
        conclusion = arb.get("conclusion") or (delib.get("conclusion") or {}).get("conclusion") or ""
        pool = sorted(
            self.evidence.get(qid, []), key=lambda e: -float((e.get("confidence") or {}).get("score") or 0)
        )[:40]
        if not conclusion or not pool:
            return
        cand_text = "\n\n".join(f"[{e['para_id']}] {(e.get('fact_des') or '')[:110]}" for e in pool)
        k = int(os.getenv("DUOZHI_CONFLICT_RECALL_TOPK", "3"))

        # 整体判断版：实测比"逐断言"更稳（巴阿冲突召回 0.429 vs 0.286）
        body = f"问题：{q['question']}\n\n结论：{conclusion}\n\n候选段落：\n{cand_text}"
        try:
            r = self.llms["selector"].json("conflictfind", P.FIND_CONFLICT.format(k=k), body)
            picked = [c for c in (r.get("conflicts") or []) if isinstance(c, dict)]
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[{qid}] 反方检索失败：{str(e)[:120]}")
            return

        have = {c.get("para_id") for c in (arb.get("conflicting_evidence") or []) if isinstance(c, dict)}
        by_pid = {e["para_id"]: e for e in self.evidence.get(qid, [])}
        added = 0
        for item in picked:
            pid = item.get("para_id")
            if pid in by_pid and pid not in have and added < k:
                arb.setdefault("conflicting_evidence", []).append(
                    {"para_id": pid, "resolution_type": "Other", "why": item.get("why", "")}
                )
                have.add(pid)
                added += 1
        if added:
            logger.info(f"[{qid}] 反方检索补充 {added} 条冲突证据")
            self.trace.setdefault("conflict_recall", {})[qid] = added

    def run(self, out_dir: Path):
        out_dir.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        self.audit.append(
            "run_start",
            topic=self.corpus.name,
            mode=os.getenv("DUOZHI_MODE") or "multi",
            raw_documents_sha256=sha256((self.topic_dir / "raw_documents.json").read_bytes()),
            questions_sha256=sha256(canonical(self.questions)),
            external_agents=[a["id"] for a in self.agents],
        )
        self.parse()
        self.audit.append("stage", stage="parse", questions=len(self.parsed))
        self.screen()
        self.audit.append("stage", stage="screen", hits=len(self.hits))
        self.extract()
        self.audit.append("stage", stage="extract", evidence=sum(len(v) for v in self.evidence.values()))
        outs = []
        for q in self.parsed:
            d = self.deliberate(q)
            self.recall_conflicts(q, d)
            self.trace.setdefault("deliberation", {})[q["question_id"]] = d
            outs.append(self.assemble(q, d))
            self.audit.append(
                "conclusion",
                question_id=q["question_id"],
                conclusion_sha256=sha256(outs[-1]["conclusion"].get("conclusion", "")),
            )

        def keep(e):
            return {
                k: e[k]
                for k in (
                    "fact_id",
                    "doc_id",
                    "para_id",
                    "quote",
                    "char_start",
                    "char_end",
                    "fact_des",
                    "argument",
                    "entities",
                )
            }

        candidates = [
            keep(e)
            | {
                "question_id": qid,
                "links": e["links"],
                "source_level": e.get("source_level", ""),
                "strength": e["strength"],
                "cluster": e["cluster"],
                "publish_time": e["publish_time"],
                "source_credibility": e["source_credibility"],
                "confidence": e["confidence"]["score"],
            }
            for qid, evs in self.evidence.items()
            for e in evs
        ]
        # 提交的证据 = 各题被选入支撑或冲突的证据（评分按此比对）
        chosen = {
            (o["conclusion"]["question_id"], f["para_id"])
            for o in outs
            for f in o["conclusion"]["supporting_facts"] + o["conclusion"]["conflicting_facts"]
        }
        evidence = [keep(e) for qid, evs in self.evidence.items() for e in evs if (qid, e["para_id"]) in chosen]
        # 提交格式与样例集一致：argument 中原文没有的字段不输出；结论条目保留样例中的字段，另加 para_id
        # （评分标准 2.1/附录 A.3：supporting_facts / conflicting_facts 按 (doc_id, para_id) 精确匹配，样例里缺这一列）
        for e in evidence:
            arg = dict(e.get("argument") or {})
            q_txt = e.get("quote", "")
            name, _channel = _split_subject(str(arg.get("主体", "")))
            if name:
                arg["主体"] = _norm_subject(name)
            if arg.get("时间"):
                arg["时间"] = _verify_time_in_quote(_single_time(str(arg["时间"])), q_txt, "keep")
            if arg.get("地点"):
                arg["地点"] = _verify_loc_in_quote(str(arg["地点"]), q_txt)
            e["argument"] = {k: v for k, v in arg.items() if v or k in ("主体", "内容", "影响")}
            e["entities"] = _clean_entities(e.get("entities"), q_txt)
        fact_keys = ("fact_id", "doc_id", "para_id", "quote", "fact_des", "verdict_label", "resolution_type")
        conclusions = [
            {
                **o["conclusion"],
                "supporting_facts": [
                    {k: f[k] for k in fact_keys if k in f} for f in o["conclusion"]["supporting_facts"]
                ],
                "conflicting_facts": [
                    {k: f[k] for k in fact_keys if k in f} for f in o["conclusion"]["conflicting_facts"]
                ],
            }
            for o in outs
        ]
        files = {
            "evidence.json": evidence,
            "evidence_candidates.json": candidates,
            "conclusions.json": conclusions,
            "confidence.json": [o["confidence"] for o in outs],
            "resolution.json": [r for o in outs for r in o["resolution"]],
            "causal.json": [c for o in outs for c in o["causal"]],
            "graph.json": [o["graph"] for o in outs],
            "trace.json": self.trace | {"llm_usage": self.usage(), "elapsed_secs": round(time.time() - t0, 1)},
        }
        for name, data in files.items():
            (out_dir / name).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        head = self.audit.seal(out_dir, list(files))
        logger.info(f"[{self.corpus.name}] 审计链 {len(self.audit.records)} 条，链头 {head[:16]}")
        # 自检：quote 必须逐字可定位
        bad = [
            e["fact_id"]
            for e in evidence
            if self.corpus.docs[e["doc_id"]]["content"][e["char_start"] : e["char_end"]] != e["quote"]
        ]
        logger.info(
            f"[{self.corpus.name}] 完成（{(time.time() - t0) / 60:.1f} 分钟）：证据 {len(evidence)} 条，quote 不可定位 {len(bad)} 条，LLM 调用 {self.usage()}"
        )
        return files


QUESTION_FILES = ("questions.json", "questions.jsonl", "questions.txt", "问题清单.json", "问题清单.txt", "问题.json")
_ID_KEYS = ("question_id", "qid", "id", "问题编号", "编号", "序号")
_TEXT_KEYS = ("question", "text", "content", "问题", "title", "题目")
_LIST_KEYS = ("questions", "question_list", "data", "items", "问题清单", "问题")


def find_question_file(topic_dir: Path) -> Path | None:
    """测试集问题清单的文件名未公布：先找常见名，再找文件名含 question/问题 的文件，最后回落到样例集的 conclusions.json"""
    for n in QUESTION_FILES:
        if (topic_dir / n).exists():
            return topic_dir / n
    known = {"raw_documents.json", "evidence_samples.json", "conclusions.json"}
    for p in sorted(topic_dir.iterdir()):
        if p.is_file() and p.name not in known and p.suffix in (".json", ".jsonl", ".txt"):
            if "question" in p.name.lower() or "问题" in p.name:
                return p
    return topic_dir / "conclusions.json" if (topic_dir / "conclusions.json").exists() else None


def parse_questions(text: str, suffix: str = ".json", topic: str = "") -> List[Dict]:
    """兼容多种问题清单格式，统一为 [{question_id, question}]：
    对象数组（键名 question_id/qid/id… 与 question/text/问题…）、外包一层 {"questions": [...]}、
    {题号: 问题} 映射、{专题名: [...]}（整个测试集一个文件）、字符串数组、JSONL、纯文本一行一题（可带 "q_001:" "1." 前缀）"""
    text = text.lstrip("﻿")
    if suffix == ".txt":
        data = [ln for ln in text.splitlines() if ln.strip()]
    elif suffix == ".jsonl":
        data = [json.loads(ln) for ln in text.splitlines() if ln.strip()]
    else:
        data = json.loads(text)
    if isinstance(data, dict):
        if topic and isinstance(data.get(topic), (list, dict)):
            data = data[topic]
        if isinstance(data, dict):
            inner = next((data[k] for k in _LIST_KEYS if isinstance(data.get(k), list)), None)
            if inner is not None:
                data = inner
            elif all(isinstance(v, str) for v in data.values()):
                data = [{"question_id": k, "question": v} for k, v in data.items()]
            else:
                raise ValueError(f"无法识别的问题清单结构，顶层键：{list(data)[:10]}")
    out = []
    for i, q in enumerate(data, 1):
        if isinstance(q, str):
            m = re.match(r"^\s*(q_\d+|Q\d+|\d+)\s*[:：.、)）]\s*(.+)$", q)
            qid, qtext = (m.group(1), m.group(2)) if m else (None, q.strip())
            if qid and qid.isdigit():
                qid = None
        else:
            qid = next((str(q[k]) for k in _ID_KEYS if q.get(k) not in (None, "")), None)
            qtext = next((str(q[k]) for k in _TEXT_KEYS if q.get(k)), "")
        if not qtext.strip():
            raise ValueError(f"第 {i} 个问题没有问题文本：{str(q)[:100]}")
        out.append({"question_id": qid or f"q_{i:03d}", "question": qtext.strip()})
    if len({q["question_id"] for q in out}) != len(out):
        raise ValueError("问题清单中题号重复")
    return out


def load_questions(topic_dir: Path, qfile: str | None = None) -> List[Dict]:
    src = Path(qfile) if qfile else find_question_file(topic_dir)
    if src is None or not src.exists():
        raise FileNotFoundError(f"{topic_dir} 下没有问题清单（questions.json 等），可用 --questions 指定")
    return parse_questions(src.read_text(encoding="utf-8"), src.suffix.lower(), topic_dir.name)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("topic_dir")
    ap.add_argument("out_dir")
    ap.add_argument("--questions")
    ap.add_argument("--screen", default="all", choices=["all", "topk"])
    a = ap.parse_args()
    td = Path(a.topic_dir)
    TopicRun(td, load_questions(td, a.questions), a.screen).run(Path(a.out_dir))
