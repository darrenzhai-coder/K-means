#!/usr/bin/env python3
"""docx 结构/内容检查器（供 qa/test_report.py 调用）。

需要用带 python-docx 的解释器运行（本仓库约定 .tools/venv/bin/python）：

    .tools/venv/bin/python qa/docx_inspect.py > qa/docx_inspect.json

输出 JSON：段落/表格/内嵌图片数量、页眉页脚、页面尺寸与页边距、超链接目标、
图题/表题、是否含占位符/TODO、是否含关键数字与旧数字、汉字数等。
"""

from __future__ import annotations

import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCX = ROOT / "report" / "外卖配送站点选址实验报告.docx"

#: 数据定稿（20:11:42 results.json）后应出现的数字
KEY_NUMBERS = [
    "1.2005", "1.2018", "1.047", "0.864", "24/30", "28/30",
    "12.9%", "35.3%", "68.2%", "438.4", "1155.8", "4845",
    "+0.5%", "±0.5%", "1.428", "1.244", "2.858", "1.849",
]
#: 旧版数据/错误口径（出现即视为残留）
STALE = [
    "1.1976", "1.197642", "13.0%", "15.2%", "35.4%", "68.6%",
    "3/30", "7/30", "8.0→6.8", "6.8", "1e-9 命中",
]
PLACEHOLDER = ["OWNER", "REPO", "TBD", "TODO", "FIXME", "占位", "待填", "待补", "XXX"]


