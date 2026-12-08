#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 report/外卖配送站点选址实验报告.md 生成排版好的 docx。

用法：
    .tools/venv/bin/python report/make_report_docx.py
    .tools/venv/bin/python report/make_report_docx.py --check

设计说明：
- 只依赖 python-docx。Markdown 只解析报告实际用到的子集：封面元数据、二/三级标题、
  段落、有序/无序列表、围栏代码块、Markdown 表格、图片 + 图题、表题、超链接、粗体/斜体。
- 版式按 docs/SPEC.md §4：A4、上下 2.5cm / 左右 2.0cm、正文宋体小四 1.5 倍行距首行缩进
  2 字符、标题黑体、三线表、图题居中五号、代码块等宽灰底、页眉页脚页码、封面不显示页眉页脚。
- 图片缺失时不会中断生成，而是插入醒目的占位段落，方便阶段 A 先出骨架。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
MD_PATH = ROOT / "report" / "外卖配送站点选址实验报告.md"
OUT_PATH = ROOT / "report" / "外卖配送站点选址实验报告.docx"
ASSETS = ROOT / "assets"

SONG = "宋体"
HEI = "黑体"
MONO = "Consolas"
BODY_PT = 10.5        # 五号
CAPTION_PT = 9        # 小五
CODE_PT = 8.5
BODY_LINE = 1.25      # 正文行距
IMG_WIDTH_CM = 11.0   # 未在 IMAGE_WIDTHS 中登记时的默认宽度


# ---------------------------------------------------------------------------
# 底层 XML 小工具
# ---------------------------------------------------------------------------
def set_run_font(run, name=SONG, size=BODY_PT, bold=False, italic=False,
                 color=None):
    run.font.name = name
    run.font.size = Pt(size)
    run.bold = bold
    run.italic = italic
    if color is not None:
        run.font.color.rgb = color
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rfonts.set(qn(attr), name)
    lang = rpr.find(qn("w:lang"))
    if lang is None:
        lang = OxmlElement("w:lang")
        rpr.append(lang)
    lang.set(qn("w:val"), "en-US")
    lang.set(qn("w:eastAsia"), "zh-CN")


def set_para_format(paragraph, *, first_indent_chars=0, line=BODY_LINE,
                    before=0, after=0, align=None, keep_with_next=False,
                    left_indent_chars=0, hanging_chars=0):
    pf = paragraph.paragraph_format
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    if line:
        pf.line_spacing = line
    else:
        pf.line_spacing_rule = WD_LINE_SPACING.SINGLE
    pf.first_line_indent = None
    ppr = paragraph._element.get_or_add_pPr()
    ind = ppr.find(qn("w:ind"))
    if ind is None:
        ind = OxmlElement("w:ind")
        ppr.append(ind)
    if first_indent_chars:
        ind.set(qn("w:firstLineChars"), str(int(first_indent_chars * 100)))
        ind.set(qn("w:firstLine"), str(int(first_indent_chars * BODY_PT * 20)))
    if left_indent_chars:
        ind.set(qn("w:leftChars"), str(int(left_indent_chars * 100)))
        ind.set(qn("w:left"), str(int(left_indent_chars * BODY_PT * 20)))
    if hanging_chars:
        ind.set(qn("w:hangingChars"), str(int(hanging_chars * 100)))
        ind.set(qn("w:hanging"), str(int(hanging_chars * BODY_PT * 20)))
    if align is not None:
        paragraph.alignment = align
    pf.keep_with_next = keep_with_next
    # 兜底：修正 ind 与 jc 的子元素顺序（某些 API 调用顺序会使 ind 落到 jc 之后）
    jc = ppr.find(qn("w:jc"))
    ind = ppr.find(qn("w:ind"))
    if jc is not None and ind is not None:
        children = list(ppr)
        if children.index(ind) > children.index(jc):
            ppr.remove(ind)
            ppr.insert(children.index(jc), ind)


def shade_paragraph(paragraph, fill="F4F4F4"):
    ppr = paragraph._element.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    ppr.insert_element_before(
        shd, "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap",
        "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN",
        "w:bidi", "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind",
        "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
        "w:textDirection", "w:textAlignment", "w:textboxTightWrap",
        "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr",
        "w:pPrChange")


