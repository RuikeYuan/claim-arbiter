from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.formatting.rule import CellIsRule
from openpyxl.worksheet.datavalidation import DataValidation

F = "Arial"
hdr_font = Font(name=F, bold=True, color="FFFFFF"); hdr_fill = PatternFill("solid", fgColor="1F4E78")
base = Font(name=F, size=10); bold = Font(name=F, size=10, bold=True); blue = Font(name=F, size=10, color="0000FF")
thin = Side(style="thin", color="BFBFBF"); box = Border(left=thin, right=thin, top=thin, bottom=thin)
wrap = Alignment(wrap_text=True, vertical="top")
center = Alignment(horizontal="center", vertical="top", wrap_text=True)
note = Font(name=F, size=9, color="595959")


def header(ws, row, cols, widths):
    for i, (c, w) in enumerate(zip(cols, widths), 1):
        cell = ws.cell(row=row, column=i, value=c)
        cell.font, cell.fill, cell.border = hdr_font, hdr_fill, box
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = w


RUN_END = "01:36:07"
wb = Workbook()

# ---------------- Sheet 1: 运行进度 ----------------
ws = wb.active; ws.title = "运行进度"
ws["A1"] = "刘翔编制“二选一”事件 · 流水线运行进度"; ws["A1"].font = Font(name=F, size=14, bold=True)
ws["A2"] = "v1 运行：00:10 开始，01:36 全部完成（北京时间）｜模型 glm-5.3-flash（思考强度 low）｜并发 8｜初筛每批约 5000 字｜本次实际消耗 输入 37.9 万 + 输出 68.8 万 token（另有 18 批初筛命中缓存）"
ws["A2"].font = Font(name=F, size=9, italic=True, color="595959")
cols = ["序号", "阶段", "执行角色", "简要逻辑", "状态", "计划调用数", "已完成调用数", "完成率",
        "首次完成时间", "最近完成时间", "失败重试次数", "备注"]
header(ws, 4, cols, [6, 14, 16, 46, 10, 11, 12, 9, 13, 13, 11, 40])
rows = [
    (1, "问题解析", "问题解析员", "把每道争议题拆成 2-5 个互相竞争、可被原文证实或证伪的“说法”，并判定题型与需对齐的口径维度", "已完成", 1, 1, "00:10:04", "00:10:04", 0, "3 道题共拆出 13 个说法（4/5/4）"),
    (2, "段落初筛", "证据初筛员", "全部 372 段按约 5000 字分批，逐段判断与哪个说法相关：主张 / 否定 / 关键限定 / 无关；只与主题相关但未陈述断言的段落不选", "已完成", 18, 18, "00:15:51", "00:51:35", 0, "命中 211 个(问题,段落)对；标准答案约 38 个，初筛偏宽"),
    (3, "结构化抽取", "证据抽取员", "对每个命中段落抽取事实描述、时间/主体/地点/内容/影响/数值口径、实体、来源等级、是否转述；quote 一律取段落原文", "已完成", 36, 36, "00:53:04", "01:07:37", 6, "5 次 JSON 引号格式错误 + 1 次网络中断，均重试成功"),
    (4, "辩护", "辩护人（每个说法 1 个）", "每个辩护人只为自己的说法构建最强论证，只能引用给定证据，并须写明成立的口径限定与自身弱点", "已完成", 13, 13, "01:08:00", RUN_END, 0, "3 题共 13 个辩护人"),
    (5, "核查", "核查员（每题 1 个）", "中立复核：按口径分组（不同口径不算冲突）、识别被后续报道取代的早期说法、同源转载只算一个来源、指出辩护人越权推断", "已完成", 3, 3, "01:11:47", RUN_END, 0, ""),
    (6, "仲裁", "仲裁者（每题 1 个）", "逐个口径组裁决：时效性 / 来源优先级 / 多数投票 / 语义可信度 / 其他；证据不足或口径不可比判“并列不可判定”；写结论、消解理由、少数意见与重启条件", "已完成", 3, 3, "01:14:47", RUN_END, 0, "第 1 题见“第1题结论对比”；各题结果见“得分记录”"),
    (7, "数字回查", "规则检查（非大模型）", "结论中每个数字必须在证据原文或问题中出现，否则打回仲裁者重写一次", "已完成", 3, 3, "01:14:47", RUN_END, 0, "3 题均通过，未触发重写"),
]
r0 = 5
for i, row in enumerate(rows):
    r = r0 + i
    row = row[:7] + (None,) + row[7:]  # 第 8 列“完成率”为公式，占位
    for j, v in enumerate(row, 1):
        c = ws.cell(row=r, column=j, value=v); c.font = base; c.border = box; c.alignment = wrap
    for j in (6, 7, 11):
        ws.cell(row=r, column=j).font = blue; ws.cell(row=r, column=j).alignment = center
    for j in (1, 5, 9, 10):
        ws.cell(row=r, column=j).alignment = center
    c = ws.cell(row=r, column=8, value=f"=IF(F{r}=0,0,G{r}/F{r})"); c.number_format = "0%"; c.alignment = center; c.font = base; c.border = box
