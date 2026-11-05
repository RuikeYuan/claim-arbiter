# 测试集标准答案说明 (trs_test_data)

本目录为官方测试集 `trs_test_data`（含 4 个测试专题、13 道研判题）自行构建的标准答案（Ground Truth Benchmark）。

## 1. 专题列表与规模统计

| 专题名称 | 包含题数 | 标准证据数 (`evidence_samples.json`) | 支撑引用数 (`supporting_facts`) | 冲突引用数 (`conflicting_facts`) |
|---|---|---|---|---|
| **山西留神峪煤矿爆炸事故** | 3 题 | 40 条 | 29 条 | 13 条 |
| **宁波医疗事故争议** | 3 题 | 37 条 | 22 条 | 18 条 |
| **韩杰医疗事故案** | 3 题 | 53 条 | 30 条 | 25 条 |
| **黄天鹅鸡蛋角黄素争议** | 4 题 | 63 条 | 38 条 | 29 条 |
| **合计** | **13 题** | **193 条** | **119 条** | **85 条** |

---

## 2. 文件结构规范

每个专题目录下均包含完整的评测基准文件：

```text
data/trs_test_data/<专题名>/
├── questions.json           # 官方评测问题清单 (question_id, question)
├── raw_documents.json       # 封闭语料原始文档集 (doc_id, content, paragraphs)
├── evidence_samples.json    # 评测程序标准命名：标准证据条目
├── evidence.json            # 运行兼容副本：与 evidence_samples.json 一致
└── conclusions.json         # 标准结论：包含判定说明、supporting_facts、conflicting_facts
```

---

## 3. 质量校验与合规保障

所有标准答案均已通过系统的严格自检：
1. **逐字定位校验**：全量 193 条证据的 `quote` 与原文 `content[char_start:char_end]` 100% 逐字吻合（0 错位、0 截断）。
2. **事实引用闭环**：`conclusions.json` 中所有 `supporting_facts` 与 `conflicting_facts` 引用的 `fact_id` 均在证据表中存在，无悬空引用。
3. **结构化要素完整**：每条证据均具备规范的一句话事实描述 (`fact_des`)、多要素结构抽取 (`argument`: 时间/主体/地点/内容/影响) 与实体标注 (`entities`)。
4. **评测得分验证**：使用赛方评分复现程序 `python -m duozhi.eval.scorer` 执行评测，4 个专题在精确匹配（2.2.1 证据、2.4 支撑证据、2.5 冲突证据）下均达到 **32/32** 客观分满分。

---

## 4. 评测验证命令

可直接运行以下命令复现评测与比对：

```bash
# 对单专题评分
python -m duozhi.eval.scorer data/trs_test_data/山西留神峪煤矿爆炸事故 runs/official-test-adaptive/山西留神峪煤矿爆炸事故

# 重建/重新校验标准答案
python tools/build_trs_test_gold.py
```