def para_bottom_border(paragraph, sz=6, color="808080"):
    ppr = paragraph._element.get_or_add_pPr()
    pbdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(sz))
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), color)
    pbdr.append(bottom)
    ppr.insert_element_before(
        pbdr, "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku",
        "w:wordWrap", "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE",
        "w:autoSpaceDN", "w:bidi", "w:adjustRightInd", "w:snapToGrid",
        "w:spacing", "w:ind", "w:contextualSpacing", "w:mirrorIndents",
        "w:suppressOverlap", "w:jc", "w:textDirection", "w:textAlignment",
        "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle",
        "w:rPr", "w:sectPr", "w:pPrChange")


def add_field(paragraph, instr, text="1", size=9):
    run = paragraph.add_run()
    set_run_font(run, SONG, size)
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    run._r.append(fld_begin)
    instr_el = OxmlElement("w:instrText")
    instr_el.set(qn("xml:space"), "preserve")
    instr_el.text = f" {instr} "
    run._r.append(instr_el)
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    run._r.append(fld_sep)
    run2 = paragraph.add_run(text)
    set_run_font(run2, SONG, size)
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run2._r.append(fld_end)


def add_hyperlink(paragraph, url, text, size=BODY_PT, color="1F5FBF"):
    part = paragraph.part
    r_id = part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)
    new_run = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    rfonts = OxmlElement("w:rFonts")
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rfonts.set(qn(attr), SONG)
    rpr.append(rfonts)
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), str(int(size * 2)))
    rpr.append(sz)
    szcs = OxmlElement("w:szCs")
    szcs.set(qn("w:val"), str(int(size * 2)))
    rpr.append(szcs)
    c = OxmlElement("w:color")
    c.set(qn("w:val"), color)
    rpr.append(c)
    u = OxmlElement("w:u")
    u.set(qn("w:val"), "single")
    rpr.append(u)
    new_run.append(rpr)
    t = OxmlElement("w:t")
    t.set(qn("xml:space"), "preserve")
    t.text = text
    new_run.append(t)
    hyperlink.append(new_run)
    paragraph._p.append(hyperlink)


def set_table_borders_threeline(table, header_rows=1):
    tbl = table._tbl
    tbl_pr = tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        if edge in ("top", "bottom"):
            el.set(qn("w:val"), "single")
            el.set(qn("w:sz"), "12")
            el.set(qn("w:color"), "000000")
        else:
            el.set(qn("w:val"), "none")
            el.set(qn("w:sz"), "0")
            el.set(qn("w:color"), "auto")
        borders.append(el)
    tbl_pr.insert_element_before(
        borders, "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook",
        "w:tblCaption", "w:tblDescription")
    # 表头行下边线（细）
    for row in table.rows[:header_rows]:
        for cell in row.cells:
            tc_pr = cell._tc.get_or_add_tcPr()
            tc_borders = OxmlElement("w:tcBorders")
            bottom = OxmlElement("w:bottom")
            bottom.set(qn("w:val"), "single")
            bottom.set(qn("w:sz"), "6")
            bottom.set(qn("w:color"), "000000")
            tc_borders.append(bottom)
            tc_pr.append(tc_borders)


def set_table_layout(table):
    tbl_pr = table._tbl.tblPr
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "autofit")
    tbl_pr.insert_element_before(
        layout, "w:tblCellMar", "w:tblLook", "w:tblCaption", "w:tblDescription")


def set_repeat_header(row):
    tr_pr = row._tr.get_or_add_trPr()
    tbl_header = OxmlElement("w:tblHeader")
    tbl_header.set(qn("w:val"), "true")
    tr_pr.append(tbl_header)


