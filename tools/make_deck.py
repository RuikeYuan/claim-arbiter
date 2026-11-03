"""生成路演用 PPT（15 分钟技术方案 + Demo 演示）。"""

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Inches, Pt

NAVY = RGBColor(0x0E, 0x24, 0x3B)
INK = RGBColor(0x1B, 0x2A, 0x3A)
GREY = RGBColor(0x5A, 0x6B, 0x7C)
LIGHT = RGBColor(0xF2, 0xF5, 0xF8)
ACCENT = RGBColor(0xC8, 0x6B, 0x2E)
TEAL = RGBColor(0x1F, 0x6F, 0x8B)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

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


def text(slide, x, y, w, h, runs, size=18, color=INK, bold=False, align=PP_ALIGN.LEFT, spacing=1.0):
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    first = True
    for item in runs:
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.alignment = align
        p.line_spacing = spacing
        p.space_after = Pt(6)
        if isinstance(item, tuple):
            txt, opts = item
        else:
            txt, opts = item, {}
        r = p.add_run()
        r.text = txt
        r.font.size = Pt(opts.get("size", size))
        r.font.bold = opts.get("bold", bold)
        r.font.color.rgb = opts.get("color", color)
        r.font.name = "Microsoft YaHei"
    return tb


def slide_header(title, kicker=""):
    s = prs.slides.add_slide(BLANK)
    box(s, 0, 0, 13.333, 0.14, fill=NAVY)
    if kicker:
        text(s, 0.75, 0.42, 11.8, 0.35, [kicker], size=12, color=ACCENT, bold=True)
        text(s, 0.75, 0.72, 11.8, 0.7, [title], size=28, color=NAVY, bold=True)
    else:
        text(s, 0.75, 0.55, 11.8, 0.8, [title], size=28, color=NAVY, bold=True)
    box(s, 0.75, 1.52 if kicker else 1.35, 0.9, 0.06, fill=ACCENT)
    return s


def bullets(s, items, x=0.9, y=1.8, w=11.5, size=18):
    runs = []
    for it in items:
        if isinstance(it, tuple):
            head, body = it
            runs.append((f"● {head}", {"bold": True, "size": size, "color": NAVY}))
            runs.append((f"    {body}", {"size": size - 2, "color": GREY}))
        else:
            runs.append((f"● {it}", {"size": size, "color": INK}))
    return text(s, x, y, w, min(4.1, 7.35 - y), runs, spacing=1.15)


def footer(s, page, note="多智能体可信研判与证据链溯源"):
    text(s, 0.75, 6.95, 9.0, 0.35, [note], size=10, color=GREY)
    text(s, 11.9, 6.95, 0.9, 0.35, [str(page)], size=10, color=GREY, align=PP_ALIGN.RIGHT)


# ---------- 1 封面 ----------
s = prs.slides.add_slide(BLANK)
box(s, 0, 0, 13.333, 7.5, fill=NAVY)
box(s, 0.9, 2.05, 0.12, 2.2, fill=ACCENT)
text(s, 1.35, 2.0, 11, 0.9, ["多智能体可信研判与证据链溯源"], size=40, color=WHITE, bold=True)
text(s, 1.35, 2.95, 11, 0.6, ["在封闭语料内对争议说法做可溯源的多智能体研判"], size=20, color=RGBColor(0xB8, 0xC6, 0xD4))
text(s, 1.35, 3.75, 11, 0.5, ["2026 怀柔科学城 AI for Science · OPC 创新挑战赛"], size=15, color=RGBColor(0x8F, 0xA3, 0xB6))
text(s, 1.35, 4.25, 11, 0.5, ["“揭榜挂帅”赛道 · 拓尔思：多智能体可信研判与证据链溯源"], size=15, color=RGBColor(0x8F, 0xA3, 0xB6))
text(s, 1.35, 6.3, 11, 0.4, ["揭榜方：多智研判（Claim-Arbiter）团队    |    汇报时间：2026 年 11 月 6 日"], size=13, color=RGBColor(0x8F, 0xA3, 0xB6))

# ---------- 2 问题 ----------
s = slide_header("要解决的三个问题", "问题定义")
bullets(
    s,
    [
        ("证据散、口径乱", "同一事件存在官方通报、媒体转述、自媒体推测三套材料，数字与时点互相矛盾"),
        ("结论要么过度断言，要么不敢下判断", "模型容易把单方声明当事实，也容易在可判定时含糊其辞"),
        ("评审要的是可核验", "每条结论必须能下钻到原文段落、逐字定位，且全过程可审计"),
    ],
    size=19,
)
footer(s, 2)

