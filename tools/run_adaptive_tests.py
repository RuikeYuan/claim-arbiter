"""运行官方 4 个测试专题（自适应证据容量版），并生成对比与提交包。"""
import os
import sys
import time
import json
from pathlib import Path

# 添加项目根目录到 sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# 确保 UTF-8 输出
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

from duozhi.pipeline import TopicRun, load_questions
from duozhi import package

DATA_DIR = Path("data/测试集")
OUT_DIR = Path("runs/official-test-adaptive")
OLD_DIR = Path("runs/official-test-1")

TOPICS = [
    "山西留神峪煤矿爆炸事故",
    "宁波医疗事故争议",
    "韩杰医疗事故案",
    "黄天鹅鸡蛋角黄素争议",
]

def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    
    print("=" * 60)
    print("开始执行 4 个官方测试专题评测（自适应证据容量机制）")
    print(f"数据源: {DATA_DIR.resolve()}")
    print(f"输出目录: {OUT_DIR.resolve()}")
    print("=" * 60)
    
    results = {}
    for i, tname in enumerate(TOPICS, 1):
        td = DATA_DIR / tname
        od = OUT_DIR / tname
        if not td.exists():
            print(f"[{i}/{len(TOPICS)}] 警告：专题目录不存在 {td}")
            continue
            
        print(f"\n[{i}/{len(TOPICS)}] >>> 正在运行专题: {tname} ...")
        t_topic = time.time()
        try:
            qs = load_questions(td)
            print(f"    包含 {len(qs)} 个问题")
            tr = TopicRun(td, qs, screen_mode="all")
            tr.run(od)
            cost = time.time() - t_topic
            print(f"    ✓ 专题 {tname} 运行完成，耗时 {cost:.1f} 秒")
        except Exception as e:
            print(f"    ✗ 专题 {tname} 运行失败: {e}")
            import traceback
            traceback.print_exc()

    # 打包与完整性验证
    print("\n" + "=" * 60)
    print("开始验证并生成官方提交 ZIP 包...")
    zip_path = OUT_DIR / "提交-official-test-adaptive.zip"
    code = package.main(DATA_DIR, OUT_DIR, zip_path)
    
    # 对比新旧证据数量
    print("\n" + "=" * 60)
    print("【新旧版本证据选择数量对比 (固定上限 8 vs 自适应容量)】")
    print("-" * 60)
    print(f"{'专题':<12} | {'QID':<5} | {'旧版(支撑/冲突)':<15} | {'自适应版(支撑/冲突)':<18} | {'变化说明'}")
    print("-" * 60)
    
    for tname in TOPICS:
        old_ans_file = OLD_DIR / tname / "answers.json"
        new_ans_file = OUT_DIR / tname / "answers.json"
        
        old_data = {}
        new_data = {}
        if old_ans_file.exists():
            with open(old_ans_file, "r", encoding="utf-8") as f:
                old_data = {q["question_id"]: q for q in json.load(f)}
        if new_ans_file.exists():
            with open(new_ans_file, "r", encoding="utf-8") as f:
                new_data = {q["question_id"]: q for q in json.load(f)}
                
        for qid, nq in new_data.items():
            n_sup = len(nq.get("supporting_evidence") or [])
            n_conf = len(nq.get("conflicting_evidence") or [])
            
            oq = old_data.get(qid, {})
            o_sup = len(oq.get("supporting_evidence") or [])
            o_conf = len(oq.get("conflicting_evidence") or [])
            
            diff_sup = n_sup - o_sup
            diff_conf = n_conf - o_conf
            note = []
            if n_sup < o_sup:
                note.append(f"支撑精简-{abs(diff_sup)}")
            elif n_sup > o_sup:
                note.append(f"支撑扩充+{diff_sup}")
            else:
                note.append("支撑持平")
                
            if n_conf < o_conf:
                note.append(f"冲突精简-{abs(diff_conf)}")
            elif n_conf > o_conf:
                note.append(f"冲突扩充+{diff_conf}")
            else:
                note.append("冲突持平")
                
            note_str = "，".join(note)
            print(f"{tname[:10]:<12} | {qid:<5} | {f'{o_sup} / {o_conf}':<15} | {f'{n_sup} / {n_conf}':<18} | {note_str}")

    print("-" * 60)
    print(f"总计耗时: {time.time() - t0:.1f} 秒")
    print(f"打包结果代码: {code}")

if __name__ == "__main__":
    main()