# ---------------------------------------------------------------------------
# 文档样式
# ---------------------------------------------------------------------------
def build_document() -> Document:
    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Cm(21.0)
    sec.page_height = Cm(29.7)
    sec.top_margin = Cm(2.2)
    sec.bottom_margin = Cm(2.2)
    sec.left_margin = Cm(1.9)
    sec.right_margin = Cm(1.9)
    sec.header_distance = Cm(1.4)
    sec.footer_distance = Cm(1.4)
    sec.different_first_page_header_footer = True

    # 正文样式
    normal = doc.styles["Normal"]
    normal.font.name = SONG
    normal.font.size = Pt(BODY_PT)
    rpr = normal.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rfonts.set(qn(attr), SONG)

    # 页眉
    header = sec.header
    hp = header.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_para_format(hp, line=1.0, align=WD_ALIGN_PARAGRAPH.CENTER)
    hr = hp.add_run("人工智能导论 · 机器学习实验")
    set_run_font(hr, SONG, 9, color=RGBColor(0x40, 0x40, 0x40))
    para_bottom_border(hp, sz=4, color="A0A0A0")

    # 页脚：第 X 页 / 共 Y 页
    footer = sec.footer
    fp = footer.paragraphs[0]
    set_para_format(fp, line=1.0, align=WD_ALIGN_PARAGRAPH.CENTER)
    r1 = fp.add_run("第 ")
    set_run_font(r1, SONG, 9)
    add_field(fp, "PAGE")
    r2 = fp.add_run(" 页 / 共 ")
    set_run_font(r2, SONG, 9)
    add_field(fp, "NUMPAGES")
    r3 = fp.add_run(" 页")
    set_run_font(r3, SONG, 9)
    return doc


# ---------------------------------------------------------------------------
# Markdown 解析
# ---------------------------------------------------------------------------
TOKEN_RE = re.compile(
    r"(\*\*.+?\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\)|\*[^*\n]+\*)"
)


def add_inline(paragraph, text, size=BODY_PT, base_bold=False, base_italic=False):
    """解析 **粗体**、*斜体*、`代码`、[链接](url)。"""
    pos = 0
    for m in TOKEN_RE.finditer(text):
        if m.start() > pos:
            r = paragraph.add_run(text[pos:m.start()])
            set_run_font(r, SONG, size, bold=base_bold, italic=base_italic)
        tok = m.group(0)
        if tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
            r = paragraph.add_run(tok[2:-2])
            set_run_font(r, SONG, size, bold=True, italic=base_italic)
        elif tok.startswith("`") and tok.endswith("`"):
            r = paragraph.add_run(tok[1:-1])
            set_run_font(r, MONO, size - 1, bold=base_bold)
        elif tok.startswith("[") and "](" in tok:
            label, url = tok[1:].split("](", 1)
            add_hyperlink(paragraph, url[:-1], label, size)
        elif tok.startswith("*") and tok.endswith("*") and len(tok) > 2:
            r = paragraph.add_run(tok[1:-1])
            set_run_font(r, SONG, size, bold=base_bold, italic=True)
        pos = m.end()
    if pos < len(text):
        r = paragraph.add_run(text[pos:])
        set_run_font(r, SONG, size, bold=base_bold, italic=base_italic)


def add_body_paragraph(doc, text):
    p = doc.add_paragraph()
    set_para_format(p, first_indent_chars=2, line=BODY_LINE,
                    align=WD_ALIGN_PARAGRAPH.JUSTIFY)
    add_inline(p, text)
    return p


def add_caption(doc, text, kind="figure"):
    p = doc.add_paragraph()
    set_para_format(p, line=1.0, before=3, after=3,
                    align=WD_ALIGN_PARAGRAPH.CENTER)
    if kind == "table":
        for run in []:
            pass
        r = p.add_run(text)
        set_run_font(r, SONG, CAPTION_PT, bold=True)
    else:
        r = p.add_run(text)
        set_run_font(r, SONG, CAPTION_PT)
    p.paragraph_format.keep_with_next = kind == "table"


def add_heading(doc, text, level):
    """level=1 → 章（一、二、…），level=2 → 节（1.1），level=3 → 小节。"""
    p = doc.add_paragraph()
    if level == 1:
        set_para_format(p, line=1.25, before=8, after=4,
                        align=WD_ALIGN_PARAGRAPH.CENTER, keep_with_next=True)
        r = p.add_run(text)
        set_run_font(r, HEI, 16, bold=True)
    elif level == 2:
        set_para_format(p, line=1.25, before=6, after=2, keep_with_next=True)
        r = p.add_run(text)
        set_run_font(r, HEI, 13, bold=True)
    else:
        set_para_format(p, line=1.25, before=4, after=2, keep_with_next=True)
        r = p.add_run(text)
        set_run_font(r, HEI, 11.5, bold=True)
    return p


