"""
裁判一致性（e4，零 API）：比较两份判定的一致率、Cohen's κ（多类）与混淆矩阵。

用法：
  python -m duozhi.eval.judge_agreement <a.json> <b.json> [--out <json>]
      比较两份 conclusion_judge.json（[{topic, question_id, label, ...}]），按 (topic, question_id) 对齐
  python -m duozhi.eval.judge_agreement --human <抽查表.csv> [--out <json>]
      比较抽查表（utf-8-sig 编码）里"模型判定"与"人工判定"两列，只统计人工判定非空的行

怎样得到"第二裁判"的判定（本模块不调用任何 API，下面是手动步骤）：
  duozhi.eval.conclusion 里写死了 get_llm("judge")。get_llm(角色) 按角色名读取
  DUOZHI_<角色>_MODEL / _BASE_URL / _API_KEY / _EXTRA / _MAX_TOKENS / _RPM，没设的回落到 DUOZHI_LLM_*；
  只给 BASE_URL、不给 API_KEY 时，按端点找 .env.local 里对应厂商的 DUOZHI_KEY_<厂商>。
  缓存键含模型名，换了模型不会命中第一位裁判的缓存。
  conclusion 把结果写到 <运行输出根目录>/conclusion_judge.json 并覆盖旧文件，所以：
    1. 第一裁判（现有配置）跑完后，把 runs/X/conclusion_judge.json 改名为 conclusion_judge.A.json
    2. 用单独的角色名（如 JUDGE2）配另一家模型，写进当前 shell 或 .env.local，例如智谱：
         DUOZHI_JUDGE2_BASE_URL=https://open.bigmodel.cn/api/paas/v4/
         DUOZHI_JUDGE2_MODEL=glm-4.5-flash
         DUOZHI_JUDGE2_EXTRA={}            （显式写 {}，免得回落到 DUOZHI_LLM_EXTRA 里别家厂商的参数）
         DUOZHI_JUDGE2_MAX_TOKENS=8192     （按 model_config.PROVIDERS 里该厂商的上限填）
       Key 用 DUOZHI_JUDGE2_API_KEY，或沿用 .env.local 里已有的 DUOZHI_KEY_ZHIPU。
       不改 conclusion.py 的话，启动时把它的 get_llm 换成取 JUDGE2 的版本：
         python -c "import sys, duozhi.llm as L, duozhi.eval.conclusion as C; C.get_llm = lambda r=None: L.get_llm('judge2'); C.main(sys.argv[1], sys.argv[2])" <样例集根目录> runs/X
       （也可以不用新角色名，临时改 DUOZHI_JUDGE_BASE_URL / _MODEL / _EXTRA 后照常运行 duozhi.eval.conclusion）
    3. 把新的 conclusion_judge.json 改名为 conclusion_judge.B.json，然后
         python -m duozhi.eval.judge_agreement runs/X/conclusion_judge.A.json runs/X/conclusion_judge.B.json
  JUDGE2 不在操作台「模型配置」的角色表（model_config.ROLES）里，只能用环境变量配。
  两位裁判必须判同一份运行输出才算裁判间一致性；拿两次不同运行各自的判定来比，只反映系统输出变了多少。
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from duozhi.eval.stats import fmt_ci, wilson

# 已知标签的展示顺序（结论三档、证据有效性三档），其余标签按字典序排在后面
LABEL_ORDER = ["一致", "部分一致", "不一致", "valid", "partial", "invalid"]
HUMAN_COLS = ("模型判定", "人工判定")
Pair = Tuple[str, str]


def _norm(x) -> Optional[str]:
    s = "" if x is None else str(x).strip()
    return s or None


def label_order(pairs: List[Pair]) -> List[str]:
    seen = {x for p in pairs for x in p}
    return [x for x in LABEL_ORDER if x in seen] + sorted(seen - set(LABEL_ORDER))


def confusion(pairs: List[Pair], labels: List[str]) -> List[List[int]]:
    """行 = 甲方标签，列 = 乙方标签"""
    idx = {x: i for i, x in enumerate(labels)}
    m = [[0] * len(labels) for _ in labels]
    for a, b in pairs:
        m[idx[a]][idx[b]] += 1
    return m


def kappa(matrix: List[List[int]]) -> Optional[float]:
    """多类 Cohen's κ = (po - pe) / (1 - pe)。双方都只用了同一个类别时 pe = 1，κ 不可定义，返回 None"""
    n = sum(map(sum, matrix))
    if not n:
        return None
    po = sum(matrix[i][i] for i in range(len(matrix))) / n
    rows = [sum(r) for r in matrix]
    cols = [sum(c) for c in zip(*matrix, strict=True)]
    pe = sum(r * c for r, c in zip(rows, cols, strict=True)) / (n * n)
    if pe >= 1:
        return None
    return (po - pe) / (1 - pe)


def _kappa_ci(matrix: List[List[int]], k: Optional[float]) -> Optional[List[float]]:
    """κ 的近似 95% 区间（大样本近似 se = sqrt(po(1-po)/n)/(1-pe)），小样本只作量级参考"""
    n = sum(map(sum, matrix))
    if k is None or not n:
        return None
    po = sum(matrix[i][i] for i in range(len(matrix))) / n
    rows = [sum(r) for r in matrix]
    cols = [sum(c) for c in zip(*matrix, strict=True)]
    pe = sum(r * c for r, c in zip(rows, cols, strict=True)) / (n * n)
    se = math.sqrt(po * (1 - po) / n) / (1 - pe)
    return [round(max(-1.0, k - 1.96 * se), 3), round(min(1.0, k + 1.96 * se), 3)]