# ---------- 3 方案总览 ----------
s = slide_header("方案总览：一条流水线，十个核心环节", "技术架构")
steps = [
    ("问题解析", "拆分问题与\n待核互斥说法"),
    ("段落初筛", "逐段判定相关性\n+ BM25补召回"),
    ("结构化抽取", "事实/时间/主体\n/地点/数值口径"),
    ("同源聚类", "归并同源通稿\n算独立信源数"),
    ("辩护人", "每个说法独立\n成篇互不可见"),
    ("核查员", "证据口径分组\n交叉找漏洞"),
    ("仲裁者", "四层优先级\n逐组汇总裁决"),
    ("证据挑选", "支撑/冲突/双侧\n配额与定级"),
    ("审校员", "七类越界风险\n逐项核查扣分"),
    ("结论校准员", "中高风险越界\n收束回证据边界"),
]
x0, y0, w, h, gap = 0.62, 2.0, 2.24, 1.35, 0.18
for i, (name, desc) in enumerate(steps):
    col, row = i % 5, i // 5
    x = x0 + col * (w + gap)
    y = y0 + row * (h + 0.55)
    b = box(s, x, y, w, h, fill=LIGHT, line=RGBColor(0xD3, 0xDC, 0xE5), shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    text(s, x, y + 0.12, w, 0.4, [name], size=13, color=NAVY, bold=True, align=PP_ALIGN.CENTER)
    text(s, x, y + 0.55, w, 0.7, [desc], size=10, color=GREY, align=PP_ALIGN.CENTER)
text(s, 0.9, 5.9, 11.8, 0.6, ["全过程写入哈希链审计日志（audit.jsonl），每次模型调用、每份输出文件可校验是否被篡改"], size=14, color=TEAL, bold=True)
footer(s, 3)

# ---------- 4 多智能体协同 ----------
s = slide_header("多智能体协同：角色分离 + 明确的仲裁规则", "评分点 3.1.1")
bullets(
    s,
    [
        ("角色分离", "辩护人为每个说法各写一篇、互不可见；核查员独立核口径；仲裁者只做裁决，不参与取证"),
        ("汇总规则不是投票", "按 时效性 → 来源优先级 → 多数投票 → 语义可信度 四层依次适用；同源转载只算一个来源"),
        ("可判与不可判分开处理", "子问题逐项判定：无客观记录的写并列，有程序事实的才选边"),
    ],
    size=18,
)
text(s, 0.9, 5.55, 11.6, 1.2, [
    ("对比单智能体基线：结论一致率 75.0% → 91.7%；单智能体自报高置信 18/18，实际正确率仅 61%", {"size": 15, "color": ACCENT, "bold": True}),
], spacing=1.2)
footer(s, 4)

# ---------- 5 三级溯源 ----------
s = slide_header("三级溯源：结论 → 证据 → 原文段落", "评分点 3.1.2")
layers = [("结论", "问题的一句话回答\n+ 置信度"), ("关键证据", "支撑 / 冲突\n+ 来源等级"), ("原文段落", "逐字 quote\n+ 高亮定位")]
for i, (t, d) in enumerate(layers):
    x = 1.2 + i * 3.9
    box(s, x, 2.1, 3.0, 1.5, fill=LIGHT, line=TEAL, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
    text(s, x, 2.25, 3.0, 0.5, [t], size=18, color=NAVY, bold=True, align=PP_ALIGN.CENTER)
    text(s, x, 2.8, 3.0, 0.7, [d], size=12, color=GREY, align=PP_ALIGN.CENTER)
    if i < 2:
        text(s, x + 3.05, 2.55, 0.8, 0.5, ["→"], size=26, color=ACCENT, bold=True)
text(s, 0.9, 4.3, 11.6, 2.0, [
    ("quote 逐字可定位：提交前自检，定位失败即拦截；样例集 6 个专题 0 条不可定位", {"size": 15, "color": INK}),
    ("来源等级参与加权：官方程序记录 / 官方表态 / 权威媒体 / 主流媒体 / 当事人自述 / 匿名信源 / 自媒体转述", {"size": 15, "color": INK}),
], spacing=1.4)
footer(s, 5)

# ---------- 6 推理轨迹与人工介入 ----------
s = slide_header("推理轨迹可视化与人工介入", "评分点 3.1.3")
bullets(
    s,
    [
        ("四层推理图", "结论 → 口径组中间结论 → 说法裁决（采信/排除/并列）→ 证据，冲突点着色、悬停整链高亮"),
        ("完整推理轨迹", "辩护人、核查员、仲裁者、挑选员、审校员的每一步发言与完整输入输出都在面板里"),
        ("人工介入", "改判证据归属、调整来源等级、驳回审校风险，置信度按同一公式即时重算，修改留痕可导出"),
    ],
    size=18,
)
footer(s, 6)

# ---------- 7 置信度 ----------
s = slide_header("置信度：确定性公式，评委可当场复算", "评分点 3.2.1 / 3.2.2")
box(s, 2.0, 1.95, 9.3, 0.95, fill=LIGHT, line=ACCENT, shape=MSO_SHAPE.ROUNDED_RECTANGLE)
text(s, 2.0, 2.15, 9.3, 0.6, ["C = (0.35·S_src + 0.25·S_indep + 0.20·S_consist + 0.20·S_chain) × R × U"],
     size=17, color=NAVY, bold=True, align=PP_ALIGN.CENTER)
bullets(
    s,
    [
        ("三个维度全覆盖", "信源可信度 S_src、证据数量与来源独立性 S_indep、推理链完整性 S_chain，另加口径一致性 S_consist"),
        ("R 与 U 是扣减项", "R 为审校员七类风险系数，U 为未消解冲突折减；有并列或不可判定时自动降档"),
        ("逐项代入", "面板给出每一项数值与代入算式，结论到证据逐条可追溯"),
    ],
    y=3.15,
    size=17,
)
footer(s, 7)

# ---------- 8 冲突消解 ----------
s = slide_header("冲突消解：每条冲突都有类型、依据与重启条件", "评分点 3.3.1 / 3.3.2 / 3.3.3")
bullets(
    s,
    [
        ("三要素齐全", "冲突点、消解结果、消解理由逐条成对出现，不遗漏任何一处对立说法"),
        ("四类消解类型", "时效性 / 来源优先级 / 多数投票 / 语义可信度，并写明为何适用该类型、冲突侧缺什么"),
        ("保留少数意见", "未被采纳的立场独立记录，并写明重启条件：出现何种新证据时应重新评估"),
    ],
    size=18,
)
footer(s, 8)

# ---------- 9 因果 ----------
s = slide_header("因果识别：区分直接因果、间接传导与仅相关", "加分项 4.1.1 / 4.1.2")
bullets(
    s,
    [
        ("三类判定", "“X 导致 Y”类结论必须归入直接因果 / 间接传导 / 仅相关之一，并写明判定理由与缺失的中间环节"),
        ("证据等级参与加权", "每条证据标注等级，按等级权重 × 证据置信度加权，加独立来源加成后分强/中/弱三档"),
        ("算式随结论输出", "因果证据分给出完整计算式，可复算"),
    ],
    size=18,
)
footer(s, 9)

# ---------- 10 可信性工程 ----------
s = slide_header("可信性工程：把“可核验”落到工程约束", "工程质量")
bullets(
    s,
    [
        ("哈希链审计", "每次模型调用、每份输出文件写入 audit.jsonl，可校验是否被篡改"),
        ("三道回查", "quote 逐字定位回查、结论数字回查（原文不存在的数字强制重写）、字段与样例同构自检"),
        ("离线可复现", "35 项单元测试不依赖 API；同一输入命中磁盘缓存，重跑不计费"),
    ],
    size=18,
)
footer(s, 10)

# ---------- 11 自评结果 ----------
s = slide_header("自评结果：样例集 6 专题 / 18 题", "效果验证")
rows = [
    ("结论一致率（多智能体）", "91.7%", "单智能体基线 75.0%（18 题中 15 一致、3 部分一致）"),
    ("证据匹配分（32 分制）", "7.67", "评分标准 2.2.1 + 2.4 + 2.5 折算（冲突召回 69.5%）"),
    ("证据有效率 / 支撑有效率", "81.5% / 88.0%", "含较弱支撑有效率达 89.7%，符合 ≥80% 验收线"),
    ("高置信度结论正确率", "85.7% / 90.0%", "≥0.8 档 85.7%，≥0.7 档 90.0%，均高于 85% 验收线"),
    ("引用可定位率与审计通过率", "100%", "6 专题 0 条不可定位，哈希链与打包自检 100% 通过"),
]
tbl = s.shapes.add_table(len(rows) + 1, 3, Inches(0.9), Inches(1.95), Inches(11.5), Inches(3.6)).table
tbl.columns[0].width = Inches(4.2)
tbl.columns[1].width = Inches(2.0)
tbl.columns[2].width = Inches(5.3)
head = ["指标", "结果", "说明"]
for j, htxt in enumerate(head):
    cell = tbl.cell(0, j)
    cell.text = htxt
    cell.fill.solid()
    cell.fill.fore_color.rgb = NAVY
    for p in cell.text_frame.paragraphs:
        for r in p.runs:
            r.font.size = Pt(14)
            r.font.bold = True
            r.font.color.rgb = WHITE
            r.font.name = "Microsoft YaHei"
for i, row in enumerate(rows, start=1):
    for j, val in enumerate(row):
        cell = tbl.cell(i, j)
        cell.text = val
        cell.fill.solid()
        cell.fill.fore_color.rgb = WHITE if i % 2 else LIGHT
        for p in cell.text_frame.paragraphs:
            for r in p.runs:
                r.font.size = Pt(13)
                r.font.name = "Microsoft YaHei"
                r.font.color.rgb = ACCENT if j == 1 else INK
                r.font.bold = j == 1
text(s, 0.9, 5.85, 11.5, 0.5, ["以上为自建样例集上的自评，正式测试集由赛方统一评测"], size=12, color=GREY)
footer(s, 11)

# ---------- 12 Demo ----------
s = slide_header("Demo 演示：3 分钟主线", "现场演示")
box(s, 0.9, 1.95, 11.5, 3.5, fill=LIGHT, line=RGBColor(0xD3, 0xDC, 0xE5), shape=MSO_SHAPE.ROUNDED_RECTANGLE)
text(s, 0.9, 2.4, 11.5, 1.0, ["【此处嵌入录屏：操作台 → 推理图 → 三级下钻 → 冲突消解 → 置信度 → 人工介入】"],
     size=16, color=GREY, align=PP_ALIGN.CENTER)
text(s, 0.9, 3.5, 11.5, 1.4, ["主线：柬泰边境争端「谁先开火」—— 该题同时具备并列不可判定、冲突消解、少数意见与重启条件"],
     size=14, color=INK, align=PP_ALIGN.CENTER)
text(s, 0.9, 5.65, 11.5, 0.9, ["现场备选：本地 console + 已跑好的运行结果，断网也可演示（模型结果走磁盘缓存）"],
     size=13, color=TEAL, bold=True)
footer(s, 12)

# ---------- 13 工程化与交付 ----------
s = slide_header("工程化与可交付性", "落地能力")
bullets(
    s,
    [
        ("两条部署路径", "现场演示用 Windows 一键脚本；服务器用 Docker Compose，带访问密码"),
        ("可扩展的智能体接入", "第三方智能体经 MCP / HTTP 接入并参与仲裁；本系统也可作为 MCP 服务器对外提供研判能力"),
        ("成本可控", "6 专题全量约 1.5M token，结果有缓存；换模型只改配置，不改代码"),
    ],
    size=18,
)
footer(s, 13)

# ---------- 14 结束 ----------
s = prs.slides.add_slide(BLANK)
box(s, 0, 0, 13.333, 7.5, fill=NAVY)
text(s, 1.0, 2.6, 11.3, 0.9, ["可信，因为每一步都能被指回去"], size=34, color=WHITE, bold=True)
text(s, 1.0, 3.6, 11.3, 0.6, ["结论 → 证据 → 原文段落 → 审计日志"], size=18, color=RGBColor(0xB8, 0xC6, 0xD4))
text(s, 1.0, 5.2, 11.3, 0.5, ["揭榜方：多智研判（Claim-Arbiter）团队"], size=14, color=RGBColor(0x8F, 0xA3, 0xB6))

out = "docs/技术方案-多智能体可信研判与证据链溯源.pptx"
prs.save(out)
print("saved", out, "slides:", len(prs.slides.__iter__.__self__._sldIdLst))
