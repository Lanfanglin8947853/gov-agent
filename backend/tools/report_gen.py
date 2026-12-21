"""政务数据分析研判报表生成工具：
一次调用同时产出：
1. 标准 ECharts 图表配置与结构化卡片数据（供聊天界面内嵌交互渲染）
2. 独立政务专报 HTML 页面（/api/reports/{id}/view，对标“梅州烟草”风格政务报表页，支持打印导出 PDF）
3. Excel 报表文件（/api/reports/{id}/excel，含核心指标页与明细数据表）
4. Word 研判专报文件（/api/reports/{id}/word，含标题、指标表、数据表、研判结论与督办建议）
"""
import html
import json
import time
import uuid
from pathlib import Path

from docx import Document
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from ..settings import RUNTIME_DIR

REPORT_DIR = RUNTIME_DIR / "reports"
REPORT_DIR.mkdir(parents=True, exist_ok=True)

PALETTE = ["#1d4ed8", "#0d9488", "#d97706", "#dc2626", "#7c3aed", "#0284c7"]


def build_echarts_option(
    chart_type: str,
    chart_title: str,
    categories: list[str] | None = None,
    series: list[dict] | None = None,
) -> dict:
    """将结构化图表数据编译为健壮、美观的 ECharts option 配置。"""
    ctype = (chart_type or "bar").lower()
    cats = [str(x) for x in (categories or [])]
    raw_series = series or []

    if ctype == "pie":
        pie_data = []
        if raw_series and isinstance(raw_series[0].get("data"), list):
            vals = raw_series[0]["data"]
            for i, v in enumerate(vals):
                if isinstance(v, dict):
                    pie_data.append(v)
                else:
                    name = cats[i] if i < len(cats) else f"项{i+1}"
                    pie_data.append({"name": name, "value": v})
        return {
            "color": PALETTE,
            "title": {"text": chart_title, "left": "center", "textStyle": {"fontSize": 14}},
            "tooltip": {"trigger": "item", "formatter": "{b}: {c} ({d}%)"},
            "legend": {"bottom": 0},
            "series": [{
                "name": chart_title,
                "type": "pie",
                "radius": ["36%", "66%"],
                "itemStyle": {"borderRadius": 6, "borderColor": "#fff", "borderWidth": 2},
                "label": {"formatter": "{b}\n{d}%"},
                "data": pie_data,
            }],
        }

    # 柱状图 / 折线图 / 柱折混合图（若某系列数值量级与主轴相差悬殊或指定 y_axis=1，启用右轴）
    has_right_axis = any(int(s.get("y_axis", 0)) == 1 for s in raw_series)
    ec_series = []
    for idx, s in enumerate(raw_series):
        st = (s.get("type") or ("line" if ctype == "line" else "bar")).lower()
        if st not in ("bar", "line"):
            st = "bar"
        item = {
            "name": str(s.get("name") or f"指标{idx+1}"),
            "type": st,
            "data": list(s.get("data") or []),
            "yAxisIndex": 1 if (has_right_axis and int(s.get("y_axis", 0)) == 1) else 0,
        }
        if st == "bar":
            item["barMaxWidth"] = 38
            item["itemStyle"] = {"borderRadius": [5, 5, 0, 0]}
        else:
            item["smooth"] = True
            item["symbolSize"] = 7
        ec_series.append(item)

    y_axes = [{"type": "value", "splitLine": {"lineStyle": {"type": "dashed"}}}]
    if has_right_axis:
        y_axes.append({"type": "value", "splitLine": {"show": False}})

    return {
        "color": PALETTE,
        "title": {"text": chart_title, "left": "left", "textStyle": {"fontSize": 14}},
        "tooltip": {"trigger": "axis"},
        "legend": {"bottom": 0},
        "grid": {"left": "4%", "right": "5%", "top": 48, "bottom": 42, "containLabel": True},
        "xAxis": {"type": "category", "data": cats, "axisLabel": {"interval": 0, "rotate": 20 if len(cats) > 7 else 0}},
        "yAxis": y_axes,
        "series": ec_series,
    }