def add_code_block(doc, code_lines, lang=""):
    p = doc.add_paragraph()
    set_para_format(p, line=1.0, before=4, after=6,
                    align=WD_ALIGN_PARAGRAPH.LEFT, left_indent_chars=0)
    shade_paragraph(p, "F2F2F2")
    for i, line in enumerate(code_lines):
        if i:
            p.add_run().add_break(WD_BREAK.LINE)
        r = p.add_run(line if line else " ")
        set_run_font(r, MONO, CODE_PT)
    return p


def add_list_item(doc, text, ordered):
    p = doc.add_paragraph()
    set_para_format(p, line=BODY_LINE, before=0, after=0,
                    align=WD_ALIGN_PARAGRAPH.JUSTIFY,
                    left_indent_chars=2, hanging_chars=1)
    prefix = ""
    if not ordered:
        prefix = "· "
    add_inline(p, prefix + text)
    return p


#: 报告图宽度（cm），按 QA/用户要求逐图指定
IMAGE_WIDTHS = {
    "fig_sites.png": 11.0,
    "fig_elbow.png": 10.0,
    "fig_convergence.png": 10.0,
    "fig_init_compare.png": 10.0,
    "fig_metrics.png": 11.0,
    "fig_site_overview.png": 9.0,
    "fig_site_clusters.png": 12.0,
    "fig_site_compare.png": 8.0,
    "fig_concept_map.png": 9.0,
}


def _png_size(path):
    """读取 PNG 宽高（像素），失败返回 None。用于避免把小图放大到模糊。"""
    try:
        import struct
        with open(path, "rb") as fh:
            head = fh.read(24)
        if head[:8] != b"\x89PNG\r\n\x1a\n":
            return None
        return struct.unpack(">II", head[16:24])
    except OSError:
        return None


def add_image(doc, alt, src):
    path = (MD_PATH.parent / src).resolve()
    p = doc.add_paragraph()
    set_para_format(p, line=1.0, before=4, after=0,
                    align=WD_ALIGN_PARAGRAPH.CENTER, keep_with_next=True)
    if path.exists():
        try:
            run = p.add_run()
            width = Cm(IMAGE_WIDTHS.get(path.name, IMG_WIDTH_CM))
            size = _png_size(path)
            if size:
                px_w, px_h = size
                # 150 dpi 下的自然尺寸，避免小图被拉伸；大图按版心宽度缩放
                natural = Cm(px_w / 150 * 2.54)
                if natural < width:
                    width = natural
            shape = run.add_picture(str(path), width=width)
            max_h = Cm(12.0)
            if shape.height > max_h:  # 竖版图（如整页截图、概念图）按最大高度缩放
                ratio = max_h / shape.height
                shape.height = max_h
                shape.width = int(shape.width * ratio)
        except Exception as exc:  # noqa: BLE001
            r = p.add_run(f"[图片无法插入：{src}（{exc}）]")
            set_run_font(r, SONG, CAPTION_PT)
    else:
        r = p.add_run(f"[待插入图片：{alt} —— {src}]")
        set_run_font(r, SONG, CAPTION_PT, color=RGBColor(0xB0, 0x30, 0x30))
    return p


def add_md_table(doc, rows):
    header, body = rows[0], rows[1:]
    ncol = len(header)
    table = doc.add_table(rows=1 + len(body), cols=ncol)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_layout(table)
    for j, text in enumerate(header):
        cell = table.rows[0].cells[j]
        cell.text = ""
        para = cell.paragraphs[0]
        set_para_format(para, line=1.0, before=2, after=2,
                        align=WD_ALIGN_PARAGRAPH.CENTER)
        add_inline(para, text, size=CAPTION_PT, base_bold=True)
    set_repeat_header(table.rows[0])
    for i, row in enumerate(body, start=1):
        for j in range(ncol):
            text = row[j] if j < len(row) else ""
            cell = table.rows[i].cells[j]
            cell.text = ""
            para = cell.paragraphs[0]
            set_para_format(para, line=1.0, before=2, after=2,
                            align=WD_ALIGN_PARAGRAPH.CENTER)
            add_inline(para, text, size=CAPTION_PT)
    set_table_borders_threeline(table)
    # 表后留一点空隙
    gap = doc.add_paragraph()
    set_para_format(gap, line=1.0, before=0, after=0)
    gap.paragraph_format.space_after = Pt(4)
    return table


