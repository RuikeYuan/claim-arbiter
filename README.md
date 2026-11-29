---
title: Claim Arbiter
emoji: ⚖️
colorFrom: indigo
colorTo: blue
sdk: gradio
app_file: app.py
pinned: false
---

# claim-arbiter：多智能体可信研判与证据链溯源

> **2026 怀柔科学城 AI for Science · OPC 创新挑战赛**  
> **赛题**：“揭榜挂帅”赛道 · 拓尔思榜：多智能体可信研判与证据链溯源  
> **申报单位**：北京和润诚科技有限公司  
> **参赛团队**：`claim-arbiter`  
> **项目组成员与分工**：  
> - **年志君**（方案与研判 · 答辩主讲）：九角色流水线、四级仲裁、口径对齐  
> - **袁瑞柯**（工程与演示 · 现场保障）：离线演示服务、六幕前端面板、哈希链审计与现场保障  
> - **秦祉霈**（评测与数据 · 指标复算）：语料清洗与标注、受控消融评测、指标复算与报表  

在封闭语料内对争议说法做多智能体研判，输出段落级可溯源的证据链、结论、置信度、冲突消解与因果解释。
多智能体协作思路参考开源项目 BettaFish（论坛式交叉讨论），代码为独立实现。代码包名为 `duozhi`。

## 流水线

```
问题解析 → 段落初筛(逐段对"说法"判定) → 结构化抽取 → 同源聚类
  → 辩护人(每个说法一个) → 核查员 → [第三方智能体，经 MCP / HTTP 接入] → 仲裁者 → 结论数字回查
  → 说法映射为支撑/冲突 → 置信度 / 冲突消解 / 因果 / 推理图
全过程（每次智能体调用、输出文件摘要）写入哈希链审计日志 audit.jsonl，可校验是否被篡改
```

## 目录结构

```
claim-arbiter/
├── duozhi/                  主程序（包名）
│   ├── pipeline.py          单专题流水线：解析→初筛→抽取→辩护→核查→仲裁→挑选→精选→审校→组装
│   ├── prompts.py           各智能体提示词
│   ├── llm.py               OpenAI 兼容客户端：按角色配置模型、JSON 修复、重试、磁盘缓存、调用钩子
│   ├── model_config.py      按智能体切换 DeepSeek / 智谱 / Google（操作台使用）
│   ├── deterministic.py     同源聚类、置信度公式、数字回查（不依赖大模型，可复算）
│   ├── corpus.py            语料加载、段落切分、BM25
│   ├── package.py           交卷打包与自检
│   ├── audit.py             防篡改审计日志：哈希链 / HMAC 签名、校验
│   ├── agents.py            第三方智能体接入（MCP / HTTP），意见交仲裁者参考
│   ├── mcp.py               最小 MCP 实现（stdio，JSON-RPC 2.0，只用标准库）
│   ├── mcp_server.py        把研判能力作为 MCP 工具对外提供
│   ├── console.py           演示操作台（网页服务）
│   ├── viz.py               研判面板（单文件 HTML）
│   ├── run_all.py           批量运行
│   ├── fake_llm.py          离线假模型（测试用）
│   ├── web/                 操作台与面板的页面
│   └── eval/                自评工具：评分复现、结论一致性、有效率、字段准确率、检索召回实验
├── tools/                   修订版样例生成、自建练习专题下载、第三方智能体示例 demo_agent_mcp.py
├── tests/                   冒烟测试（离线，不需要 Key）
├── docs/                    字段说明、部署说明、智能体接入
├── agents.example.json      第三方智能体登记样例（复制为 agents.json 启用）
├── data/                    样例集（自建练习专题不入库）
├── *.bat                    Windows 一键脚本：console / run / pack / sync / build_practice
└── Dockerfile, docker-compose.yml
```

## 运行

Windows：把 `duozhi/env.local.example` 复制为仓库根目录下的 `.env.local` 并填入 key，然后双击 `run.bat`（样例集已在 `data/` 下）。
同步：双击 `sync.bat`（拉取 → 列出本地改动，输入提交说明确认后提交并推送；直接回车则取消）。
交卷：跑完测试集后双击 `pack.bat`，自检最近一次运行结果（文件齐全、字段与样例一致、quote 可定位、每题有支撑证据）并生成提交压缩包（含 `字段说明.docx`）。

命令行：

```bash
pip install -r requirements.txt
export DUOZHI_LLM_API_KEY=sk-...
export DUOZHI_LLM_BASE_URL=https://api.deepseek.com      # 或其他 OpenAI 兼容端点
export DUOZHI_LLM_MODEL=deepseek-flash
python -m duozhi.run_all <样例集目录> runs/v1              # 全部专题
python -m duozhi.run_all <样例集目录> runs/v1 --only 刘翔   # 单个专题
python -m duozhi.run_all <样例集目录> runs/v1 --screen topk # 先用 BM25 缩小候选再初筛（省钱，召回会降）
DUOZHI_LLM_FAKE=1 python -m duozhi.run_all ...             # 离线管道自测
```

