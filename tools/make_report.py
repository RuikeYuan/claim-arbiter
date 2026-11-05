"""生成瓶颈分析 DOCX（之后转 PDF）。"""

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

NAVY = RGBColor(0x0E, 0x24, 0x3B)
ACCENT = RGBColor(0xC8, 0x6B, 0x2E)
GREY = RGBColor(0x55, 0x60, 0x6B)

doc = Document()
sec = doc.sections[0]
sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
sec.left_margin = sec.right_margin = Cm(2.2)
sec.top_margin = Cm(2.0)
sec.bottom_margin = Cm(2.0)

style = doc.styles["Normal"]
style.font.name = "Microsoft YaHei"
style.font.size = Pt(10.5)
style.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
style.paragraph_format.space_after = Pt(4)
style.paragraph_format.line_spacing = 1.25


def heading(text, size=15, color=NAVY, space_before=14):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(space_before)
    p.paragraph_format.space_after = Pt(6)
    r = p.add_run(text)
    r.font.size = Pt(size)
    r.font.bold = True
    r.font.color.rgb = color
    r.font.name = "Microsoft YaHei"
    r._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    return p


def para(text, size=10.5, color=None, bold=False, indent=0.0):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(4)
    if indent:
        p.paragraph_format.left_indent = Cm(indent)
    r = p.add_run(text)
    r.font.size = Pt(size)
    r.font.bold = bold
    if color:
        r.font.color.rgb = color
    return p


def bullet(text, size=10.5):
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.space_after = Pt(2)
    r = p.add_run(text)
    r.font.size = Pt(size)
    return p


def shade(cell, hexcolor):
    tcPr = cell._tc.get_or_add_tcPr()
    sh = OxmlElement("w:shd")
    sh.set(qn("w:val"), "clear")
    sh.set(qn("w:color"), "auto")
    sh.set(qn("w:fill"), hexcolor)
    tcPr.append(sh)


def table(headers, rows, widths=None, size=9.5):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr = t.rows[0].cells
    for i, h in enumerate(headers):
        hdr[i].text = ""
        p = hdr[i].paragraphs[0]
        r = p.add_run(h)
        r.font.size = Pt(size)
        r.font.bold = True
        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        shade(hdr[i], "0E243B")
    for row in rows:
        cells = t.add_row().cells
        for i, val in enumerate(row):
            cells[i].text = ""
            p = cells[i].paragraphs[0]
            r = p.add_run(str(val))
            r.font.size = Pt(size)
    if widths:
        for row in t.rows:
            for i, w in enumerate(widths):
                row.cells[i].width = Cm(w)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


# ---------------- 标题 ----------------
title = doc.add_paragraph()
title.alignment = WD_ALIGN_PARAGRAPH.LEFT
r = title.add_run("2.2.1 与 2.2.2 提分瓶颈分析")
r.font.size = Pt(22)
r.font.bold = True
r.font.color.rgb = NAVY
r.font.name = "Microsoft YaHei"
r._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")

para("多智能体可信研判与证据链溯源 · 客观分 10 分项诊断 · 2026-11-03", size=10, color=GREY)
doc.add_paragraph()

# ---------------- 1 ----------------
heading("一、两项怎么算分")
table(
    ["", "2.2.1 证据条目匹配（7 分）", "2.2.2 字段抽取准确率（3 分）"],
    [
        ["比对对象", "提交的 evidence.json 与标准证据清单", "仅在精确命中的证据上逐字段比对"],
        ["指标", "P、R、F1（精确 doc_id+para_id → LLM 语义一对一）", "Field_acc = 5 个字段正确率的算术平均"],
        ["档位", "F1≥0.85 且 P、R 均≥0.80 → 7；0.75→5；0.65→3；<0.65 → 0", "≥0.90→3；0.80→2；0.70→1；<0.70 → 0"],
        ["现状", "P 0.41 / R 0.71 / F1 0.517 → 0 分", "0.476 → 0 分"],
    ],
    widths=[2.6, 7.0, 7.0],
)

para("两项目前都是 0 分，合计 10 分全部落空。", bold=True, color=ACCENT)

# ---------------- 2 ----------------
heading("二、2.2.1 的瓶颈：缺一个能排序的信号")
para("数据链条（ds-v28-C）：")
table(
    ["环节", "数量", "说明"],
    [
        ["语料总段落", "7807", "6 个专题"],
        ["结构化抽取", "1647 条", "去重后 1271 个段落"],
        ["提交", "246 条", "supporting + conflicting"],
        ["命中标准证据", "83 条", "提交量里的 34%"],
        ["标准答案总数", "169 条", "候选池已覆盖 147 条（87%）"],
    ],
    widths=[4.0, 3.0, 9.6],
)

para("三个漏点，量级很清楚：")
table(
    ["漏点", "数量", "占比"],
    [
        ["池里已有、没被选出来", "64 条", "标准答案的 38%"],
        ["池里根本没有（初筛/抽取漏）", "22 条", "13%"],
        ["提交的误报", "163 条", "提交量的 66%"],
    ],
    widths=[7.0, 3.0, 6.6],
)