rl = r0 + len(rows) - 1
t = rl + 1
ws.cell(row=t, column=2, value="合计").font = bold
for j, col in ((6, "F"), (7, "G"), (11, "K")):
    c = ws.cell(row=t, column=j, value=f"=SUM({col}{r0}:{col}{rl})"); c.font = bold; c.alignment = center
c = ws.cell(row=t, column=8, value=f"=IF(F{t}=0,0,G{t}/F{t})"); c.number_format = "0%"; c.font = bold; c.alignment = center
for j in range(1, 13):
    ws.cell(row=t, column=j).border = box; ws.cell(row=t, column=j).fill = PatternFill("solid", fgColor="F2F2F2")
ws.cell(row=t + 1, column=2, value="已完成阶段数").font = base
ws.cell(row=t + 1, column=4, value=f'=COUNTIF(E{r0}:E{rl},"已完成")&" / "&COUNTA(E{r0}:E{rl})').font = bold
dv = DataValidation(type="list", formula1='"已完成,进行中,未开始,失败"', allow_blank=False)
ws.add_data_validation(dv); dv.add(f"E{r0}:E{rl}")
for val, color in (("已完成", "E2EFDA"), ("进行中", "FFF2CC"), ("失败", "F8CBAD")):
    ws.conditional_formatting.add(f"E{r0}:E{rl}", CellIsRule(operator="equal", formula=[f'"{val}"'], fill=PatternFill("solid", fgColor=color)))
n = t + 3
for line in ["说明：蓝色数字为手工录入（来自运行日志与缓存文件计数），黑色为公式。更新时只需改“状态”“已完成调用数”“失败重试次数”和时间列。",
             "计划调用数：初筛 18 批、抽取 36 批为实际分批数；辩护人 13 = 各题说法数之和；核查与仲裁每题各 1 次；数字回查每题 1 次检查（不调用大模型，触发重写时另计）。",
             "数据来源：云端运行日志 runs_glm53_liuxiang_v5.log 与调用缓存目录 duozhi/.cache 的文件时间戳。"]:
    ws.cell(row=n, column=1, value=line).font = note
    ws.merge_cells(start_row=n, start_column=1, end_row=n, end_column=12); n += 1
ws.freeze_panes = "C5"

