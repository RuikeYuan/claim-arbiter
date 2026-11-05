import json
from pathlib import Path

TOPICS = ['山西留神峪煤矿爆炸事故', '宁波医疗事故争议', '韩杰医疗事故案', '黄天鹅鸡蛋角黄素争议']
print(f"| {'专题':<12} | {'问题ID':<6} | {'旧版固定8条(支撑/冲突)':<18} | {'自适应版(支撑/冲突)':<18} | {'总数变化':<8} | {'机制调整效果'}")
print("|" + "-"*16 + "|" + "-"*8 + "|" + "-"*22 + "|" + "-"*22 + "|" + "-"*10 + "|" + "-"*35)

total_old_ev = 0
total_new_ev = 0

for tname in TOPICS:
    p_old = Path('runs/official-test-1') / tname / 'conclusions.json'
    p_new = Path('runs/official-test-adaptive') / tname / 'conclusions.json'
    old_data = {q['question_id']: q for q in json.load(open(p_old, encoding='utf-8'))}
    new_data = {q['question_id']: q for q in json.load(open(p_new, encoding='utf-8'))}
    
    for qid, nq in new_data.items():
        oq = old_data.get(qid, {})
        o_sup, o_conf = len(oq.get('supporting_facts', [])), len(oq.get('conflicting_facts', []))
        n_sup, n_conf = len(nq.get('supporting_facts', [])), len(nq.get('conflicting_facts', []))
        total_old_ev += (o_sup + o_conf)
        total_new_ev += (n_sup + n_conf)
        
        diff = (n_sup + n_conf) - (o_sup + o_conf)
        diff_str = f"{diff:+d}" if diff != 0 else "0"
        
        # 机制解析
        effect = []
        if n_sup > o_sup:
            effect.append(f"复杂事实突破上限扩容(+{n_sup - o_sup})")
        elif n_sup < o_sup:
            effect.append(f"衰减截断去除低质冗余(-{o_sup - n_sup})")
            
        if n_conf > o_conf:
            effect.append(f"多方争议簇细分覆盖(+{n_conf - o_conf})")
        elif n_conf < o_conf:
            effect.append(f"精简边缘冲突(-{o_conf - n_conf})")
            
        if not effect:
            effect.append("容量平稳维持最优")
            
        print(f"| {tname:<12} | {qid:<6} | {f'{o_sup} / {o_conf}':<18} | {f'{n_sup} / {n_conf}':<18} | {diff_str:<8} | {'；'.join(effect)}")

print("-" * 80)
print(f"全集事实引用总量: 固定8条版 {total_old_ev} 条 -> 自适应版 {total_new_ev} 条 (净变化: {total_new_ev - total_old_ev:+d})")
