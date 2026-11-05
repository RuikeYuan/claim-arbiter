"""按发榜方《技术方案建议稿》八部分结构生成路演 PPT（Demo 置于最后一页）。"""

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

NAVY = RGBColor(0x0E, 0x24, 0x3B)
INK = RGBColor(0x1B, 0x2A, 0x3A)
GREY = RGBColor(0x5A, 0x6B, 0x7C)
LIGHT = RGBColor(0xF2, 0xF5, 0xF8)
ACCENT = RGBColor(0xC8, 0x6B, 0x2E)
TEAL = RGBColor(0x1F, 0x6F, 0x8B)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

TEAM = "多智研判（Claim-Arbiter）团队"

prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)
BLANK = prs.slide_layouts[6]


def box(slide, x, y, w, h, fill=None, line=None, shape=MSO_SHAPE.RECTANGLE):
    s = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if fill is None:
        s.fill.background()
    else:
        s.fill.solid()
        s.fill.fore_color.rgb = fill
    if line is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = line
        s.line.width = Pt(1)
    s.shadow.inherit = False
    return s


def text(slide, x, y, w, h, runs, size=17, color=INK, bold=False, align=PP_ALIGN.LEFT, spacing=1.0):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    first = True
    for item in runs:
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.alignment = align
        p.line_spacing = spacing
        p.space_after = Pt(5)
        txt, opts = item if isinstance(item, tuple) else (item, {})
        r = p.add_run()
        r.text = txt
        r.font.size = Pt(opts.get("size", size))
        r.font.bold = opts.get("bold", bold)
        r.font.color.rgb = opts.get("color", color)
        r.font.name = "Microsoft YaHei"
    return tb


def slide_header(title, part=""):
    s = prs.slides.add_slide(BLANK)
    box(s, 0, 0, 13.333, 0.14, fill=NAVY)
    if part:
        text(s, 0.75, 0.36, 11.8, 0.32, [part], size=11, color=ACCENT, bold=True)
        text(s, 0.75, 0.66, 11.8, 0.7, [title], size=26, color=NAVY, bold=True)
        box(s, 0.75, 1.44, 0.9, 0.06, fill=ACCENT)
    else:
        text(s, 0.75, 0.5, 11.8, 0.8, [title], size=26, color=NAVY, bold=True)
        box(s, 0.75, 1.3, 0.9, 0.06, fill=ACCENT)
    return s


def bullets(s, items, x=0.9, y=1.72, w=11.5, size=17):
    runs = []
    for it in items:
        if isinstance(it, tuple):
            head, body = it
            runs.append((f"● {head}", {"bold": True, "size": size, "color": NAVY}))
            runs.append((f"    {body}", {"size": size - 2, "color": GREY}))
        else:
            runs.append((f"● {it}", {"size": size, "color": INK}))
    return text(s, x, y, w, min(4.3, 7.15 - y), runs, spacing=1.12)


def footer(s, page):
    text(s, 0.75, 6.98, 9.5, 0.32, ["多智能体可信研判与证据链溯源 · 拓尔思榜单"], size=9, color=GREY)
    text(s, 11.9, 6.98, 0.9, 0.32, [str(page)], size=9, color=GREY, align=PP_ALIGN.RIGHT)


def table(s, rows, widths, x=0.9, y=1.7, size=11, height=None):
    n = len(rows)
    t = s.shapes.add_table(n, len(widths), Inches(x), Inches(y), Inches(sum(widths)), Inches(height or 0.34 * n)).table
    for i, w in enumerate(widths):
        t.columns[i].width = Inches(w)
    for r, row in enumerate(rows):
        for c, val in enumerate(row):
            cell = t.cell(r, c)
            cell.text = str(val)
            cell.fill.solid()
            cell.fill.fore_color.rgb = NAVY if r == 0 else (WHITE if r % 2 else LIGHT)
            for p in cell.text_frame.paragraphs:
                for run in p.runs:
                    run.font.size = Pt(size)
                    run.font.name = "Microsoft YaHei"
                    run.font.bold = r == 0
                    run.font.color.rgb = WHITE if r == 0 else INK
    return t