# ---------------- Sheet 2: 流程逻辑 ----------------
w2 = wb.create_sheet("流程逻辑")
w2["A1"] = "多智能体可信研判流水线 · 各阶段逻辑说明"; w2["A1"].font = Font(name=F, size=14, bold=True)
cols2 = ["序号", "阶段", "执行角色", "输入", "处理逻辑", "输出", "关键规则 / 约束", "对应评分项", "实现文件"]
header(w2, 3, cols2, [6, 12, 14, 30, 60, 32, 46, 26, 24])
logic = [
    (1, "数据加载", "程序（确定性）", "raw_documents.json：doc_id、正文、段落字符起止位置、发布时间、信源可信度",
     "读取全部文档，按 paragraphs 的 char_start/char_end 从正文截取每个段落，过滤少于 8 字的段落；建立中英文分词的 BM25 索引备用。",
     "段落列表（para_id、原文、标题、发布时间、可信度）",
     "quote 一律按字符位置从原文截取整段，保证 100% 可在原文逐字定位（评分硬约束：无法定位的证据整条不计分）。", "前提条件", "duozhi/corpus.py"),
    (2, "问题解析", "问题解析员（大模型）", "专题名 + 问题清单",
     "判定题型（数值口径 / 归因定性 / 传闻核查 / 原意立场 / 预测待定）；把每题拆成 2-5 个互相竞争的“说法”，每个说法须能被原文证实或证伪；“是否属实”类至少给出“属实”和“不属实或无证据”两个说法；列出需对齐的口径维度（统计主体、范围、时点、称谓、发布方）。",
     "每题的题型、说法列表（A/B/C…）、口径维度",
     "后续判定针对“说法”而非最终结论：支撑/冲突要等结论出来后再映射，否则会把“并列成立”的说法误判为冲突。", "结论正确率 15", "duozhi/prompts.py PARSE_QUESTION"),
    (3, "段落初筛", "证据初筛员（大模型）", "全部问题与说法 + 一批段落（约 5000 字）",
     "逐段判断是否“直接陈述”了能证实或否定某个说法的事实、数字、时间、表态或原话。relation：asserts（主张/支持）、refutes（否定）、context（提供口径/时点/来源等关键限定）；strength：full（完整直接）或 partial（部分）。一个段落可同时关联多题多说法；英文段落同样处理。",
     "命中列表：(问题, 段落, 说法, 关系, 强度, 理由)",
     "“主题相关≠支撑”：只与主题相关但未陈述断言的段落一律不选（评分中此类算误报）。按专题整体一次判 3 题，节省调用。", "证据提取 10 · 支撑 12 · 冲突 13", "duozhi/pipeline.py screen()"),
    (4, "结构化抽取", "证据抽取员（大模型）", "问题 + 命中段落（每次 6 段）",
     "只依据该段原文抽取：fact_des（≤80 字）、argument{时间, 主体, 地点, 内容, 影响, 数值口径}、entities、来源等级（官方程序记录 > 官方表态 > 权威媒体 > 主流媒体 > 匿名信源 > 自媒体转述）、是否转述他源。",
     "证据 JSON 条目",
     "主体要区分发布方与当事方；原文无明确时间则留空；统计型事实必须写明统计主体与范围（如“仅机上”“含失联”）。", "字段准确率 3 · 证据等级加分 2", "duozhi/prompts.py EXTRACT"),
    (5, "同源聚类", "程序（确定性）", "全部证据段落原文",
     "字符 5-gram 重合度（以较短段落为分母）≥ 0.45 的段落用并查集合并为同一簇，识别通稿转载与节选转载。",
     "每条证据的同源簇编号",
     "同一簇只算一个独立来源，多数投票与置信度的“独立来源数”按簇计。", "冲突消解依据 · 置信度", "duozhi/deterministic.py"),
    (6, "辩护", "辩护人（每个说法 1 个）", "问题、全部说法、全部证据（含时间、可信度、等级、同源簇、口径）",
     "每个辩护人只为自己负责的说法构建最强论证，列出关键证据，写明说法在什么口径/时点下成立，并诚实给出最大弱点与自评（strong / moderate / weak / unsupported）。各辩护人并行、互不可见。",
     "论证、关键证据、成立条件、弱点、自评",
     "只能引用给出的证据，不得编造事实或数字。对立立场独立论证，避免单模型“先有结论再找证据”的确认偏差。", "多智能体协同 5", "duozhi/prompts.py ADVOCATE"),
    (7, "核查", "核查员（每题 1 个）", "问题、说法、证据、全部辩护人论证",
     "① 口径分组：只有同一口径可比的说法才算真冲突；② 时效核查：同一口径内哪些说法是早期报道、已被更新取代；③ 来源核查：仅单方声明、匿名或自媒体来源的说法，同源簇只算一个来源；④ 指出辩护人越权推断。",
     "口径组、时效关系、来源问题、越权清单",
     "不站任何一方，为仲裁提供可核验的依据。", "冲突证据 13 · 消解依据可核 3", "duozhi/prompts.py CHECKER"),
    (8, "仲裁", "仲裁者（每题 1 个）", "辩护人论证 + 核查报告 + 证据",
     "逐个口径组裁决，依次考虑：Most_Recent（时效性）、Source_Priority（来源优先级）、Majority_Vote（独立来源多数）、Credibility（语义可信度）、Other（须写理由）。双方都只有单方声明或口径不可比时裁为 parallel（并列不可判定）。按“可确定的部分 / 被排除的说法及原因 / 不可判定的部分及依据”写最终结论，并给出因果判断（直接因果 / 间接传导 / 仅相关）。",
     "各组裁决、中间结论、最终结论、少数意见、重启条件、因果",
     "对未定论事项选边判 0 分；结论中的数字必须出自证据原文；每条被排除的说法都要写“为何排除”和“何种新证据出现时应重新评估”。", "结论 15 · 消解记录 10 · 因果加分 8", "duozhi/prompts.py ARBITER"),
    (9, "数字回查", "规则检查（非大模型）", "最终结论 + 证据原文 + 问题",
     "提取结论中的所有数字，与证据原文和问题中的数字比对；出现原文没有的数字，就带着问题清单打回仲裁者重写一次，并记录重写前后的结果。",
     "通过 / 重写后的结论",
     "评分硬约束：结论引入原文不存在的数字，该条不计分。", "结论正确率 15", "duozhi/deterministic.py"),
    (10, "支撑/冲突映射", "程序（确定性）", "仲裁结果 + 每条证据与说法的关系",
     "被采纳或并列保留的说法：主张它的证据（及否定被排除说法的证据）→ 支撑；被排除的说法：主张它的证据 → 冲突，并带上对应消解类型。同一证据按强度加权（full=2、partial=1）只进入得分更高的一侧。",
     "conclusions.json 的 supporting_facts / conflicting_facts",
     "同一证据不得同时出现在支撑和冲突两侧（出题方修改记录中专门修正过此类问题）。", "支撑 12 · 冲突 13", "duozhi/pipeline.py assemble()"),
    (11, "置信度", "程序（确定性）", "证据可信度、来源等级、强度、同源簇、仲裁结果",
     "单条证据 = 0.4×信源可信度 + 0.4×来源等级权重 + 0.2×陈述完整度；结论 = S_src（支撑证据置信度均值）× S_indep（1-0.5^独立来源数）× S_consist（1/(1+未消解冲突数)）× S_chain（有证据支撑的推理环节占比）。≥0.7 高、0.45-0.7 中、<0.45 低。",
     "confidence.json（含公式、分项数值、代入演算过程）",
     "评委可按公式逐项复算；高中低三档均需出现。", "置信度依据 10", "duozhi/deterministic.py"),
    (12, "输出与推理图", "程序（确定性）", "以上全部结果",
     "写出 evidence / conclusions / confidence / resolution / causal / graph / trace 七个 JSON；graph 以“问题 → 中间结论（口径组）→ 说法 → 证据 → 原文段落”组织节点与边，供可视化三级下钻与人工修改后重算；trace 保存每个智能体的完整发言。",
     "7 个 JSON 文件",
     "自检：所有 quote 必须能在原文逐字定位。", "系统完整性与可视化 20", "duozhi/pipeline.py run()"),
]
for i, row in enumerate(logic):
    r = 4 + i
    for j, v in enumerate(row, 1):
        c = w2.cell(row=r, column=j, value=v); c.font = base; c.border = box; c.alignment = wrap
    w2.cell(row=r, column=1).alignment = center
    w2.cell(row=r, column=2).font = bold
