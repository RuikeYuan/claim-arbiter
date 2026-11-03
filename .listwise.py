"""Offline listwise evidence-selection experiment over existing run candidates."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from rank_bm25 import BM25Okapi

from duozhi.corpus import tokenize
from duozhi.llm import get_llm

DATA_ROOT = Path("data") / "样例集-拓尔思-20261012"
DEFAULT_RUN_ROOT = Path("runs") / "d-v28"
CANDIDATE_K = 80

PROMPT = """你是证据编辑。请针对问题和待验证结论，从候选段落中挑选最值得引用的证据。

问题：{question}
待验证结论：{conclusion}

请从最多 {k} 条的预算中选证，不必凑满。优先覆盖：
- 直接支撑结论核心事实的证据；
- 结论提及、排除或区分的竞争说法/不同口径的直接证据；
- 能确定关键数字、时间、主体、地点、程序记录或因果判断的原始证据。
优先原始、权威、信息完整的来源；排除背景、评论、重复转述和只与专题相关但不回答本题的段落。

硬性要求：
- 只从候选列表中选择 ID，必须逐字复制 ID；不得编造、改写或补全 ID；
- 按引用价值从高到低排序；同一事实的重复段落最多选一条；
- 只返回 JSON，不要任何解释文字；
- JSON 结构必须严格为：{{"picks":["C001", "C002", ...]}}
- 若没有合适项，返回：{{"picks":[]}}
"""


def paragraph_key(item: dict) -> tuple[str, str]:
    return item["doc_id"], item["para_id"]


def read_array(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise TypeError(f"{path}: expected a JSON array")
    return data


def score(predicted: set[tuple[str, str]], gold: set[tuple[str, str]]) -> dict:
    hit = len(predicted & gold)
    precision = hit / len(predicted) if predicted else 0.0
    recall = hit / len(gold) if gold else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "predicted": len(predicted),
        "gold": len(gold),
        "hit": hit,
        "P": round(precision, 3),
        "R": round(recall, 3),
        "F1": round(f1, 3),
    }


def rank_candidates(
    question: dict,
    conclusion: str,
    pool: list[dict],
) -> list[dict]:
    bm25 = BM25Okapi([
        tokenize(f"{item.get('fact_des', '')} {item.get('quote', '')}")
        for item in pool
    ])
    query = f"{question['question']} {conclusion}"
    scores = bm25.get_scores(tokenize(query))
    indices = sorted(range(len(pool)), key=lambda i: (-float(scores[i]), i))
    return [pool[i] for i in indices[:CANDIDATE_K]]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--top-k", type=int, default=8, help="Maximum references per question")
    parser.add_argument("--topic", help="Run one exact topic name")
    parser.add_argument(
        "--run-root",
        type=Path,
        default=DEFAULT_RUN_ROOT,
        help="Run directory containing topic outputs",
    )
    parser.add_argument(
        "--attempts",
        type=int,
        default=1,
        help="API attempts per question; stop early on persistent errors",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate inputs and report calls without using the API",
    )
    args = parser.parse_args()
    if args.top_k < 1:
        parser.error("--top-k must be positive")
    if args.attempts < 1:
        parser.error("--attempts must be positive")

    topic_dirs = sorted(
        path for path in DATA_ROOT.iterdir()
        if path.is_dir()
        and (path / "evidence_samples.json").exists()
        and (args.run_root / path.name / "evidence_candidates.json").exists()
    )
    if not topic_dirs:
        raise FileNotFoundError(f"No matching topics under {DATA_ROOT} and {args.run_root}")
    if args.topic:
        topic_dirs = [path for path in topic_dirs if path.name == args.topic]
        if not topic_dirs:
            raise ValueError(f"Unknown topic {args.topic!r} in {DATA_ROOT}")

    topic_inputs = {}
    planned_calls = 0
    coverage_hits = 0
    coverage_gold = 0
    question_count = 0

    for topic_dir in topic_dirs:
        run_dir = args.run_root / topic_dir.name
        gold_items = read_array(topic_dir / "evidence_samples.json")
        questions = read_array(topic_dir / "conclusions.json")
        run_questions = read_array(run_dir / "conclusions.json")
        candidates = read_array(run_dir / "evidence_candidates.json")
        current_items = read_array(run_dir / "evidence.json")

        gold = {paragraph_key(item) for item in gold_items if item.get("para_id")}
        run_by_q = {item["question_id"]: item for item in run_questions}
        candidates_by_q: dict[str, dict[tuple[str, str], dict]] = {}
        for item in candidates:
            candidates_by_q.setdefault(item["question_id"], {}).setdefault(
                paragraph_key(item), item
            )

        ranked_by_q = {}
        for question in questions:
            qid = question["question_id"]
            if qid not in run_by_q:
                raise ValueError(f"{topic_dir.name}/{qid}: missing system conclusion")
            pool = list(candidates_by_q.get(qid, {}).values())
            if not pool:
                raise ValueError(f"{topic_dir.name}/{qid}: no candidate paragraphs")
            ranked = rank_candidates(
                question,
                run_by_q[qid].get("conclusion", ""),
                pool,
            )
            ranked_by_q[qid] = ranked
            coverage_hits += len({paragraph_key(item) for item in ranked} & gold)
            coverage_gold += len(set(candidates_by_q[qid]) & gold)

        topic_inputs[topic_dir.name] = {
            "directory": topic_dir,
            "gold": gold,
            "questions": questions,
            "run_by_q": run_by_q,
            "candidates_by_q": candidates_by_q,
            "ranked_by_q": ranked_by_q,
            "current": {
                paragraph_key(item) for item in current_items if item.get("para_id")
            },
            "candidate_count": len(candidates),
        }
        planned_calls += len(questions)
        question_count += len(questions)

    if args.dry_run:
        coverage = coverage_hits / coverage_gold if coverage_gold else 0.0
        print(
            f"Dry run: {len(topic_dirs)} topics; {question_count} questions; "
            f"{planned_calls} listwise calls; BM25 top-{CANDIDATE_K} "
            f"question-counted gold coverage {coverage_hits}/{coverage_gold} "
            f"({coverage:.1%})"
        )
        return

    llm = get_llm("selector")
    results = {
        "settings": {
            "data_root": str(DATA_ROOT),
            "run_root": str(args.run_root),
            "candidate_top_k": CANDIDATE_K,
            "selection_strategy": "one listwise ranking over BM25 top-80 per question",
            "final_top_k_per_question": args.top_k,
            "attempts_per_question": args.attempts,
            "model": llm.model,
            "planned_calls": planned_calls,
        },
        "topics": {},
    }
    totals = {
        name: {"hit": 0, "predicted": 0, "gold": 0}
        for name in ("listwise", "current")
    }

    for topic_name, data in topic_inputs.items():
        selected_by_q = {}
        prefilter_hits = 0
        print(f"{topic_name}: calling {len(data['questions'])} listwise rankings", flush=True)

        for question in data["questions"]:
            qid = question["question_id"]
            ranked = data["ranked_by_q"][qid]
            prefilter_hits += len({paragraph_key(item) for item in ranked} & data["gold"])
            alias_to_key = {
                f"C{index + 1:03d}": paragraph_key(item)
                for index, item in enumerate(ranked)
            }
            body = "\n\n".join(
                f"[C{index + 1:03d}] 摘要：{(item.get('fact_des') or '')[:180]}\n"
                f"原文：{(item.get('quote') or '')[:500]}"
                for index, item in enumerate(ranked)
            )
            prompt = PROMPT.format(
                question=question["question"],
                conclusion=data["run_by_q"][qid].get("conclusion", ""),
                k=args.top_k,
            )
            user = f"候选段落（ID 必须原样复制）：\n{body}"
            response = llm.json(
                "listwise-v2",
                prompt,
                user,
                retries=args.attempts,
            )
            picks = response.get("picks") if isinstance(response, dict) else None
            if not isinstance(picks, list):
                raise ValueError(f"{topic_name}/{qid}: response has no picks list")

            ordered = []
            seen = set()
            for pick in picks:
                candidate_id = pick.get("id") if isinstance(pick, dict) else pick
                if not isinstance(candidate_id, str) or candidate_id not in alias_to_key:
                    print(
                        f"Warning: {topic_name}/{qid}: ignoring invalid candidate id {pick!r}",
                        file=sys.stderr,
                    )
                    continue
                key = alias_to_key[candidate_id]
                if key not in seen:
                    seen.add(key)
                    ordered.append(key)
                if len(ordered) >= args.top_k:
                    break
            selected_by_q[qid] = ordered

        selected = set().union(*(set(items) for items in selected_by_q.values()))
        per_question = {}
        for question in data["questions"]:
            qid = question["question_id"]
            question_selected = set(selected_by_q[qid])
            candidate_keys = set(data["candidates_by_q"].get(qid, {}))
            per_question[qid] = {
                "selected": len(question_selected),
                "gold_in_candidates": len(candidate_keys & data["gold"]),
                "hits": len(question_selected & data["gold"]),
                "selected_ids": [
                    f"{doc_id}|{para_id}"
                    for doc_id, para_id in selected_by_q[qid]
                ],
            }

        topic_result = {
            "candidate_records": data["candidate_count"],
            "unique_candidate_question_paragraphs": sum(
                map(len, data["candidates_by_q"].values())
            ),
            "bm25_top80_gold_hits_question_counted": prefilter_hits,
            "bm25_top80_gold_total_question_counted": sum(
                len(set(by_q) & data["gold"])
                for by_q in data["candidates_by_q"].values()
            ),
            "selected": score(selected, data["gold"]),
            "current": score(data["current"], data["gold"]),
            "per_question": per_question,
        }
        results["topics"][topic_name] = topic_result
        for name in ("listwise", "current"):
            result = topic_result["selected" if name == "listwise" else "current"]
            for key in ("hit", "predicted", "gold"):
                totals[name][key] += result[key]
        print(
            f"{topic_name}: listwise {topic_result['selected']} "
            f"current {topic_result['current']}"
        )

    results["overall"] = {}
    for name, counts in totals.items():
        precision = counts["hit"] / counts["predicted"] if counts["predicted"] else 0.0
        recall = counts["hit"] / counts["gold"] if counts["gold"] else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        results["overall"][name] = {
            **counts,
            "P": round(precision, 3),
            "R": round(recall, 3),
            "F1": round(f1, 3),
        }

    out_path = args.run_root / "listwise_eval.json"
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nOverall listwise: {results['overall']['listwise']}")
    print(f"Overall current:  {results['overall']['current']}")
    print(f"Saved: {out_path}")


if __name__ == "__main__":
    main()
