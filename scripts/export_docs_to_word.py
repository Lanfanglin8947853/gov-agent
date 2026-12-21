"""将 docs/ 目录下的核心 Markdown 报告批量编译为排版规范的 Word (.docx) 正式文档。

特性：
- 自动设置中西文字体（微软雅黑 / Consolas），标题层级清晰
- 自动解析 Markdown 表格（渲染深蓝表头底色、白色加粗表头字与网格边框）
- 自动解析引用块、无序/有序列表、行内加粗/代码及代码块

用法：
    PYTHONPATH=. .venv/bin/python scripts/export_docs_to_word.py
"""
import re
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
DOCS_DIR = ROOT / "docs"

TARGETS = [
    "STAGE5_MOBILE_WECHAT_SURVEY.md",
    "FINAL_SUMMARY_AND_RESEARCH_DIRECTIONS.md",
    "STAGE4_ROUTING_REPORT.md",
    "STAGE3_AGENT_REPORT.md",
    "STAGE2_EVAL_REPORT.md",
    "PRESENTATION_GUIDE.md",
    "MOBILE_APP_GUIDE.md",
]


def _set_east_asia_font(run, font_name: str = "Microsoft YaHei"):
    run.font.name = font_name
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), font_name)


def _set_cell_bg(cell, hex_color: str):
    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def _append_rich_runs(p, text: str, base_size: int = 10, color: RGBColor | None = None, force_bold: bool = False):
    # 解析 **粗体** 与 `代码`
    tokens = re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text)
    for tok in tokens:
        if not tok:
            continue
        if tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
            r = p.add_run(tok[2:-2])
            _set_east_asia_font(r, "Microsoft YaHei")
            r.bold = True
            r.font.size = Pt(base_size)
            if color:
                r.font.color.rgb = color
        elif tok.startswith("`") and tok.endswith("`") and len(tok) > 2:
            r = p.add_run(tok[1:-1])
            _set_east_asia_font(r, "Consolas")
            r.bold = force_bold
            r.font.size = Pt(max(base_size - 0.5, 9))
            r.font.color.rgb = color or RGBColor(0x1E, 0x3A, 0x8A)
        else:
            r = p.add_run(tok)
            _set_east_asia_font(r, "Microsoft YaHei")
            r.bold = force_bold
            r.font.size = Pt(base_size)
            if color:
                r.font.color.rgb = color


def _flush_table(doc: Document, table_lines: list[str]):
    rows = []
    for ln in table_lines:
        stripped = ln.strip().strip("|")
        cells = [c.strip() for c in stripped.split("|")]
        # 跳过分隔行 |---|---|
        if all(re.fullmatch(r":?-{2,}:?", c or "---") for c in cells):
            continue
        rows.append(cells)
    if not rows:
        return
    ncol = max(len(r) for r in rows)
    tbl = doc.add_table(rows=len(rows), cols=ncol)
    tbl.style = "Table Grid"
    for r_idx, r in enumerate(rows):
        for c_idx in range(ncol):
            val = r[c_idx] if c_idx < len(r) else ""
            cell = tbl.rows[r_idx].cells[c_idx]
            cell.text = ""
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            if r_idx == 0:
                _set_cell_bg(cell, "1E3A8A")
                _append_rich_runs(p, val, base_size=9, color=RGBColor(0xFF, 0xFF, 0xFF), force_bold=True)
            else:
                if r_idx % 2 == 0:
                    _set_cell_bg(cell, "F8FAFC")
                _append_rich_runs(p, val, base_size=9)
    doc.add_paragraph()


def convert_md_to_docx(md_path: Path, docx_path: Path):
    doc = Document()
    for sec in doc.sections:
        sec.top_margin = Inches(0.8)
        sec.bottom_margin = Inches(0.8)
        sec.left_margin = Inches(0.8)
        sec.right_margin = Inches(0.8)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Microsoft YaHei"
    normal_style._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    normal_style.font.size = Pt(10.5)

    lines = md_path.read_text(encoding="utf-8").splitlines()
    in_code = False
    code_lang = ""
    code_buf: list[str] = []
    table_buf: list[str] = []

    for raw in lines:
        line = raw.rstrip()

        if line.strip().startswith("```"):
            if table_buf:
                _flush_table(doc, table_buf)
                table_buf = []
            if not in_code:
                in_code = True
                code_lang = line.strip()[3:].strip()
                code_buf = []
            else:
                in_code = False
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Inches(0.2)
                p.paragraph_format.space_before = Pt(4)
                p.paragraph_format.space_after = Pt(6)
                prefix = f"[{code_lang} 架构/代码示意]\n" if code_lang == "mermaid" else ""
                r = p.add_run(prefix + "\n".join(code_buf))
                _set_east_asia_font(r, "Consolas")
                r.font.size = Pt(8.5)
                r.font.color.rgb = RGBColor(0x33, 0x41, 0x55)
            continue

        if in_code:
            code_buf.append(line)
            continue

        if line.strip().startswith("|") and line.strip().endswith("|"):
            table_buf.append(line)
            continue
        elif table_buf:
            _flush_table(doc, table_buf)
            table_buf = []

        s = line.strip()
        if not s or s == "---":
            continue

        if s.startswith("# "):
            h = doc.add_heading(level=0)
            _append_rich_runs(h, s[2:].strip(), base_size=16, color=RGBColor(0x1E, 0x3A, 0x8A), force_bold=True)
        elif s.startswith("## "):
            h = doc.add_heading(level=1)
            _append_rich_runs(h, s[3:].strip(), base_size=13, color=RGBColor(0x1E, 0x3A, 0x8A), force_bold=True)
        elif s.startswith("### "):
            h = doc.add_heading(level=2)
            _append_rich_runs(h, s[4:].strip(), base_size=11, color=RGBColor(0x0F, 0x17, 0x2A), force_bold=True)
        elif s.startswith(">"):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Inches(0.25)
            p.paragraph_format.space_before = Pt(3)
            p.paragraph_format.space_after = Pt(3)
            _append_rich_runs(p, s.lstrip("> ").strip(), base_size=9.5, color=RGBColor(0x47, 0x55, 0x69))
        elif re.match(r"^[-*]\s+", s):
            p = doc.add_paragraph(style="List Bullet")
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            _append_rich_runs(p, re.sub(r"^[-*]\s+", "", s), base_size=10)
        elif re.match(r"^\d+\.\s+", s):
            p = doc.add_paragraph(style="List Number")
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            _append_rich_runs(p, re.sub(r"^\d+\.\s+", "", s), base_size=10)
        else:
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(3)
            p.paragraph_format.space_after = Pt(4)
            _append_rich_runs(p, s, base_size=10)

    if table_buf:
        _flush_table(doc, table_buf)

    doc.save(docx_path)


def main():
    exported = []
    for name in TARGETS:
        mp = DOCS_DIR / name
        if not mp.exists():
            continue
        dp = mp.with_suffix(".docx")
        convert_md_to_docx(mp, dp)
        exported.append((dp.name, dp.stat().st_size))
        print(f"[OK] {dp.name} ({dp.stat().st_size:,} bytes)")
    print(f"共成功导出 {len(exported)} 份 Word (.docx) 正式文档。")


if __name__ == "__main__":
    main()