w2.freeze_panes = "C4"

# ---------------- Sheet 3: 失败记录 ----------------
w3 = wb.create_sheet("失败记录")
w3["A1"] = "调用失败与重试记录（本轮 v5 运行）"; w3["A1"].font = Font(name=F, size=14, bold=True)
header(w3, 3, ["时间", "阶段", "第几次尝试", "原因分类", "处理结果", "后续修复"], [12, 12, 12, 16, 22, 56])
fails = [("00:54:16", "结构化抽取", 1, "JSON格式错误"), ("00:57:05", "结构化抽取", 1, "JSON格式错误"),
         ("00:59:20", "结构化抽取", 1, "JSON格式错误"), ("01:01:46", "结构化抽取", 1, "网络中断"),
         ("01:02:33", "结构化抽取", 2, "JSON格式错误"), ("01:05:56", "结构化抽取", 1, "JSON格式错误")]
fix = {"JSON格式错误": "模型在字符串里用了未转义的英文引号；已加入 json-repair 兜底修复（下次运行生效）",
       "网络中断": "云端网络中转服务器例行切换（server_draining），属偶发；已改为流式接收避免长请求超时"}
for i, (tm, st, k, why) in enumerate(fails):
    r = 4 + i
    for j, v in enumerate((tm, st, k, why, "自动重试成功", fix[why]), 1):
        c = w3.cell(row=r, column=j, value=v); c.font = base; c.border = box; c.alignment = wrap
    w3.cell(row=r, column=3).font = blue