# ---------------------------------------------------------------------------
# 封面
# ---------------------------------------------------------------------------
def parse_front_matter(lines):
    title = ""
    meta = {}
    for line in lines:
        if line.startswith("# ") and not title:
            title = line[2:].strip()
        elif line.startswith(">"):
            content = line[1:].strip()
            if "：" in content:
                key, value = content.split("：", 1)
                meta[key.strip()] = value.strip()
    return title, meta


def add_cover(doc, title, meta):
    for _ in range(3):
        p = doc.add_paragraph()
        set_para_format(p, line=1.0)

    p = doc.add_paragraph()
    set_para_format(p, line=1.5, after=4, align=WD_ALIGN_PARAGRAPH.CENTER)
    r = p.add_run("人工智能导论")
    set_run_font(r, HEI, 22, bold=True)

    p = doc.add_paragraph()
    set_para_format(p, line=1.5, after=30, align=WD_ALIGN_PARAGRAPH.CENTER)
    r = p.add_run("课程实践项目实验报告")
    set_run_font(r, HEI, 16)

    p = doc.add_paragraph()
    set_para_format(p, line=1.5, before=10, after=10,
                    align=WD_ALIGN_PARAGRAPH.CENTER)
    r = p.add_run(title or "基于 K-means 聚类的外卖配送站点选址实验")
    set_run_font(r, HEI, 24, bold=True)

    p = doc.add_paragraph()
    set_para_format(p, line=1.5, after=8, align=WD_ALIGN_PARAGRAPH.CENTER)
    r = p.add_run("—— 用无监督学习回答：站点开在哪，骑手跑得最少？")
    set_run_font(r, SONG, 12)

    for _ in range(4):
        p = doc.add_paragraph()
        set_para_format(p, line=1.0)

    info = [
        ("姓    名", meta.get("作者", "")),
        ("学    号", meta.get("学号", "")),
    ]
    for key in ("班级", "指导教师"):
        if meta.get(key):
            info.append(("班    级" if key == "班级" else "指导教师", meta[key]))
    info.append(("日    期", meta.get("日期", "")))
    for label, value in info:
        p = doc.add_paragraph()
        set_para_format(p, line=1.5, before=2, after=2,
                        align=WD_ALIGN_PARAGRAPH.CENTER)
        r = p.add_run(label + "：")
        set_run_font(r, SONG, 14)
        val = value if value else "　" * 10
        r = p.add_run(val)
        set_run_font(r, SONG, 14)
        r.font.underline = True

    for _ in range(3):
        p = doc.add_paragraph()
        set_para_format(p, line=1.0)

    repo = meta.get("仓库", "https://github.com/darrenzhai-coder/K-means")
    p = doc.add_paragraph()
    set_para_format(p, line=1.5, align=WD_ALIGN_PARAGRAPH.CENTER)
    r = p.add_run("项目仓库：")
    set_run_font(r, SONG, 10.5)
    add_hyperlink(p, repo, repo, size=10.5)

    # 分页进入正文
    page_break = doc.add_paragraph()
    page_break.add_run().add_break(WD_BREAK.PAGE)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def build(md_path: Path, out_path: Path) -> dict:
    text = md_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    warnings: list[str] = []

    # 找到正文起点（跳过封面块到第一个 "## "）
    body_start = 0
    for i, line in enumerate(lines):
        if line.startswith("## "):
            body_start = i
            break
    cover_lines = lines[:body_start]
    title, meta = parse_front_matter(cover_lines)

    doc = build_document()
    add_cover(doc, title, meta)

    i = body_start
    n = len(lines)
    while i < n:
        raw = lines[i]
        line = raw.rstrip()

        if not line.strip():
            i += 1
            continue
        # 注释跳过
        if line.lstrip().startswith("<!--"):
            while i < n and lines[i].strip() != "":
                i += 1
            continue
        # 标题
        if line.startswith("#### "):
            add_heading(doc, line[5:].strip(), 3)
            i += 1
            continue
        if line.startswith("### "):
            add_heading(doc, line[4:].strip(), 2)
            i += 1
            continue
        if line.startswith("## "):
            add_heading(doc, line[3:].strip(), 1)
            i += 1
            continue
        if line.startswith("# "):
            add_heading(doc, line[2:].strip(), 1)
            i += 1
            continue
        # 分隔线
        if re.fullmatch(r"-{3,}", line.strip()):
            i += 1
            continue
        # 图片
        m = re.match(r"!\[(.*?)\]\((.+?)\)\s*$", line)
        if m:
            add_image(doc, m.group(1), m.group(2))
            i += 1
            continue
        # 图题 *图 1 ...*
        if re.match(r"^\*图\s*\d+.*\*$", line.strip()):
            add_caption(doc, line.strip()[1:-1], "figure")
            i += 1
            continue
        # 表题 **表 1 ...**
        if re.match(r"^\*\*表\s*\d+.*\*\*$", line.strip()):
            add_caption(doc, line.strip()[2:-2], "table")
            i += 1
            continue
        # 代码块
        if line.startswith("```"):
            lang = line[3:].strip()
            code = []
            i += 1
            while i < n and not lines[i].startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1  # 跳过结束围栏
            add_code_block(doc, code, lang)
            continue
        # 表格
        if line.startswith("|") and line.endswith("|"):
            block = []
            while i < n and lines[i].strip().startswith("|"):
                block.append(lines[i].strip())
                i += 1
            parsed = []
            for k, row in enumerate(block):
                cells = [c.strip() for c in row.strip("|").split("|")]
                if k == 1 and all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                    continue
                parsed.append(cells)
            if len(parsed) >= 2:
                add_md_table(doc, parsed)
            continue
        # 列表
        om = re.match(r"^(\d+)\.\s+(.*)$", line)
        if om:
            add_list_item(doc, line, ordered=True)
            i += 1
            continue
        if re.match(r"^[-*]\s+", line):
            add_list_item(doc, line[2:].strip(), ordered=False)
            i += 1
            continue
        # 引用块（正文内）
        if line.startswith(">"):
            p = doc.add_paragraph()
            set_para_format(p, line=1.5, left_indent_chars=2,
                            align=WD_ALIGN_PARAGRAPH.JUSTIFY)
            add_inline(p, line[1:].strip())
            i += 1
            continue
        # 普通段落
        add_body_paragraph(doc, line)
        i += 1

    # 核心属性
    props = doc.core_properties
    props.title = title
    props.author = meta.get("作者", "")
    props.subject = "人工智能导论课程实践项目实验报告"
    props.comments = "由 report/make_report_docx.py 从 Markdown 源生成"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))
    return {"md": md_path, "docx": out_path, "warnings": warnings}