def _export_excel(path: Path, report: dict):
    wb = Workbook()
    ws = wb.active
    ws.title = "统计明细报表"

    head_fill = PatternFill("solid", fgColor="1E3A8A")
    head_font = Font(color="FFFFFF", bold=True, size=11)
    title_font = Font(color="1E3A8A", bold=True, size=14)

    ws["A1"] = report["title"]
    ws["A1"].font = title_font
    ws["A2"] = f"{report['subtitle']}  |  生成时间：{report['created_at']}"

    row_cursor = 4
    if report["kpis"]:
        ws.cell(row=row_cursor, column=1, value="核心监测指标").font = Font(bold=True, size=11)
        row_cursor += 1
        for col_i, h in enumerate(["指标名称", "指标数值", "变化/备注"], 1):
            c = ws.cell(row=row_cursor, column=col_i, value=h)
            c.fill = head_fill
            c.font = head_font
        row_cursor += 1
        for kpi in report["kpis"]:
            ws.cell(row=row_cursor, column=1, value=str(kpi.get("label", "")))
            ws.cell(row=row_cursor, column=2, value=str(kpi.get("value", "")))
            ws.cell(row=row_cursor, column=3, value=str(kpi.get("note", "")))
            row_cursor += 1
        row_cursor += 1

    tbl = report.get("table") or {}
    cols = tbl.get("columns") or []
    rows = tbl.get("rows") or []
    if cols:
        ws.cell(row=row_cursor, column=1, value="统计数据明细表").font = Font(bold=True, size=11)
        row_cursor += 1
        for col_i, col_name in enumerate(cols, 1):
            c = ws.cell(row=row_cursor, column=col_i, value=str(col_name))
            c.fill = head_fill
            c.font = head_font
            c.alignment = Alignment(horizontal="center")
        row_cursor += 1
        for r in rows:
            for col_i, val in enumerate(r, 1):
                ws.cell(row=row_cursor, column=col_i, value=val)
            row_cursor += 1

    ws2 = wb.create_sheet("研判结论与建议")
    ws2["A1"] = "一、核心研判发现"
    ws2["A1"].font = Font(bold=True, size=12)
    r2 = 2
    for i, f in enumerate(report.get("findings") or [], 1):
        ws2.cell(row=r2, column=1, value=f"{i}. {f}")
        r2 += 1
    r2 += 1
    ws2.cell(row=r2, column=1, value="二、工作与政策建议").font = Font(bold=True, size=12)
    r2 += 1
    for i, rec in enumerate(report.get("recommendations") or [], 1):
        ws2.cell(row=r2, column=1, value=f"{i}. {rec}")
        r2 += 1

    for sheet in (ws, ws2):
        for col in sheet.columns:
            max_len = max((len(str(cell.value or "")) for cell in col), default=10)
            sheet.column_dimensions[col[0].column_letter].width = min(max(max_len * 2, 14), 48)
    wb.save(path)


def _export_word(path: Path, report: dict):
    doc = Document()
    doc.add_heading(report["title"], level=0)
    doc.add_paragraph(f"统计口径：{report['subtitle']}    生成时间：{report['created_at']}")

    if report["kpis"]:
        doc.add_heading("一、核心运行指标概览", level=1)
        t = doc.add_table(rows=1, cols=3)
        t.style = "Table Grid"
        hdr = t.rows[0].cells
        hdr[0].text, hdr[1].text, hdr[2].text = "指标名称", "指标数值", "备注/同比"
        for kpi in report["kpis"]:
            cells = t.add_row().cells
            cells[0].text = str(kpi.get("label", ""))
            cells[1].text = str(kpi.get("value", ""))
            cells[2].text = str(kpi.get("note", ""))

    tbl = report.get("table") or {}
    cols = tbl.get("columns") or []
    rows = tbl.get("rows") or []
    if cols and rows:
        doc.add_heading("二、统计数据汇总表", level=1)
        t2 = doc.add_table(rows=1, cols=len(cols))
        t2.style = "Table Grid"
        for i, c in enumerate(cols):
            t2.rows[0].cells[i].text = str(c)
        for r in rows[:50]:
            cells = t2.add_row().cells
            for i, val in enumerate(r[: len(cols)]):
                cells[i].text = str(val)

    if report.get("findings"):
        doc.add_heading("三、数据分析与研判结论", level=1)
        for i, item in enumerate(report["findings"], 1):
            doc.add_paragraph(f"{i}. {item}")

    if report.get("recommendations"):
        doc.add_heading("四、监管与工作建议", level=1)
        for i, item in enumerate(report["recommendations"], 1):
            doc.add_paragraph(f"{i}. {item}")

    doc.add_paragraph("\n（注：本报表由政务智能助手自动分析生成，仅供内部研究与辅助研判参考。）")
    doc.save(path)