last = 4 + len(fails) - 1
r = last + 2
for k, (label, formula) in enumerate((("JSON格式错误", f'=COUNTIF(D4:D{last},"JSON格式错误")'),
                                      ("网络中断", f'=COUNTIF(D4:D{last},"网络中断")'),
                                      ("合计", f"=COUNTA(D4:D{last})"))):
    w3.cell(row=r + k, column=1, value=label).font = bold
    w3.cell(row=r + k, column=2, value=formula).font = bold
w3.cell(row=r + 4, column=1, value="注：此前 v1–v4 几轮因参数乱码、输出被思考过程占满、代理端口变更和 5 分钟空闲超时而中止，问题均已修复，未计入本表。").font = note
w3.merge_cells(start_row=r + 4, start_column=1, end_row=r + 4, end_column=6)

# ---------------- Sheet 4: 第1题结论对比 ----------------
w4 = wb.create_sheet("第1题结论对比", 1)
w4["A1"] = "第 1 题：49.4 万元应认定为买断费还是自主择业经济补偿金？"; w4["A1"].font = Font(name=F, size=14, bold=True)
w4["A2"] = "系统：glm-5.3-flash 多智能体研判（4 个辩护人 + 核查员 + 仲裁者），仲裁完成于 01:14:47；标准答案：样例集 conclusions.json q_001"
w4["A2"].font = Font(name=F, size=9, italic=True, color="595959")

header(w4, 4, ["序号", "关键点", "标准答案", "系统结论", "是否一致", "说明"], [6, 16, 44, 44, 10, 40])
pts = [
    (1, "款项性质", "应采上海市体育局官方口径，认定为“按规定给予的自主择业经济补偿金”", "以官方口径为准：上海市体育局 9 月 10 日通报将该款定性为“按规定给予的自主择业经济补偿金”", "一致", "方向与依据（官方通报，来源优先级）均一致"),
    (2, "“买断费”说法", "只是刘翔单方对同一笔钱的通俗重命名，并在传播中被媒体标题放大", "“买断费”系刘翔本人对同一笔款项的俗称，制度上买断即自主择业一次性补偿", "一致", "系统未提“媒体标题放大”这一传播细节，不影响判定"),
    (3, "49.4 万元金额", "数额目前仅出自刘翔个人微博，官方未确认金额", "49.4 万元仅见刘翔自述，官方通报未载金额，双方均未提出相反数字", "一致", "系统额外指出“双方均未提出相反数字”，属有依据的补充"),
    (4, "可核验性", "核算明细未公开；性质可定而数额暂不可核验", "原始协议、财务凭证与核算明细均未公开，无法作文件级证明，也不能以计发标准反推", "一致", "系统同时排除了“以计发标准反推”这一方法"),
]
for i, row in enumerate(pts):
    r = 5 + i
    for j, v in enumerate(row, 1):
        c = w4.cell(row=r, column=j, value=v); c.font = base; c.border = box; c.alignment = wrap
    for j in (1, 5):
        w4.cell(row=r, column=j).alignment = center
    w4.cell(row=r, column=5).font = blue
lp = 5 + len(pts) - 1
dv2 = DataValidation(type="list", formula1='"一致,部分一致,不一致"', allow_blank=False)
w4.add_data_validation(dv2); dv2.add(f"E5:E{lp}")
for val, color in (("一致", "E2EFDA"), ("部分一致", "FFF2CC"), ("不一致", "F8CBAD")):
    w4.conditional_formatting.add(f"E5:E{lp}", CellIsRule(operator="equal", formula=[f'"{val}"'], fill=PatternFill("solid", fgColor=color)))