# ========== 第一部分 封面 ==========
s = prs.slides.add_slide(BLANK)
box(s, 0, 0, 13.333, 7.5, fill=NAVY)
box(s, 0.9, 1.85, 0.12, 2.4, fill=ACCENT)
text(s, 1.35, 0.9, 11, 0.4, ["2026 怀柔科学城 AI for Science · OPC 创新挑战赛        北京和润诚科技有限公司"], size=12, color=RGBColor(0x8F, 0xA3, 0xB6))
text(s, 1.35, 1.7, 11, 0.9, ["多智能体可信研判与证据链溯源"], size=38, color=WHITE, bold=True)
text(s, 1.35, 2.75, 11, 0.6, ["在封闭语料内裁决争议说法：结论、证据、原文逐句可复核；模型不可用时仍可离线完整演示。"], size=15, color=RGBColor(0xB8, 0xC6, 0xD4))
text(s, 1.35, 3.65, 11, 0.45, ["揭榜挂帅 · 拓尔思榜  |  团队：claim-arbiter"], size=15, color=RGBColor(0xE5, 0xA9, 0x3C), bold=True)
text(s, 1.35, 4.35, 11, 0.45, ["项目组：年志君、袁瑞柯、秦祉霈"], size=16, color=WHITE, bold=True)
text(s, 1.35, 4.85, 11, 0.45, ["分工：方案与研判 · 工程与演示 · 评测与数据"], size=13, color=RGBColor(0x8F, 0xA3, 0xB6))
text(s, 1.35, 6.3, 11, 0.4, ["单位：北京和润诚科技有限公司    |    时间：2026 年 11 月"], size=13, color=RGBColor(0x8F, 0xA3, 0xB6))

# ========== 第二部分 需求理解 ==========
s = slide_header("需求理解：发榜方点出的四个难点，我们逐条对上", "第二部分 · 需求理解")
table(
    s,
    [
        ["发榜方原话（宣讲 2026-10-13）", "我们的应对", "对应实现"],
        ["「主题相关 ≠ 支持」", "初筛后结构化抽取，再按问题事实点选段定级", "初筛 → 抽取 → 挑选员"],
        ["「结论→证据→来源 三级溯源」", "每条结论可下钻到原文段落，quote 逐字定位", "面板三级下钻 + 提交前自检"],
        ["「凭什么以这一方为答案」", "五类消解类型 + 少数意见 + 重启条件", "冲突消解记录（resolution.json）"],
        ["「推理轨迹可视化」", "四层推理图 + 人工改判后即时重算", "面板六页签 + 轨迹留档"],
    ],
    widths=[4.1, 4.6, 3.6],
    y=1.72,
    size=11,
)
text(s, 0.9, 4.55, 11.6, 1.8, [
    ("覆盖范围：证据抽取与溯源、结论生成、冲突消解、置信度、推理图与人工介入 —— 四难点全覆盖。", {"size": 12, "color": INK}),
    ("不覆盖：跨专题的实时舆情监控、语料之外的联网核查；样例集只用于冒烟与口径校准，不作为训练数据。",
     {"size": 12, "color": GREY}),
], spacing=1.3)
footer(s, 2)