def main() -> int:
    from docx import Document

    out: dict = {"path": str(DOCX), "exists": DOCX.exists()}
    if not DOCX.exists():
        print(json.dumps(out, ensure_ascii=False))
        return 0
    d = Document(str(DOCX))

    para_texts = [p.text for p in d.paragraphs]
    table_texts: list[str] = []
    for t in d.tables:
        for row in t.rows:
            for cell in row.cells:
                table_texts.append(cell.text)
    all_text = "\n".join(para_texts + table_texts)

    out.update({
        "size_bytes": DOCX.stat().st_size,
        "paragraphs": len(d.paragraphs),
        "tables": len(d.tables),
        "table_rows": [len(t.rows) for t in d.tables],
        "table_cols": [len(t.columns) for t in d.tables],
        "inline_shapes": len(d.inline_shapes),
        "sections": len(d.sections),
        "media": [],
        "hyperlinks": [],
        "headers": [],
        "footers": [],
        "header_fields": [],
        "footer_fields": [],
        "page": None,
        "heading_formats": [],
        "body_formats": [],
        "cjk_chars": len(re.findall(r"[\u4e00-\u9fff]", all_text)),
        "key_numbers": {n: (n in all_text) for n in KEY_NUMBERS},
        "stale_hits": [],
        "placeholders": [p for p in PLACEHOLDER if p in all_text],
        "fig_captions": [],
        "tab_captions": [],
        "fig_numbers": [],
        "tab_numbers": [],
        "has_garbled_boxes": False,
        "heading_texts": [],
        "image_extents": [],
    })

    # 媒体（zip 内）与图片尺寸
    with zipfile.ZipFile(DOCX) as z:
        media = [n for n in z.namelist() if n.startswith("word/media/")]
        out["media"] = [{"name": n, "bytes": z.getinfo(n).file_size} for n in media]
        doc_xml = z.read("word/document.xml").decode("utf-8", "ignore")
    out["has_garbled_boxes"] = bool(re.search(r"[\uFFFD]", all_text))

    # 页眉页脚域（PAGE / NUMPAGES）
    with zipfile.ZipFile(DOCX) as z:
        for name in z.namelist():
            if name.startswith("word/header") or name.startswith("word/footer"):
                xml = z.read(name).decode("utf-8", "ignore")
                fields = re.findall(r"instrText[^>]*>\s*([A-Za-z]+)\s*<", xml)
                fields = [f.upper() for f in fields if f.strip()]
                (out["header_fields"] if "header" in name else out["footer_fields"]).extend(fields)

    # 标题/正文格式抽样（验证「标题黑体分级、正文宋体小四」）
    def fmt(p):
        pf = p.paragraph_format
        r = p.runs[0] if p.runs else None
        return {"text": p.text.strip()[:40],
                "size_pt": (r.font.size.pt if (r and r.font.size) else None),
                "font": (r.font.name if r else None),
                "bold": (r.font.bold if r else None),
                "align": str(pf.alignment),
                "first_indent_pt": (round(pf.first_line_indent.pt, 1)
                                    if pf.first_line_indent is not None else None),
                "line_spacing": pf.line_spacing}
    for p in d.paragraphs:
        ts = p.text.strip()
        if ts in ("外卖配送站点选址实验报告", "摘要", "一、实验背景与目的",
                  "五、实验设计与结果分析", "参考文献", "附录"):
            out["heading_formats"].append(fmt(p))
    body_cjk = [p for p in d.paragraphs if len(p.text.strip()) > 60
                and re.search(r"[\u4e00-\u9fff]", p.text)]
    for p in body_cjk[:3]:
        out["body_formats"].append(fmt(p))

    for s in d.sections:
        out["headers"].append(" | ".join(p.text for p in s.header.paragraphs if p.text.strip()))
        out["footers"].append(" | ".join(p.text for p in s.footer.paragraphs if p.text.strip()))
        out["page"] = {
            "w_cm": round(s.page_width.cm, 2), "h_cm": round(s.page_height.cm, 2),
            "ml_cm": round(s.left_margin.cm, 2), "mr_cm": round(s.right_margin.cm, 2),
            "mt_cm": round(s.top_margin.cm, 2), "mb_cm": round(s.bottom_margin.cm, 2),
        }

    for r in d.part.rels.values():
        if "hyperlink" in r.reltype:
            out["hyperlinks"].append(r.target_ref)

    # 图题/表题：形如「图 3 ...」「表 7 ...」，排除正文里以「图 3 给出/表 4 是」开头的引用句
    def is_caption(t: str, kind: str) -> bool:
        t = t.strip()
        if not re.match(rf"^{kind}\s*\d+", t):
            return False
        # 图题通常较长但居中独立；正文引用句常含「是/给出/暴露/中」等动词且很长
        if re.match(rf"^图\s*\d+\s*(给|是|中|展示|截取|左图有|由)", t):
            return False
        if re.match(rf"^表\s*\d+\s*(是|汇总|暴露|给出|把|中)", t):
            return False
        # 图题/表题不带句号；正文引用句通常以「。」结尾
        if t.endswith("。"):
            return False
        return True

    for t in para_texts:
        ts = t.strip()
        if is_caption(ts, "图"):
            out["fig_captions"].append(ts)
            m = re.match(r"^图\s*(\d+)", ts)
            if m:
                out["fig_numbers"].append(int(m.group(1)))
        if is_caption(ts, "表"):
            out["tab_captions"].append(ts)
            m = re.match(r"^表\s*(\d+)", ts)
            if m:
                out["tab_numbers"].append(int(m.group(1)))

    # 标题结构（样式名 Heading *）
    for p in d.paragraphs:
        if p.style is not None and p.style.name.startswith("Heading"):
            out["heading_texts"].append(p.text.strip())

    out["image_extents"] = [
        {"w_emu": int(sh.width), "h_emu": int(sh.height),
         "w_cm": round(int(sh.width) / 360000, 2), "h_cm": round(int(sh.height) / 360000, 2)}
        for sh in d.inline_shapes
    ]

    # 残留旧数字定位（便于报告引用）
    for s in STALE:
        if s in all_text:
            i = all_text.find(s)
            out["stale_hits"].append({"token": s, "context": all_text[max(0, i - 50):i + 50].replace("\n", " ")})
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