s = lp + 1
w4.cell(row=s, column=2, value="一致的关键点").font = bold
w4.cell(row=s, column=3, value=f'=COUNTIF(E5:E{lp},"一致")&" / "&COUNTA(E5:E{lp})').font = bold
w4.cell(row=s + 1, column=2, value="预估判定档次").font = bold
w4.cell(row=s + 1, column=3, value=f'=IF(COUNTIF(E5:E{lp},"不一致")>0,"不一致（0 分）",IF(COUNTIF(E5:E{lp},"部分一致")>0,"部分一致（0.5 分）","一致（1.0 分）"))').font = bold
w4.cell(row=s + 1, column=4, value="规则：评分标准 2.3，判断方向、关键事实、统计口径三者均一致为“一致”；有遗漏关键限定为“部分一致”；方向相反或引入原文没有的数字为“不一致”。").font = note
w4.cell(row=s + 1, column=4).alignment = wrap
w4.merge_cells(start_row=s + 1, start_column=4, end_row=s + 1, end_column=6)
w4.row_dimensions[s + 1].height = 30

# 全文对照
f0 = s + 3
w4.cell(row=f0, column=1, value="结论全文对照").font = Font(name=F, size=12, bold=True)
full = [("标准答案", "该笔款项性质应采上海市体育局官方口径认定为“按规定给予的自主择业经济补偿金”，“买断费”只是刘翔单方对同一笔钱的通俗重命名并在传播中被媒体标题放大；49.4万元数额目前仅出自刘翔个人微博，官方未确认金额、核算明细亦未公开，性质可定而数额暂不可核验。"),
        ("系统结论", "以官方口径为准：上海市体育局2026年9月10日通报将该款定性为'按规定给予的自主择业经济补偿金'；'买断费'系刘翔本人对同一笔款项的俗称，制度上买断即自主择业一次性补偿。49.4万元仅见刘翔自述，官方通报未载金额，双方均未提出相反数字，分歧仅在称谓。原始协议、财务凭证与核算明细均未公开，无法作文件级证明，也不能以计发标准反推。")]
for i, (k, v) in enumerate(full):
    r = f0 + 1 + i
    a = w4.cell(row=r, column=2, value=k); a.font = bold; a.border = box; a.alignment = wrap
    b = w4.cell(row=r, column=3, value=v); b.font = base; b.border = box; b.alignment = wrap
    w4.merge_cells(start_row=r, start_column=3, end_row=r, end_column=6)
    w4.row_dimensions[r].height = 62

# 仲裁裁决明细
d0 = f0 + 4
w4.cell(row=d0, column=1, value="仲裁裁决明细（问题解析员拆出的 4 个说法）").font = Font(name=F, size=12, bold=True)
for i, (c, w) in enumerate(zip(["口径组", "说法", "说法内容", "裁决", "消解类型", "裁决理由 / 中间结论"], [6, 16, 44, 44, 10, 40]), 1):
    cell = w4.cell(row=d0 + 1, column=i, value=c)
    cell.font, cell.fill, cell.border = hdr_font, hdr_fill, box
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
dec = [
    ("G1", "B", "该 49.4 万元的发放依据可证明为“自主择业经济补偿金”，即按安置政策对自主择业人员计发的经济补偿", "采纳", "—", "官方情况通报是发放主体对款项性质的正式定性，按来源优先级高于当事人自述与媒体转述；十余条转述同属一份通报，口径一致"),
    ("G2", "A", "该 49.4 万元在原始协议、财务凭证或发放依据中可证明为“买断费”", "排除", "Source_Priority", "证据中不存在任何此类一手文件；“买断费”仅出自刘翔 9 月 10 日单方微博，多家媒体只是转述同一份自述，独立信源数 = 1"),
    ("G3", "C", "双方对 49.4 万元这一金额本身并无争议，分歧仅在于款项性质的认定", "采纳（附限定）", "—", "双方公开表态中未出现相反数字；但官方从未明示认可 49.4 万元，“无争议”只是消极推定"),
    ("G4", "D", "该款项的计发标准能反推其应属补偿金或买断费中的一种", "排除", "Credibility", "核算依据与明细未公开，反推无从落地；且制度上“买断”与“补偿金”同指一笔款，二分前提不成立"),
]
for i, row in enumerate(dec):
    r = d0 + 2 + i
    for j, v in enumerate(row, 1):
        c = w4.cell(row=r, column=j, value=v); c.font = base; c.border = box; c.alignment = wrap
    for j in (1, 2, 5):
        w4.cell(row=r, column=j).alignment = center