# ========== 第三部分 方案总览 ==========
s = slide_header("方案总览：一条流水线，十个环节", "第三部分 · 方案总览")
steps = [
    ("问题解析", "拆分问题与\n待核互斥说法"),
    ("段落初筛", "逐段判定相关性\n+ BM25 补召回"),
    ("结构化抽取", "事实/时间/主体\n/地点/数值口径"),
    ("同源聚类", "归并同源通稿\n算独立信源数"),
    ("辩护人", "每个说法独立\n成篇互不可见"),
    ("核查员", "证据口径分组\n交叉找漏洞"),
    ("仲裁者", "四层优先级\n逐组汇总裁决"),
    ("证据挑选", "支撑/冲突/双侧\n配额与定级"),
    ("审校员", "七类越界风险\n逐项核查扣分"),
    ("结论校准员", "中高风险越界\n收束回证据边界"),
]
x0, y0, w, h, gap = 0.62, 1.9, 2.24, 1.22, 0.18
for i, (name, desc) in enumerate(steps):
    col, row = i % 5, i // 5
    x = x0 + col * (w + gap)
    y = y0 + row * (h + 0.5)
    box(s, x, y, w, h, fill=LIGHT, line=RGBColor(0xD3, 0xDC, 0xE5), shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    text(s, x, y + 0.1, w, 0.35, [name], size=12, color=NAVY, bold=True, align=PP_ALIGN.CENTER)
    text(s, x, y + 0.5, w, 0.62, [desc], size=9, color=GREY, align=PP_ALIGN.CENTER)
text(s, 0.9, 5.2, 11.8, 0.45, ["核心主张：证据先行、裁决留痕、结论可复算"], size=15, color=TEAL, bold=True)
text(s, 0.9, 5.72, 11.8, 0.9, [
    ("关键指标承诺：溯源 100% 可定位 · 置信度可复算 · 全过程写入哈希链审计日志（audit.jsonl）", {"size": 12, "color": INK}),
], spacing=1.2)
footer(s, 3)

# ========== 第四部分 技术路线与创新点 ==========
s = slide_header("技术路线与创新点：为什么不只是一个「会搜索的模型」", "第四部分 · 关键技术路线")
table(
    s,
    [
        ["维度", "常见做法", "本方案", "为什么这样做"],
        ["证据", "RAG 取相似段落", "先初筛再抽取，按问题事实点选段并定级", "相似 ≠ 可引用：实测 BM25 排序 F1 仅 0.20"],
        ["裁决", "多智能体投票", "时效性→来源优先级→多数投票→语义可信度", "投票会把同源转载当多数"],
        ["置信度", "模型自评分", "确定性公式 0.35/0.25/0.20/0.20 × R × U", "自评分不可复算，评委无法验证"],
        ["溯源", "给出处链接", "结论→证据→原文段落，quote 逐字定位", "评审要核验，不是要链接"],
    ],
    widths=[1.3, 2.5, 4.6, 3.9],
    y=1.68,
    size=10,
)
text(s, 0.9, 4.35, 11.6, 2.2, [
    ("创新点一：把「谁更适合回答」变成可核验的规则", {"size": 14, "bold": True, "color": NAVY}),
    ("    仲裁不靠模型偏好，按来源等级与独立来源数量裁决；同源转载只算一个来源。", {"size": 12, "color": GREY}),
    ("创新点二：确定性置信度 + 审校系数", {"size": 14, "bold": True, "color": NAVY}),
    ("    公式与分项全部输出，评委可现场复算；审校员每指出一项风险就乘一次系数。", {"size": 12, "color": GREY}),
], spacing=1.15)
footer(s, 4)

# ========== 第五部分 智能体设计与核心能力 ==========
s = slide_header("智能体设计：角色分离 + 明确的仲裁规则", "第五部分 · 智能体设计与核心能力")
bullets(
    s,
    [
        ("角色分离", "辩护人为每个说法各写一篇、互不可见；核查员独立核口径；仲裁者只做裁决，不参与取证"),
        ("汇总规则不是投票", "按 时效性 → 来源优先级 → 多数投票 → 语义可信度 四层依次适用；同源转载只算一个来源"),
        ("可判与不可判分开处理", "子问题逐项判定：无客观记录的写并列，有程序事实的才选边"),
        ("编排与工具", "每个角色独立调用与缓存；第三方智能体可经 MCP / HTTP 接入并参与仲裁"),
    ],
    size=17,
)
text(s, 0.9, 5.5, 11.6, 1.2, [
    ("对比单智能体基线：结论一致率 75.0% → 91.7%（DeepSeek 思考）/ 94.4%（GPT-5.4 思考，严格一致 17/18）；≥0.85 高置信正确率 61.1% → 100%",
     {"size": 13, "color": ACCENT, "bold": True}),
], spacing=1.2)
footer(s, 5)

# ========== 三级溯源 ==========
s = slide_header("核心能力①　三级溯源：结论 → 证据 → 原文段落", "第五部分 · 智能体设计与核心能力")
layers = [("结论", "一句话回答\n+ 置信度"), ("关键证据", "支撑 / 冲突\n+ 来源等级"), ("原文段落", "逐字 quote\n+ 高亮定位")]
for i, (t, d) in enumerate(layers):
    x = 1.2 + i * 3.9
    box(s, x, 1.9, 3.0, 1.45, fill=LIGHT, line=TEAL, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    text(s, x, 2.05, 3.0, 0.45, [t], size=17, color=NAVY, bold=True, align=PP_ALIGN.CENTER)
    text(s, x, 2.58, 3.0, 0.65, [d], size=11, color=GREY, align=PP_ALIGN.CENTER)
    if i < 2:
        text(s, x + 3.05, 2.35, 0.8, 0.5, ["→"], size=24, color=ACCENT, bold=True)
text(s, 0.9, 4.0, 11.6, 2.2, [
    ("quote 逐字可定位：提交前自检，定位失败即拦截；6 个专题 0 条不可定位", {"size": 13, "color": INK}),
    ("来源等级参与加权：官方程序记录 / 官方表态 / 权威媒体 / 主流媒体 / 当事人自述 / 匿名信源 / 自媒体转述",
     {"size": 13, "color": INK}),
    ("人工可介入：改判证据归属、调整等级后，置信度按同一公式即时重算并留痕", {"size": 13, "color": INK}),
], spacing=1.35)
footer(s, 6)

# ========== 推理轨迹 ==========
s = slide_header("核心能力②　推理轨迹：四层推理图 + 完整发言记录", "第五部分 · 智能体设计与核心能力")
bullets(
    s,
    [
        ("四层推理图", "结论 → 口径组中间结论 → 说法裁决（采信/排除/并列）→ 证据，冲突点着色、悬停整链高亮"),
        ("完整轨迹", "辩护人、核查员、仲裁者、挑选员、审校员的每一步发言与完整输入输出都留档"),
        ("人工介入", "改判、驳回审校风险后置信度即时重算；修改记录可导出供评审核对"),
    ],
    size=17,
)
text(s, 0.9, 5.6, 11.6, 0.8, [("面板六页签：推理图 / 证据 / 轨迹 / 冲突消解 / 因果 / 置信度", {"size": 13, "color": TEAL, "bold": True})])
footer(s, 7)

# ========== 置信度 ==========
s = slide_header("核心能力③　置信度：确定性公式，评委可当场复算", "第五部分 · 智能体设计与核心能力")
box(s, 1.9, 1.8, 9.5, 0.85, fill=LIGHT, line=ACCENT, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
text(s, 1.9, 1.96, 9.5, 0.6, ["C = (0.35·S_src + 0.25·S_indep + 0.20·S_consist + 0.20·S_chain) × R × U"],
     size=15, color=NAVY, bold=True, align=PP_ALIGN.CENTER)
bullets(
    s,
    [
        ("维度完整", "信源可信度、来源独立性、口径一致性、推理链完整性，四个分项都输出数值"),
        ("扣减项可解释", "R 为审校员七类风险系数，U 为未消解冲突折减；有并列或不可判定时自动降档"),
        ("可复算", "面板给出每一项数值与代入算式，评委按公式可算出同一分值"),
    ],
    y=2.95,
    size=15,
)
footer(s, 8)

# ========== 冲突消解 ==========
s = slide_header("核心能力④　冲突消解：类型、依据与重启条件", "第五部分 · 智能体设计与核心能力")
bullets(
    s,
    [
        ("三要素齐全", "冲突点、消解结果、消解理由逐条成对出现，不遗漏任何一处对立说法"),
        ("四类消解类型", "时效性 / 来源优先级 / 多数投票 / 语义可信度，并写明为何适用、冲突侧缺什么"),
        ("保留少数意见", "未被采纳的立场独立记录，并写明重启条件：出现何种新证据时应重新评估"),
    ],
    size=17,
)
text(s, 0.9, 5.5, 11.6, 1.2, [
    ("实测（诚实披露）：DeepSeek 混合思考在样例集标准冲突召回率达 49.4%（41/83，获 10 分）；GPT-5.4 思考模型宁缺毋滥，测试集冲突精确率达 54.1%（宁波专题达 85.7%，获 6 分）。",
     {"size": 12, "color": ACCENT}),
], spacing=1.2)
footer(s, 9)

# ========== 因果 ==========
s = slide_header("核心能力⑤　因果识别：直接因果 / 间接传导 / 仅相关（加分项）", "第五部分 · 智能体设计与核心能力")
bullets(
    s,
    [
        ("三类判定", "「X 导致 Y」类结论必须归入三类之一，并写明判定理由与缺失的中间环节"),
        ("证据等级参与加权", "每条证据标注等级，按等级权重 × 证据置信度加权，加独立来源加成后分强/中/弱三档"),
        ("算式随结论输出", "因果证据分给出完整计算式，可复算"),
    ],
    size=17,
)
footer(s, 10)

# ========== 第六部分 实测效果 ==========
s = slide_header("实测效果与验证：GPT-5.4 思考模型 vs DeepSeek 混合思考", "第六部分 · 实测效果与验证")
table(
    s,
    [
        ["核心评估维度", "GPT-5.4 思考模型", "DeepSeek 混合思考", "实测范围与技术说明（样例集 18 题 + 测试集 13 题）"],
        ["结论严格 / 加权一致率", "94.4% (17/18) 胜\n测试集加权 88.5%", "83.3% (15/18)\n样例集加权 91.7%", "单智能体基线 75.0%；GPT-5.4 样例集 5 专题全对，测试集 10 严格一致 / 3 部分 / 0 不一致"],
        ["高置信度结论正确率", "100% (≥0.85: 6/6)\n100% (≥0.80: 8/8) 胜", "100% (≥0.85: 7/7)\n87.5% (≥0.80: 7/8)", "单智能体基线仅 61.1%；审校风险系数 R 与不确定性因子 U 压住单方越界结论"],
        ["完全直接支撑 / 有效率", "46.6% / 94.9% 胜\n测试集 64.6% / 100%", "33.8% / 97.0%\n测试集基准 100%", "GPT-5.4 严控直接支撑纯度（测试集 no=0）；两模型有效支撑率均远超 ≥80% 验收线"],
        ["证据召回率 / 集合 F1", "R 35.1% / F1 0.332\n测试集韩杰 F1 0.472", "R 52.9% / F1 0.421 胜\n冲突召回 49.4% (41/83)", "DeepSeek 广撒网（271 条）召回占优；GPT-5.4 精简高纯度（测试集冲突精确率 54.1%）"],
        ["时间 / 数值 / 实体抽取", "时间 60.6% · 数值 87.9% 胜\n测试集实体 F1 0.644", "时间 53.4% · 数值 85.4%\n样例集实体 F1 0.531", "GPT-5.4 时间与数值口径更准；受限于 30.7% 标答实体不在原文，零幻觉可达上限 0.568"],
        ["引用可定位 / 审计通过", "100%（0 错）", "100%（0 错）", "10 专题 31 题（273.6 万字）0 条 quote 不可定位，哈希链审计与打包自检 100% 通过"],
    ],
    widths=[2.4, 2.2, 2.2, 5.0],
    y=1.62,
    size=10,
)
text(s, 0.9, 5.15, 11.6, 1.5, [
    ("双模型互补与混搭策略：GPT-5.4 思考模型胜在结论准度（94.4% 严格一致）与直接支撑纯度（测试集 64.6%）；DeepSeek 混合思考胜在证据召回广度（52.9% vs 35.1%）。duozhi/llm.py 支持按角色跨厂商混搭调用。",
     {"size": 11, "color": INK, "bold": True}),
    ("自适应容量与复现验证：测试集消融证明固定 8 条（F1 0.499）优于无上限（291 条稀释至 0.422），自适应容量在复杂题自动扩容至 10+10；固定种子命中磁盘缓存可重复执行，离线 91 项单元测试全部通过。",
     {"size": 11, "color": GREY}),
], spacing=1.25)
footer(s, 11)

# ========== 第七部分 交付与实施计划 ==========
s = slide_header("交付与实施计划", "第七部分 · 交付与实施计划")
table(
    s,
    [
        ["阶段", "时间", "交付物"],
        ["响应发榜", "10.28 – 11.4", "榜单需求拆解、样例集复现、评分口径对齐"],
        ["方案与彩排", "11.5 前", "技术方案 PPT + PDF、Demo 录屏、现场环境预置"],
        ["闭门路演", "11.6", "15 分钟讲解 + Demo 演示 + 答辩"],
        ["赛后交付", "揭榜后 2 周", "容器化部署包、运行手册、复现脚本与测试报告"],
    ],
    widths=[2.1, 2.6, 7.6],
    y=1.7,
    size=11,
)
text(s, 0.9, 4.55, 11.6, 2.0, [
    ("人力配置：算法 2 人（流水线与提示词）、工程 2 人（面板与部署）、评测 1 人（口径校对）", {"size": 12, "color": INK}),
    ("风险与对策：模型接口不稳定 → 多端点可切换 + 结果缓存；现场断网 → 本地缓存可离线演示", {"size": 12, "color": INK}),
    ("需发榜方配合：测试集下发时间、评测口径确认、现场网络与账号", {"size": 12, "color": INK}),
], spacing=1.3)
footer(s, 12)

# ========== 第八部分 团队与分工 ==========
s = slide_header("团队与分工：三条工作线，一人一条主责", "第八部分 · 团队与分工")
box(s, 0.9, 1.55, 11.5, 0.72, fill=NAVY, line=NAVY, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
text(s, 1.1, 1.62, 11.1, 0.35, ["北京和润诚科技有限公司  |  项目组 3 人"], size=14, color=WHITE, bold=True)
text(s, 1.1, 1.95, 11.1, 0.3, ["参赛团队 claim-arbiter ｜ 揭榜挂帅 · 拓尔思榜 ｜ 2026 怀柔科学城 AI for Science · OPC 创新挑战赛"], size=10, color=RGBColor(0x8F, 0xA3, 0xB6))

cards = [
    ("年志君", "方案与研判", "主责：九角色流水线、四级仲裁、口径对齐；答辩主讲", ["duozhi/pipeline.py：同源聚类、口径组裁决、三级溯源", "duozhi/agents.py：九角色定义与四级仲裁规则"]),
    ("袁瑞柯", "工程与演示", "主责：离线演示服务、六幕前端面板、哈希链审计与现场保障", ["duozhi/demo.py：本地服务、6 个 API、--selftest", "duozhi/web/demo.html：六幕演示面板与兜底"]),
    ("秦祉霈", "评测与数据", "主责：语料清洗与标注、受控消融评测、指标复算与报表", ["duozhi/eval/：结论一致率、支撑/冲突召回、冲突有效率", "runs/：消融运行现场与每次调用的 audit.jsonl"]),
]

for i, (name, role, main_duty, codes) in enumerate(cards):
    cx = 0.9 + i * 3.9
    box(s, cx, 2.38, 3.7, 3.65, fill=LIGHT, line=RGBColor(0xD3, 0xDC, 0xE5), shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    text(s, cx + 0.2, 2.5, 3.3, 0.45, [name], size=18, color=NAVY, bold=True)
    box(s, cx + 0.2, 2.98, 1.3, 0.32, fill=RGBColor(0xEA, 0xF2, 0xFF), line=ACCENT, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    text(s, cx + 0.2, 3.02, 1.3, 0.28, [role], size=11, color=ACCENT, bold=True, align=PP_ALIGN.CENTER)
    text(s, cx + 0.2, 3.45, 3.3, 0.8, [(main_duty, {"size": 11, "color": INK})], spacing=1.2)
    text(s, cx + 0.2, 4.4, 3.3, 1.4, [(c, {"size": 10, "color": GREY}) for c in codes], spacing=1.15)

box(s, 0.9, 6.15, 11.5, 0.55, fill=RGBColor(0xFB, 0xF7, 0xED), line=RGBColor(0xE5, 0xA9, 0x3C), shape=MSO_SHAPE.ROUNDED_RECTANGLE)
text(s, 1.1, 6.27, 11.1, 0.35, ["三条线覆盖：九角色流水线 · 四级仲裁 · 同源聚类与口径对齐 · 三级溯源 · C=B×R×U · 哈希链审计 · 受控消融 · 离线演示"], size=11, color=INK, bold=True)
footer(s, 13)

# ========== 现场 Demo（最后一页） ==========
s = slide_header("现场 Demo：六幕固定剧本与离线保障", "现场 Demo")
box(s, 0.9, 1.55, 11.5, 3.3, fill=LIGHT, line=RGBColor(0xD3, 0xDC, 0xE5), shape=MSO_SHAPE.ROUNDED_RECTANGLE)
text(s, 0.9, 1.8, 11.5, 0.6, ["【操作台演示：推理图 → 三级下钻 → 冲突消解 → 置信度 → 人工介入】"],
     size=16, color=NAVY, bold=True, align=PP_ALIGN.CENTER)
text(s, 0.9, 2.5, 11.5, 0.8, ["主线实操：柬泰边境争端「谁先开火」/ 黄天鹅「角黄素争议」—— 演示并列判定、少数意见与重启条件"],
     size=13, color=INK, align=PP_ALIGN.CENTER)
text(s, 0.9, 3.4, 11.5, 1.2, [
    ("现场 3 动作：① 字符级 quote 逐字高亮定位  ② 冲突点消解类型与少数意见  ③ 现场改判证据、置信度即时重算",
     {"size": 13, "color": TEAL, "bold": True}),
    ("极速启动：冷启动 4.78 秒，一条命令 python -m duozhi.demo 跑起本地服务，断网也能完整离线回放！", {"size": 12, "color": GREY}),
], spacing=1.25, align=PP_ALIGN.CENTER)

# 底部结束寄语与团队
box(s, 0.9, 5.0, 11.5, 1.8, fill=NAVY, line=NAVY, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
text(s, 1.2, 5.15, 10.9, 0.5, ["让每一个结论：站得住、找得到、改得动"], size=22, color=WHITE, bold=True)
text(s, 1.2, 5.75, 10.9, 0.4, ["结论 → 证据 → 原文，三级可溯源；110 条哈希链记录，全程可验证。"], size=13, color=RGBColor(0xB8, 0xC6, 0xD4))
text(s, 1.2, 6.25, 10.9, 0.35, ["参赛团队：claim-arbiter ｜ 北京和润诚科技有限公司 ｜ 项目组：年志君、袁瑞柯、秦祉霈"], size=11, color=RGBColor(0x8F, 0xA3, 0xB6))
footer(s, 14)

out = "docs/技术方案-多智能体可信研判与证据链溯源.pptx"
prs.save(out)
print("saved", out, "slides:", len(prs.slides._sldIdLst))