def check(docx_path: Path, md_path: Path) -> int:
    """生成后自检：字数、表格、图片、图片缺失、占位符。"""
    doc = Document(str(docx_path))
    text_md = md_path.read_text(encoding="utf-8")
    text = "\n".join(p.text for p in doc.paragraphs)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                text += "\n" + cell.text
    cjk = re.findall(r"[\u4e00-\u9fff]", text)
    print(f"[check] docx: {docx_path}  ({docx_path.stat().st_size/1024:.1f} KB)")
    print(f"[check] 段落 {len(doc.paragraphs)}，表格 {len(doc.tables)}，"
          f"内嵌图片 {len(doc.inline_shapes)}")
    print(f"[check] 汉字数（含表格）{len(cjk)}")
    missing = re.findall(r"\[待插入图片：[^\]]+\]", text)
    print(f"[check] 缺失图片占位 {len(missing)} 处")
    for item in missing:
        print("        -", item)
    todos = [ln for ln in md_path.read_text(encoding="utf-8").splitlines()
             if "TODO" in ln or "待填" in ln]
    print(f"[check] 源文件 TODO/待填标记 {len(todos)} 处")
    for item in todos:
        print("        -", item.strip()[:120])
    gh_placeholder = len(re.findall(r"github\.com/OWNER/REPO", text))
    gh_real = len(re.findall(r"github\.com/darrenzhai-coder/K-means", text))
    print(f"[check] GitHub 仓库链接 {gh_real} 次，占位链接 {gh_placeholder} 次")
    if gh_placeholder:
        print("[check][WARN] 仍有 OWNER/REPO 占位链接，提交前必须替换")
    print(f"[check] 估算页数约 {estimate_pages(doc):.1f} 页（启发式估算，最终以 Word/WPS 打开为准）")

    # 图表编号连续性 + 正文引用检查（以 Markdown 源为准，docx 正文可能有"图 1 左图…"这类行首引用）
    md_lines = md_path.read_text(encoding="utf-8").splitlines()
    fig_nums = [int(m.group(1)) for line in md_lines
                for m in [re.match(r"^\*图\s*(\d+).*\*$", line.strip())] if m]
    tab_nums = [int(m.group(1)) for line in md_lines
                for m in [re.match(r"^\*\*表\s*(\d+).*\*\*$", line.strip())] if m]
    body_text = "\n".join(
        line for line in md_lines
        if not re.match(r"^\*\*?[图表]\s*\d+", line.strip()))
    for name, nums in (("图", fig_nums), ("表", tab_nums)):
        if nums:
            ok = nums == list(range(1, len(nums) + 1))
            print(f"[check] {name}题 {len(nums)} 个，编号{'连续' if ok else '不连续：' + str(nums)}")
            missing_ref = [n for n in nums
                           if len(re.findall(rf"{name}\s*{n}(?![0-9])", body_text)) < 1]
            if missing_ref:
                print(f"[check][WARN] {name} {missing_ref} 正文未引用")
        else:
            print(f"[check] {name}题 0 个")
    # 章节完整性
    for chap in ("一、", "二、", "三、", "四、", "五、", "六、", "七、", "八、"):
        if f"## {chap}" not in text_md:
            print(f"[check][WARN] 缺少第 {chap} 章")
    if "待网站截图" in text_md or "TODO" in text_md:
        print("[check][WARN] 源文件仍含待补占位内容")
    return 0