def agreement(pairs: List[Pair]) -> dict:
    labels = label_order(pairs)
    m = confusion(pairs, labels)
    n, agree = len(pairs), sum(a == b for a, b in pairs)
    k = kappa(m)
    return {
        "n": n,
        "agree": agree,
        "agreement": round(agree / n, 3) if n else None,
        "agreement_ci95": wilson(agree, n),
        "kappa": round(k, 3) if k is not None else None,
        "kappa_ci95_approx": _kappa_ci(m, k),
        "labels": labels,
        "confusion": m,
    }


def _judge_rows(path: Path) -> Dict[Tuple[str, str], Optional[str]]:
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    return {(r.get("topic"), r.get("question_id")): _norm(r.get("label")) for r in rows}


def compare_json(a: Path, b: Path) -> dict:
    """两份 conclusion_judge.json 按 (topic, question_id) 对齐比较"""
    ra, rb = _judge_rows(a), _judge_rows(b)
    common = [k for k in ra if k in rb]
    pairs, keys, no_label = [], [], []
    for k in common:
        if ra[k] is None or rb[k] is None:
            no_label.append(list(k))
            continue
        pairs.append((ra[k], rb[k]))
        keys.append(k)
    rep = agreement(pairs)
    rep.update(
        {
            "mode": "json",
            "a": str(a),
            "b": str(b),
            "only_in_a": [list(k) for k in ra if k not in rb],
            "only_in_b": [list(k) for k in rb if k not in ra],
            "skipped_no_label": no_label,
            "disagreements": [
                {"topic": k[0], "question_id": k[1], "a": x, "b": y}
                for k, (x, y) in zip(keys, pairs, strict=True)
                if x != y
            ],
            "note": "两份判定须针对同一份运行输出，才是裁判间一致性；否则只是两轮系统输出各自的判定对比",
        }
    )
    return rep


def compare_human(path: Path, col_a: str = HUMAN_COLS[0], col_b: str = HUMAN_COLS[1]) -> dict:
    """抽查表：只统计人工判定非空的行；模型判定为空的行跳过并计数"""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    pairs, cats, dis, skipped = [], [], [], 0
    for r in rows:
        h, m = _norm(r.get(col_b)), _norm(r.get(col_a))
        if h is None:
            continue
        if m is None:
            skipped += 1
            continue
        pairs.append((m, h))
        cats.append(r.get("类别") or "")
        if m != h:
            dis.append({k: r.get(k) for k in ("专题", "题号", "类别", "fact_id")} | {"模型": m, "人工": h})
    rep = agreement(pairs)
    by_cat = {}
    for c in sorted(set(cats)):
        sub = [p for p, x in zip(pairs, cats, strict=True) if x == c]
        by_cat[c] = {"n": len(sub), "agree": sum(a == b for a, b in sub)}
    rep.update(
        {
            "mode": "human",
            "csv": str(path),
            "columns": [col_a, col_b],
            "rows_total": len(rows),
            "skipped_model_empty": skipped,
            "by_category": by_cat,
            "disagreements": dis,
        }
    )
    return rep


def print_report(rep: dict, name_a: str = "甲", name_b: str = "乙") -> None:
    n = rep["n"]
    if rep["mode"] == "human":
        print(f"抽查表 {rep['csv']}：共 {rep['rows_total']} 行，人工判定非空且模型判定非空 {n} 行")
    else:
        print(f"甲 = {rep['a']}\n乙 = {rep['b']}")
        print(
            f"对齐 {n} 题；仅甲有 {len(rep['only_in_a'])}，仅乙有 {len(rep['only_in_b'])}，缺标签 {len(rep['skipped_no_label'])}"
        )
    if not n:
        print("没有可比较的行")
        return
    k, kci = rep["kappa"], rep["kappa_ci95_approx"]
    print(f"一致率 {rep['agree']}/{n} = {rep['agreement']:.1%}，95% 区间 {fmt_ci(rep['agreement_ci95'])}")
    print(
        f"Cohen's κ = {k:.3f}，近似 95% 区间 [{kci[0]:.3f}, {kci[1]:.3f}]"
        if k is not None
        else "Cohen's κ 不可定义（双方都只用了同一个类别）"
    )
    labels, w = rep["labels"], max(6, *(len(x) * 2 for x in rep["labels"]))
    print(f"混淆矩阵（行 = {name_a}，列 = {name_b}）")
    print(" " * w + "".join(f"{x:>{w}}" for x in labels))
    for x, row in zip(labels, rep["confusion"], strict=True):
        print(f"{x:<{w}}" + "".join(f"{v:>{w}}" for v in row))
    for c, s in (rep.get("by_category") or {}).items():
        print(f"  类别 {c or '（空）'}：{s['agree']}/{s['n']} 一致")
    for d in rep["disagreements"][:20]:
        print("  不一致：", json.dumps(d, ensure_ascii=False))
    if rep.get("note"):
        print(f"注意：{rep['note']}")


def main(argv: Optional[List[str]] = None) -> dict:
    ap = argparse.ArgumentParser(description="裁判一致性：一致率、Cohen's κ、混淆矩阵（零 API）")
    ap.add_argument("files", nargs="*", help="两份 conclusion_judge.json")
    ap.add_argument("--human", help="抽查表 csv：比较 模型判定 与 人工判定 两列")
    ap.add_argument("--out", help="把结果另存为 json")
    a = ap.parse_args(argv)
    if a.human:
        rep = compare_human(Path(a.human))
        print_report(rep, "模型判定", "人工判定")
    elif len(a.files) == 2:
        rep = compare_json(Path(a.files[0]), Path(a.files[1]))
        print_report(rep)
    else:
        ap.error("需要两份判定 json，或 --human <抽查表.csv>")
    if a.out:
        Path(a.out).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"已写入 {a.out}")
    return rep


if __name__ == "__main__":
    main()