para("结论：找得到（87%），挑不准（34%）。瓶颈 100% 在“1271 条 → 246 条”这一跳。", bold=True)

heading("已实测无效的四种信号", size=13, space_before=10)
table(
    ["信号", "结果"],
    [
        ["confidence 卡阈值", "P 恒定 0.11–0.17，零区分度；压到 147 条反而命中从 84 掉到 57"],
        ["strength=full", "F1 0.25（现状 0.40）"],
        ["来源等级（官方/权威）", "F1 0.16"],
        ["BM25 相关性排序", "F1 最好 0.20"],
    ],
    widths=[5.0, 11.6],
)

para("为什么难：标准答案的标注原则是“这条事实值得抽取”，不是“这段和问题最相关”。",
     bold=True)
para("候选池 1271 条里只有 147 条是标准的（11.6% 的基率），现有挑选员做到 34% 精度，"
     "已经比所有机械规则好一倍——再往上必须引入比较式判断。")

heading("三条可行路径（按可行性排序）", size=13, space_before=10)
bullet("listwise 挑选（推荐）：每 30 条候选一组喂给模型，让它“为这题挑 8 条该引用的”，强制配额 + 跨批融合。"
       "判定标准从“支不支持结论”改成“该不该引用”，正好对应那 64 条被误判为“不支撑”的标准证据。")
bullet("预训练 reranker（bge-reranker 类）：零样本可用，但要下 1GB 模型，本机网络不通；"
       "且优化目标未必对得上标注原则。")
bullet("微调：169 条正样本，训出来就是背样例，不可行。")

# ---------------- 3 ----------------
doc.add_page_break()
heading("三、2.2.2 的瓶颈：规则口径与标准答案错位", space_before=0)
para("字段拆解（最近一次评测）：")
table(
    ["字段", "准确率", "状态", "主要问题"],
    [
        ["数值口径", "0.82", "达标", "稳定，不用动"],
        ["时间", "0.54", "不达标", "提示词原本要求“多日期用；连接”，与“单一时点”口径冲突（已改）"],
        ["主体", "0.45", "不达标", "括号里塞转述渠道；发布方/当事方混用（已部分修）"],
        ["地点", "0.42", "不达标", "系统补全上级行政区、推断原文没写的层级"],
        ["entities", "0.13", "严重不达标", "标准答案里也没数字，而提示词却要求列出数字事实"],
    ],
    widths=[2.6, 2.0, 2.6, 9.4],
)

heading("三个根因", size=13, space_before=10)
bullet("提示词与评分口径冲突：prompts.py 要求 entities 含“关键数字事实（如 241人遇难）”，"
       "但标准答案的 entities 基本不含数字——方向反了。")
bullet("标准答案自身有噪声：标准 entities 里出现“政府部”“经西藏自治区党委”“baike.baidu.com”这类抽取残渣。"
       "我们越干净，P/R 越对不上，而判定要求 P 和 R 同时≥0.8 才算这一条对。")
bullet("字段值没有做字面校验：时间和地点允许模型“填”，但评分要求“原文没写必须留空”，不做校验就会系统性多填。")

heading("可做的确定性修复（不依赖模型排序）", size=13, space_before=10)
table(
    ["规则", "预期"],
    [
        ["时间值里的日期必须在 quote 中可查，否则置空", "0.54 → 0.75+"],
        ["地点必须是 quote 的子串，否则置空", "0.42 → 0.65+"],
        ["entities 只保留 quote 中出现的 + 全称简称归一", "0.13 → 0.4+"],
        ["主体继续补机构别名表（已在做去括号 + 简称转全称）", "0.45 → 0.60"],
    ],
    widths=[10.6, 6.0],
)
para("四条做完，Field_acc 有机会从 0.476 到 0.70–0.75，拿到 1 分。"
     "要 2 分需 0.80，3 分需 0.90——entities 那关几乎拿不到。")

# ---------------- 4 ----------------
heading("四、两项的关系与优先级")
bullet("2.2.2 建立在 2.2.1 的命中集上：精确命中只有约 100 条，样本很小，一条对错就是 1 个百分点。"
       "所以 2.2.1 一动，2.2.2 的数字必然跟着抖。")
bullet("2.2.1 是 7 分，2.2.2 是 3 分：同样的工程量，优先做 2.2.1。")
bullet("2.2.2 确定性最高（改规则就能看到数），2.2.1 需要先做实验验证。")

heading("五、建议顺序")
para("1. 先做 listwise 离线实验（3 个专题、约 30 次调用），拿到 P/R/F1 曲线再决定要不要改流水线——"
     "这是 7 分项的唯一机会。")
para("2. 同时并行做 2.2.2 的四条字面校验（纯代码，不花 API），拿 1 分。")
para("3. 两项都验证过再合并进主流程，避免互相污染。")

para("注：以上数字均来自自建样例集（6 专题 / 18 题）的自评，正式测试集由赛方统一评测。",
     size=9, color=GREY)

out = "docs/提分瓶颈-2.2.1与2.2.2.docx"
doc.save(out)
print("saved", out)