def estimate_pages(doc) -> float:
    """粗估页数：按正文 40 个汉字/行、行高 18pt、正文区高 24.7cm 计算，
    图片按 15.2cm 宽和实际宽高比折算高度。仅用于早期自查，不替代 Word 分页。"""
    import math
    line_cm = BODY_PT * BODY_LINE / 72 * 2.54   # 10.5pt × 1.25 行距
    page_cm = 29.7 - 2.2 - 2.2
    content_cm = 21.0 - 1.9 - 1.9
    chars_per_line = content_cm / (BODY_PT / 72 * 2.54)
    usable_cm = 0.0
    for para in doc.paragraphs:
        t = para.text
        if not t.strip():
            size = 12
            usable_cm += line_cm * 0.6
            continue
        units = sum(1.0 if ord(c) > 0x2E80 else 0.5 for c in t)
        # 按比例估算行数（不逐段向上取整，避免高估整页数）
        usable_cm += max(1.0, units / chars_per_line) * line_cm
    for shape in doc.inline_shapes:
        w_cm = shape.width / 360000
        h_cm = shape.height / 360000
        usable_cm += h_cm + 0.6
    for table in doc.tables:
        usable_cm += (len(table.rows) * 0.55 + 0.4)
    usable_cm += 3.0  # 封面额外留白
    return usable_cm / page_cm + 1.0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--md", type=Path, default=MD_PATH)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    parser.add_argument("--check", action="store_true", help="生成后自检")
    args = parser.parse_args()

    if not args.md.exists():
        print(f"找不到 Markdown 源文件：{args.md}", file=sys.stderr)
        return 1
    info = build(args.md, args.out)
    print(f"[build] 已生成 {info['docx']}")
    if args.check:
        return check(args.out, args.md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