n4 = d0 + 2 + len(dec) + 1
w4.cell(row=n4, column=1, value="待改进：仲裁者把 4 个说法各自单独成组，等于没有做口径分组。本题不影响结论，但在数值口径类题目（如 AI171 死亡人数）中可能导致把不同口径的数字误判为冲突，需调整核查员提示词。").font = note
w4.merge_cells(start_row=n4, start_column=1, end_row=n4, end_column=6)
w4.cell(row=n4, column=1).alignment = wrap
w4.row_dimensions[n4].height = 30
w4.freeze_panes = "A5"

# ---------------- Sheet 5: 得分记录 ----------------
import json, glob, os
RUNS = [("v1", "/home/claude/BettaFish/runs/glm53-v1", "说法 2-5 个；初筛绑定说法；所有相关证据都计入支撑/冲突"),
        ("v2", "/home/claude/BettaFish/runs/glm53-v2", "说法只拆题目两端；抽取阶段过滤；仲裁者亲自挑选证据；调整并列门槛"),
        ("v3", "/home/claude/BettaFish/runs/glm53-v3", "在 v2 基础上，仲裁规则补充“程序举证责任”（只重跑仲裁者）")]


def load_score(d):
    sem = os.path.join(d, "semantic_liuxiang.json")
    if os.path.exists(sem):
        return json.load(open(sem, encoding="utf-8")), "精确+语义"
    summ = os.path.join(d, "summary.json")
    if os.path.exists(summ):
        return list(json.load(open(summ, encoding="utf-8")).values())[0], "仅精确"
    return None, None
CONC = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "conclusion_judgements.json"), encoding="utf-8"))
w5 = wb.create_sheet("得分记录", 1)
w5["A1"] = "刘翔专题 · 各版本得分（按评分标准复算）"; w5["A1"].font = Font(name=F, size=14, bold=True)
w5["A2"] = "P=准确率，R=召回率。匹配方式与正式评分一致：先按 doc_id+para_id 精确匹配，再由大模型判定是否同一事实（主体、时点、数值、口径四项一致）。蓝色为评测程序数值，得分列为分档公式；结论一致性为人工对照标准答案判定。"
w5["A2"].font = note
cols5 = ["版本", "改动说明", "证据P", "证据R", "证据F1", "证据分(/7)", "支撑P", "支撑R", "支撑分(/12)",
         "冲突P", "冲突R", "冲突分(/13)", "结论分(/15)", "合计(/47)"]
header(w5, 4, cols5, [7, 44, 8, 8, 8, 10, 8, 8, 10, 8, 8, 10, 10, 10])
r = 5
for ver, path, desc in RUNS:
    s, mode = load_score(path)
    if s is None:
        continue
    vals = [ver, desc + f"（匹配：{mode}）", s["evidence"]["P"], s["evidence"]["R"], s["evidence"]["F1"], None,
            s["supporting"]["P"], s["supporting"]["R"], None, s["conflicting"]["P"], s["conflicting"]["R"], None, None, None]
    for j, v in enumerate(vals, 1):
        c = w5.cell(row=r, column=j, value=v); c.font = base; c.border = box; c.alignment = wrap if j == 2 else center
    for j in (3, 4, 5, 7, 8, 10, 11):
        w5.cell(row=r, column=j).font = blue; w5.cell(row=r, column=j).number_format = "0.00"
    w5.cell(row=r, column=6, value=f"=IF(AND(E{r}>=0.85,C{r}>=0.8,D{r}>=0.8),7,IF(E{r}>=0.75,5,IF(E{r}>=0.65,3,0)))")
    w5.cell(row=r, column=9, value=f"=IF(H{r}>=0.85,6,IF(H{r}>=0.7,4,IF(H{r}>=0.55,2,0)))+IF(G{r}>=0.9,6,IF(G{r}>=0.8,4,IF(G{r}>=0.7,2,0)))")
    w5.cell(row=r, column=12, value=f"=IF(K{r}>=0.8,7,IF(K{r}>=0.65,5,IF(K{r}>=0.5,3,0)))+IF(J{r}>=0.85,6,IF(J{r}>=0.7,4,IF(J{r}>=0.55,2,0)))")
    w5.cell(row=r, column=13, value=f"=IFERROR(15*SUMPRODUCT((明细!A$5:A$40=A{r})*明细!I$5:I$40)/COUNTIF(明细!A$5:A$40,A{r}),0)")
    w5.cell(row=r, column=13).number_format = "0.0"
    w5.cell(row=r, column=14, value=f"=F{r}+I{r}+L{r}+M{r}")
    w5.cell(row=r, column=14).number_format = "0.0"
    for j in (6, 9, 12, 13, 14):
        w5.cell(row=r, column=j).font = bold; w5.cell(row=r, column=j).alignment = center; w5.cell(row=r, column=j).border = box
    r += 1