def _export_standalone_html(path: Path, report: dict):
    """生成独立可浏览、可打印的政务研判专报网页（内嵌交互式图表与完整表格）。"""
    esc = html.escape
    kpi_html = "".join(
        f'<div class="kpi"><div class="kpi-label">{esc(str(k.get("label","")))}</div>'
        f'<div class="kpi-val">{esc(str(k.get("value","")))}</div>'
        f'<div class="kpi-note">{esc(str(k.get("note","")))}</div></div>'
        for k in (report.get("kpis") or [])
    )
    tbl = report.get("table") or {}
    cols = tbl.get("columns") or []
    rows = tbl.get("rows") or []
    th_html = "".join(f"<th>{esc(str(c))}</th>" for c in cols)
    tr_html = "".join(
        "<tr>" + "".join(f"<td>{esc(str(v))}</td>" for v in r) + "</tr>"
        for r in rows
    )
    find_html = "".join(f"<li>{esc(str(x))}</li>" for x in (report.get("findings") or []))
    rec_html = "".join(f"<li>{esc(str(x))}</li>" for x in (report.get("recommendations") or []))
    opt_json = json.dumps(report["echarts_option"], ensure_ascii=False)

    page = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{esc(report['title'])}</title>
<style>
  body {{ font-family: "PingFang SC", "Microsoft YaHei", sans-serif; background: #f1f5f9; color: #0f172a; margin: 0; padding: max(16px, env(safe-area-inset-top)) 16px max(20px, env(safe-area-inset-bottom)); }}
  .sheet {{ max-width: 1020px; margin: 0 auto; background: #fff; border-radius: 14px; box-shadow: 0 10px 30px rgba(15,23,42,.08); padding: clamp(18px, 4vw, 36px) clamp(16px, 4.5vw, 44px); border-top: 6px solid #b91c1c; }}
  .top-bar {{ display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: 10px; }}
  .badge {{ color: #b91c1c; font-weight: 700; letter-spacing: 2px; font-size: 13px; }}
  .actions a, .actions button {{ display: inline-block; margin-left: 8px; padding: 6px 13px; border-radius: 8px; border: 1px solid #cbd5e1; background: #fff; color: #1e293b; text-decoration: none; font-size: 13px; cursor: pointer; }}
  .actions a.pri {{ background: #1d4ed8; color: #fff; border-color: #1d4ed8; }}
  h1 {{ margin: 8px 0 6px; font-size: 25px; color: #1e293b; }}
  .sub {{ color: #64748b; font-size: 13.5px; padding-bottom: 16px; border-bottom: 2px solid #b91c1c; }}
  h2 {{ font-size: 17px; color: #1e3a8a; margin: 26px 0 12px; border-left: 4px solid #1d4ed8; padding-left: 10px; }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 14px; margin-top: 18px; }}
  .kpi {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 11px; padding: 14px 16px; }}
  .kpi-label {{ font-size: 13px; color: #64748b; }}
  .kpi-val {{ font-size: 23px; font-weight: 700; color: #0f172a; margin: 4px 0; }}
  .kpi-note {{ font-size: 12px; color: #0d9488; }}
  #chart-box {{ width: 100%; height: 370px; border: 1px solid #e2e8f0; border-radius: 12px; padding: 12px; box-sizing: border-box; }}
  .tbl-wrap {{ overflow-x: auto; border: 1px solid #e2e8f0; border-radius: 10px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13.5px; }}
  th, td {{ padding: 9px 12px; border-bottom: 1px solid #e2e8f0; text-align: left; }}
  th {{ background: #eff6ff; color: #1e3a8a; font-weight: 600; }}
  ol {{ line-height: 1.8; padding-left: 22px; }}
  .foot {{ margin-top: 30px; padding-top: 14px; border-top: 1px dashed #cbd5e1; font-size: 12px; color: #64748b; text-align: center; }}
  @media print {{ body {{ background: #fff; padding: 0; }} .sheet {{ box-shadow: none; padding: 12px; }} .actions {{ display: none; }} }}
</style>
</head>
<body>
  <main class="sheet">
    <div class="top-bar">
      <span class="badge">政务数据智能研判专报</span>
      <div class="actions">
        <a class="pri" href="{esc(report['excel_url'])}">下载 Excel (.xlsx)</a>
        <a href="{esc(report['word_url'])}">下载 Word (.docx)</a>
        <button type="button" id="print-btn">打印 / 导出 PDF</button>
      </div>
    </div>
    <h1>{esc(report['title'])}</h1>
    <div class="sub">{esc(report['subtitle'])} &nbsp;|&nbsp; 生成时间：{esc(report['created_at'])}</div>

    <div class="kpis">{kpi_html}</div>

    <h2>一、趋势与结构可视化分析</h2>
    <div id="chart-box"></div>

    {"<h2>二、统计数据汇总表</h2><div class='tbl-wrap'><table><thead><tr>" + th_html + "</tr></thead><tbody>" + tr_html + "</tbody></table></div>" if cols else ""}

    {"<h2>三、核心研判发现</h2><ol>" + find_html + "</ol>" if find_html else ""}
    {"<h2>四、监管与工作建议</h2><ol>" + rec_html + "</ol>" if rec_html else ""}

    <footer class="foot">本报表由政务智能助手（GovAgent）调用数据分析工具自动生成，仅供内部研判与研究演示参考。</footer>
  </main>
  <script src="/assets-echarts.js"></script>
  <script>
    document.getElementById('print-btn')?.addEventListener('click', () => window.print());
    const opt = {opt_json};
    if (window.echarts) {{
      const ch = window.echarts.init(document.getElementById('chart-box'));
      ch.setOption(opt);
      window.addEventListener('resize', () => ch.resize());
    }} else {{
      document.getElementById('chart-box').textContent = '请在主聊天界面查看交互式图表。';
    }}
  </script>
</body>
</html>"""
    path.write_text(page, encoding="utf-8")


def create_gov_report(
    title: str,
    subtitle: str = "政务统计数据分析",
    kpis: list[dict] | None = None,
    chart_type: str = "bar",
    chart_title: str = "",
    categories: list[str] | None = None,
    series: list[dict] | None = None,
    table_columns: list[str] | None = None,
    table_rows: list[list] | None = None,
    findings: list[str] | None = None,
    recommendations: list[str] | None = None,
) -> dict:
    rid = uuid.uuid4().hex[:12]
    rdir = REPORT_DIR / rid
    rdir.mkdir(parents=True, exist_ok=True)

    ec_opt = build_echarts_option(
        chart_type=chart_type,
        chart_title=chart_title or title,
        categories=categories,
        series=series,
    )
    report = {
        "id": rid,
        "title": title.strip(),
        "subtitle": subtitle.strip(),
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "kpis": (kpis or [])[:6],
        "chart_type": chart_type,
        "echarts_option": ec_opt,
        "table": {"columns": table_columns or [], "rows": (table_rows or [])[:60]},
        "findings": findings or [],
        "recommendations": recommendations or [],
        "view_url": f"/api/reports/{rid}/view",
        "excel_url": f"/api/reports/{rid}/excel",
        "word_url": f"/api/reports/{rid}/word",
    }

    _export_excel(rdir / f"{rid}.xlsx", report)
    _export_word(rdir / f"{rid}.docx", report)
    _export_standalone_html(rdir / "report.html", report)
    (rdir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report