正式测试集：`python -m duozhi.pipeline <专题目录> <输出目录> --questions questions.json`

## 演示操作台

双击 `console.bat`（或 `python -m duozhi.console`），浏览器自动打开 http://127.0.0.1:8765 。

- 左侧勾选专题（自动列出 `data/` 下所有含 raw_documents.json 的目录），也可直接上传 raw_documents.json + 问题文件
- 选「多智能体协同」或「单智能体基线」，点开始研判
- 中间是智能体流程图与事件流：每次模型调用实时出现，点开看完整输入（提示词、材料）与输出 JSON
- 右侧逐题出现结论、置信度与计算式；完成后可打开研判面板、下载提交包（自动自检）、对照标准答案评分
- 顶部显示调用次数、缓存命中、token 与按当前时段估算的费用；相同输入命中缓存，重跑不计费
- 右上角「模型配置」：每个智能体单独选厂商与模型。国内 DeepSeek / 智谱 / 通义千问 / Kimi / 豆包 / 腾讯混元 / 百度千帆 / MiniMax / 硅基流动，国外 OpenAI / Anthropic Claude / Google Gemini / OpenRouter，本地 Ollama，以及任何 OpenAI 兼容端点（自定义地址）；可逐家测试连接，勾选「保存到本机」写入 `.env.local`，重启后自动生效
- 参数：`--data <数据目录>`、`--port 8765`、`--host 0.0.0.0`（局域网内其他电脑访问）

## 测试

```bash
python -m unittest discover tests   # 离线冒烟测试，不需要 API Key
ruff check . && ruff format --check .   # 代码规范
```

## 第三方智能体接入与审计（加分项）

见 [docs/智能体接入.md](docs/智能体接入.md)。

```bash
copy agents.example.json agents.json        # 启用示例第三方智能体（来源独立性审计员，MCP）
python -m duozhi.mcp_server                 # 本系统作为 MCP 服务器，供其他智能体调用
python -m duozhi.audit runs/<运行>/<专题>    # 校验审计哈希链与输出文件
```

## 部署

见 [docs/部署说明.md](docs/部署说明.md)：现场演示用 Windows 原生（`console.bat`），服务器部署用 Docker（`docker compose up -d --build`，必须设置访问密码 `DUOZHI_CONSOLE_PASSWORD`）。

## 可视化与全景看板

```bash
python -m duozhi.viz <样例集或测试集根目录> <运行输出根目录>    # 生成 <运行输出根目录>/panel.html，浏览器直接打开
```

推理图（结论 → 口径组中间结论 → 说法裁决 → 证据，标注冲突点与消解类型，悬停高亮整条推理链）；结论 → 证据 → 原文高亮下钻；
多智能体协同流程与完整推理轨迹（辩护人、核查员、仲裁者、证据挑选员、审校员）；冲突消解（含少数意见、重启条件）与因果；
人工调整证据归属、来源等级、陈述完整度、改判说法裁决、修改结论（自动数字回查）或驳回审校风险后，置信度按与系统相同的公式即时重算，可导出修改结果。
地址栏可直达：`panel.html#topic=0&q=1&tab=trace`（tab 取 graph / ev / trace / res / causal / conf）。

- **指标改进全景看板**：面向研发治理与答辩备答，见 [docs/指标改进全景看板.html](docs/指标改进全景看板.html)（同名 [docs/claim-arbiter_ponyo_board.html](docs/claim-arbiter_ponyo_board.html)），包含两把尺子指标体检、44 项技术改进 Checklist（支持本地持久化勾选）与 23 项通俗术语表，浏览器双击直接打开。

## 自评工具

```bash
python -m duozhi.eval.scorer <专题目录> <输出目录> --semantic        # 证据、支撑、冲突（评分标准 2.2.1 / 2.4 / 2.5）
python -m duozhi.eval.conclusion <根目录> <输出根目录>               # 结论一致性（2.3）
python -m duozhi.eval.extra <根目录> <输出根目录>                # 字段准确率、证据确实支撑率、高置信结论正确率
DUOZHI_MODE=single python -m duozhi.run_all ...                  # 单智能体基线
```

### 可靠自评（样例只是参考答案）

```
python tools/revise_samples.py data/样例集-拓尔思-20261012 data/样例集-修订   # 修正引文/文档编号、按原文改结论，附修订记录
python -m duozhi.eval.valid data/样例集-修订 runs/<运行>                         # 有效率 + 召回 + 结论一致性，并生成 抽查表.csv
```
有效率：系统挑出的证据按原文判断是否真的成立（不要求出现在样例里）；抽查表的「人工判定」列留给团队抽查。

## 输出（每个专题）

字段含义见 `docs/字段说明.md`。

`evidence.json` `conclusions.json`（与样例同构）、`confidence.json`、`resolution.json`、`causal.json`、`graph.json`（推理图，供可视化）、`trace.json`（各智能体完整发言，可追溯）。

## 规模

样例 6 个专题全量初筛约 150 万字输入，整轮约 1.5M token；结果有磁盘缓存，改动后续阶段不会重复初筛计费。