last5 = r - 1
w5.cell(row=r + 1, column=1, value="合计只含 47 分：另有字段准确率 3 分需大模型评判，主观分 40 分与加分 10 分由专家评审。分档阈值见评分标准 2.2–2.5。").font = note
w5.merge_cells(start_row=r + 1, start_column=1, end_row=r + 1, end_column=14)

# 明细
w6 = wb.create_sheet("明细", 2)
w6["A1"] = "逐题明细：证据数量、命中与结论判定"; w6["A1"].font = Font(name=F, size=14, bold=True)
header(w6, 4, ["版本", "题号", "支撑：系统条数", "支撑：标准条数", "支撑P", "支撑R", "冲突：系统条数", "结论判定", "结论得分", "冲突：标准条数", "冲突P", "冲突R", "判定说明"],
       [7, 8, 12, 12, 8, 8, 12, 12, 9, 12, 8, 8, 60])
r = 5
for ver, path, _ in RUNS:
    s, mode = load_score(path)
    if s is None:
        continue
    for sq, cq in zip(s["supporting"]["per_question"], s["conflicting"]["per_question"]):
        qid = sq["question_id"]
        judge, why = CONC.get(ver, {}).get(qid, ["待判定", ""])
        vals = [ver, qid, sq["pred"], sq["gold"], sq["P"], sq["R"], cq["pred"], judge, None, cq["gold"], cq["P"], cq["R"], why]
        for j, v in enumerate(vals, 1):
            c = w6.cell(row=r, column=j, value=v); c.font = base; c.border = box; c.alignment = wrap if j == 13 else center
        for j in (3, 4, 5, 6, 7, 10, 11, 12):
            w6.cell(row=r, column=j).font = blue
        for j in (5, 6, 11, 12):
            w6.cell(row=r, column=j).number_format = "0.00"
        w6.cell(row=r, column=9, value=f'=IF(H{r}="一致",1,IF(H{r}="部分一致",0.5,0))')
        w6.cell(row=r, column=9).alignment = center; w6.cell(row=r, column=9).border = box; w6.cell(row=r, column=9).font = bold
        r += 1
dv3 = DataValidation(type="list", formula1='"一致,部分一致,不一致,待判定"', allow_blank=False)
w6.add_data_validation(dv3); dv3.add(f"H5:H{max(5, r - 1)}")
for val, color in (("一致", "E2EFDA"), ("部分一致", "FFF2CC"), ("不一致", "F8CBAD")):
    w6.conditional_formatting.add(f"H5:H{max(5, r - 1)}", CellIsRule(operator="equal", formula=[f'"{val}"'], fill=PatternFill("solid", fgColor=color)))
w6.cell(row=r + 1, column=1, value="“结论判定”可下拉修改，结论得分与“得分记录”页会自动重算（一致=1，部分一致=0.5，不一致=0，结论分=平均×15）。").font = note
w6.merge_cells(start_row=r + 1, start_column=1, end_row=r + 1, end_column=13)
w6.freeze_panes = "C5"

wb.save("/mnt/user-data/outputs/sheets/刘翔专题运行进度与流程逻辑.xlsx")
print("saved")
