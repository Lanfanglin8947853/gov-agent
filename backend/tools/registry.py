"""阶段三 Agent 工具注册表、JSON Schema 定义与统一异步分发执行器。"""
import asyncio
import json
import time
from typing import Any

from ..rag.numerals import norm_article
from ..rag.retriever import get_index
from .gov_data import list_available_datasets, query_gov_sql
from .report_gen import create_gov_report
from .sandbox import run_python_sandbox, safe_calculate
from .vision_tool import inspect_material_image

TOOL_LABELS: dict[str, str] = {
    "search_laws": "检索法律法规知识库",
    "verify_citation": "精确核验法条原文",
    "calculator": "安全数学精确计算",
    "list_gov_datasets": "探查可用政务数据集与上传表格",
    "query_gov_data": "SQL 查询政务统计数据库",
    "python_analysis": "Python 沙箱统计分析",
    "generate_gov_report": "生成政务研判图表与多格式专报",
    "inspect_material_image": "多模态政务材料视觉识别与初审",
}

TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_laws",
            "description": "检索国家法律法规知识库（支持条号直查与 BM25+向量+重排混合检索）。凡涉及法律条文、法定程序、办理时限、处罚标准的问题必须先调用本工具取证，禁止凭记忆编造法条。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "检索关键词、自然语言问题或“《法律名称》第X条”，例如“《行政许可法》第32条”或“申请材料不齐全 一次性告知 补正时限”。",
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "返回条文数量（1~10，默认 5）。",
                        "default": 5,
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "verify_citation",
            "description": "按法律名称与条号精确核查某一条文是否存在于知识库中并返回逐字原文（以及该法总条数），用于防止错引或引用不存在的条号。",
            "parameters": {
                "type": "object",
                "properties": {
                    "law_name": {"type": "string", "description": "法律名称，例如“中华人民共和国民法典”或“行政处罚法”。"},
                    "article": {"type": "string", "description": "条号，例如“第584条”或“第三十二条”。"},
                },
                "required": ["law_name", "article"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": "纯 AST 安全数学计算器，用于精确核算金额、罚款倍数、百分比、同比/环比增幅、占比与办结率。凡涉及数值四则运算请调用本工具或 python_analysis，不要心算。",
            "parameters": {
                "type": "object",
                "properties": {
                    "expression": {
                        "type": "string",
                        "description": "数学算式，支持 + - * / // % ** 及 round/abs/min/max/sum/sqrt，例如 \"round((1420+1180+960)/5500*100, 2)\"。",
                    }
                },
                "required": ["expression"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_gov_datasets",
            "description": "列出系统内置政务统计数据集（如 hotline_12345、admin_penalty_2026、tobacco_retail_gov）及当前会话用户上传的 Excel/CSV 表格文件的字段结构与样例行。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_gov_data",
            "description": (
                "对内置政务统计 SQLite 数据库执行只读 SELECT/WITH 查询。内置三张表及精确字段名为：\n"
                "1) hotline_12345(month, district, category, tickets, resolved_on_time, satisfied, avg_handle_hours)\n"
                "2) admin_penalty_2026(department, inspections, penalties, minor_exempted, hearings, fine_amount_wan, reconsideration_cases, revoked_or_changed)\n"
                "3) tobacco_retail_gov(month, new_permits, renewals, school_zone_rejections, inspections, illegal_cases, fine_wan, avg_approval_days, online_rate_pct)\n"
                "【重要提示】SQLite 中两个整数列相除会执行整除截断为 0！计算比率/百分比时必须乘以 1.0，例如：ROUND(100.0 * revoked_or_changed / reconsideration_cases, 2) 或使用 python_analysis。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sql": {
                        "type": "string",
                        "description": "只读 SQLite SELECT 查询语句，例如 \"SELECT category, SUM(tickets) AS total FROM hotline_12345 GROUP BY category ORDER BY total DESC\"。",
                    }
                },
                "required": ["sql"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "python_analysis",
            "description": "在受限安全沙箱中执行 Python 数据统计分析代码。环境已预加载 pandas(pd)、numpy(np)，并提供 load_dataset(name)（可传内置表名或上传表格 file_id）与 query_sql(sql) 两个函数。必须使用 print() 打印计算结果。",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {
                        "type": "string",
                        "description": "Python 分析脚本代码，必须通过 print() 输出汇总结果。",
                    }
                },
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_gov_report",
            "description": "生成交互式政务数据分析研判专报（同时产出聊天内嵌 ECharts 图表卡片、独立政务专报网页、可下载的 Excel 报表与 Word 专报文档）。当用户要求“生成报表/专报/可视化图表/数据分析报告”时，先用 query_gov_data 或 python_analysis 算出真实数据，再调用本工具出表。",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "政务专报主标题，例如“某市2026年度烟草专卖零售许可与市场监管运行研判专报”。"},
                    "subtitle": {"type": "string", "description": "副标题或统计口径说明，例如“统计范围：2026年1—12月全市汇总数据”。"},
                    "kpis": {
                        "type": "array",
                        "description": "3~5 个核心监测指标卡片（note 仅填写数据集中真实可算的极值/均值/首末月变化，严禁编造数据表中不存在的往年同比数字）。",
                        "items": {
                            "type": "object",
                            "properties": {
                                "label": {"type": "string", "description": "指标名称"},
                                "value": {"type": "string", "description": "带单位的核心数值，如 '1,100 件' 或 '91.4%'"},
                                "note": {"type": "string", "description": "基于真实数据的补充说明（如峰值月份、均值或占比）"},
                            },
                            "required": ["label", "value"],
                        },
                    },
                    "chart_type": {
                        "type": "string",
                        "enum": ["bar", "line", "pie", "mixed"],
                        "description": "图表类型：bar（柱状图）、line（折线图）、pie（饼图）、mixed（双轴柱折混合图）。",
                    },
                    "chart_title": {"type": "string", "description": "ECharts 图表标题。"},
                    "categories": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "横轴分类标签列表（如月份、部门、区县或诉求类别）。",
                    },
                    "series": {
                        "type": "array",
                        "description": "图表数据系列列表；若同时展示数量（左轴）与比率/时长（右轴），将比率系列的 type 设为 'line' 且 y_axis 设为 1。",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string", "description": "系列名称"},
                                "type": {"type": "string", "enum": ["bar", "line", "pie"], "description": "系列图形类型"},
                                "data": {"type": "array", "items": {"type": "number"}, "description": "与 categories 一一对应的数值数组"},
                                "y_axis": {"type": "integer", "enum": [0, 1], "description": "0 为左主轴，1 为右副轴（适合百分比/均时）"},
                            },
                            "required": ["name", "data"],
                        },
                    },
                    "table_columns": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "汇总数据表表头列名列表。",
                    },
                    "table_rows": {
                        "type": "array",
                        "items": {"type": "array", "items": {}},
                        "description": "汇总数据表各行数据（二维数组，与 table_columns 列顺序一致）。",
                    },
                    "findings": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "3~5 条基于真实统计数据的核心研判结论。",
                    },
                    "recommendations": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "3~5 条针对性的政务监管、执法规范化或督办整改建议。",
                    },
                },
                "required": ["title", "chart_type", "categories", "series"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_material_image",
            "description": "调用本地多模态视觉模型（Qwen3-VL-4B）对政务申请表、证照扫描件或统计图表截图进行 OCR 字段提取与形式合规初审（漏填、过期、未签章、异常值核查）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "image_id": {
                        "type": "string",
                        "description": "待核验图片 ID（会话附带的图片 ID，或内置样例 ID：sample_food_permit、sample_biz_license、sample_hotline_chart）。",
                    },
                    "check_focus": {
                        "type": "string",
                        "description": "本次视觉识别与核验的具体关注点，例如“提取全部表格字段，并以2026年12月10日为准检查漏填项、健康证有效期和签章”。",
                    },
                },
                "required": ["image_id"],
            },
        },
    },
]


def _append_source(ctx: dict, doc: dict) -> int:
    """将命中的法条去重加入 ctx['sources'] 并返回 1-based 引用角标编号。"""
    sources: list[dict] = ctx.setdefault("sources", [])
    key = (doc["law"], doc["article"])
    for idx, existing in enumerate(sources, 1):
        if (existing["law"], existing["article"]) == key:
            return idx
    entry = {
        k: doc.get(k, "")
        for k in ("law", "article", "chapter", "section", "version_date", "text", "file")
    }
    entry["score"] = float(doc.get("score", 1.0))
    sources.append(entry)
    return len(sources)


def _summarize_result(name: str, res: Any) -> str:
    """生成简明的人类可读单行摘要，供前端工具步骤折叠条展示。"""
    if isinstance(res, dict) and res.get("ok") is False:
        return f"执行失败：{str(res.get('error', '未知错误'))[:80]}"
    if name == "search_laws":
        if res.get("mode") == "exact_miss":
            return f"条号核查：《{res.get('law')}》共 {res.get('law_articles')} 条，不存在 {res.get('article')}"
        n = len(res.get("items") or [])
        return f"命中 {n} 条法规依据（模式：{res.get('mode', 'hybrid')}）"
    if name == "verify_citation":
        st = res.get("status")
        if st == "exists":
            return f"核验通过：《{res.get('law')}》{res.get('article')} 真实存在（引用 [{res.get('citation_index')}]）"
        if st == "not_found":
            return f"核验拦截：《{res.get('law')}》共 {res.get('total_articles')} 条，不存在 {res.get('article')}"
        return str(res.get("message", ""))[:80]
    if name == "calculator":
        return f"{res.get('expression')} = {res.get('result')}"
    if name == "list_gov_datasets":
        b = len(res.get("builtin_datasets") or [])
        u = len(res.get("uploaded_tables") or [])
        return f"发现 {b} 套内置政务数据集，{u} 份会话上传表格"
    if name == "query_gov_data":
        return f"SQL 返回 {res.get('row_count', 0)} 行 × {len(res.get('columns') or [])} 列"
    if name == "python_analysis":
        first_line = (res.get("stdout") or "").splitlines()[0] if res.get("stdout") else "执行完成"
        return f"沙箱运行成功（{res.get('time', 0)}s）：{first_line[:60]}"
    if name == "generate_gov_report":
        return f"已生成专报《{res.get('title', '')}》（图表 + 网页 + Excel + Word）"
    if name == "inspect_material_image":
        return f"视觉模型 {res.get('vision_model')} 完成图像字段提取与核验"
    return "执行完成"


async def execute_tool(name: str, raw_args: str, ctx: dict) -> dict:
    """执行单个 Agent 工具调用，返回结构化结果与元数据。"""
    t0 = time.perf_counter()
    try:
        args = json.loads(raw_args) if raw_args and raw_args.strip() else {}
        if not isinstance(args, dict):
            args = {}
    except json.JSONDecodeError as e:
        return {
            "ok": False,
            "args": {"_raw": raw_args},
            "result": {"ok": False, "error": f"工具参数 JSON 解析失败: {e}"},
            "summary": "参数 JSON 解析失败",
            "time": round(time.perf_counter() - t0, 3),
        }

    sources_before = len(ctx.get("sources") or [])
    new_report = None

    try:
        if name == "search_laws":
            q = str(args.get("query") or "").strip()
            top_k = min(max(int(args.get("top_k") or 5), 1), 10)
            idx = get_index()
            if not idx.ready:
                res = {"ok": False, "error": "法律法规知识库索引尚未加载"}
            elif not q:
                res = {"ok": False, "error": "query 不能为空"}
            else:
                r = await idx.search(q, k=top_k)
                if r["mode"] == "exact_miss":
                    law = r["law"]
                    res = {
                        "ok": True,
                        "mode": "exact_miss",
                        "law": law,
                        "article": r["article"],
                        "law_articles": r["law_articles"],
                        "version_date": idx.laws[law]["version_date"],
                        "items": [],
                        "message": f"经知识库精确核查：《{law}》（版本 {idx.laws[law]['version_date']}）全文共 {r['law_articles']} 条，不存在 {r['article']}。请明确告知用户该条号不存在，切勿编造。",
                    }
                else:
                    items = []
                    for h in r["hits"]:
                        cno = _append_source(ctx, h)
                        loc = " ".join(x for x in (h.get("chapter"), h.get("section")) if x)
                        items.append({
                            "citation": f"[{cno}]",
                            "law": h["law"],
                            "article": h["article"],
                            "location": loc,
                            "version_date": h["version_date"],
                            "text": h["text"],
                        })
                    res = {"ok": True, "mode": r["mode"], "items": items}

        elif name == "verify_citation":
            law_in = str(args.get("law_name") or "").strip()
            art_in = str(args.get("article") or "").strip()
            idx = get_index()
            if not idx.ready:
                res = {"ok": False, "error": "知识库未就绪"}
            else:
                law_full = idx.detect_law(f"《{law_in}》") or idx.detect_law(law_in)
                art = norm_article(art_in)
                if not law_full:
                    res = {"ok": True, "status": "unknown_law", "message": f"知识库未收录《{law_in}》，请勿妄自引用具体条文。"}
                elif not art:
                    res = {"ok": False, "error": f"无法解析条号：{art_in}"}
                else:
                    doc = idx.get(law_full, art)
                    if doc:
                        cno = _append_source(ctx, dict(doc, score=1.0))
                        res = {
                            "ok": True,
                            "status": "exists",
                            "citation_index": cno,
                            "law": law_full,
                            "article": art,
                            "version_date": doc["version_date"],
                            "text": doc["text"],
                        }
                    else:
                        total_n = len(idx.laws[law_full]["articles"])
                        res = {
                            "ok": True,
                            "status": "not_found",
                            "law": law_full,
                            "article": art,
                            "total_articles": total_n,
                            "message": f"《{law_full}》共 {total_n} 条，不存在 {art}！严禁引用该条号。",
                        }

        elif name == "calculator":
            expr = str(args.get("expression") or "").strip()
            res = {"ok": True, **safe_calculate(expr)}

        elif name == "list_gov_datasets":
            res = {"ok": True, **list_available_datasets(ctx.get("files"))}

        elif name == "query_gov_data":
            res = query_gov_sql(str(args.get("sql") or ""))

        elif name == "python_analysis":
            res = await asyncio.to_thread(run_python_sandbox, str(args.get("code") or ""))

        elif name == "generate_gov_report":
            report = await asyncio.to_thread(
                create_gov_report,
                title=str(args.get("title") or "政务数据分析研判专报"),
                subtitle=str(args.get("subtitle") or "政务统计数据分析"),
                kpis=args.get("kpis") if isinstance(args.get("kpis"), list) else [],
                chart_type=str(args.get("chart_type") or "bar"),
                chart_title=str(args.get("chart_title") or args.get("title") or ""),
                categories=args.get("categories") if isinstance(args.get("categories"), list) else [],
                series=args.get("series") if isinstance(args.get("series"), list) else [],
                table_columns=args.get("table_columns") if isinstance(args.get("table_columns"), list) else [],
                table_rows=args.get("table_rows") if isinstance(args.get("table_rows"), list) else [],
                findings=args.get("findings") if isinstance(args.get("findings"), list) else [],
                recommendations=args.get("recommendations") if isinstance(args.get("recommendations"), list) else [],
            )
            ctx.setdefault("reports", []).append(report)
            new_report = report
            res = {
                "ok": True,
                "report_id": report["id"],
                "title": report["title"],
                "view_url": report["view_url"],
                "excel_url": report["excel_url"],
                "word_url": report["word_url"],
                "message": "政务研判专报已在前端界面成功渲染交互式图表卡片，并同步生成了独立专报网页、Excel(.xlsx) 与 Word(.docx) 下载文件。请在回答中直接给出精炼的数据研判结论与工作建议，无需重复贴出长串 HTML 或链接代码。",
            }

        elif name == "inspect_material_image":
            image_id = str(args.get("image_id") or "").strip()
            if not image_id and ctx.get("images"):
                image_id = ctx["images"][0]
            focus = str(args.get("check_focus") or "提取全部文字字段并核查必填项、有效期、签章与数值异常")
            vres = await inspect_material_image(image_id=image_id, check_focus=focus)
            if vres.get("ok") and vres.get("usage"):
                ctx.setdefault("extra_usage", []).append(vres["usage"])
            res = {k: v for k, v in vres.items() if k != "usage"}

        else:
            res = {"ok": False, "error": f"未知工具名称: {name}"}

    except Exception as e:
        res = {"ok": False, "error": f"{type(e).__name__}: {e}"}

    dt = round(time.perf_counter() - t0, 3)
    ok = bool(res.get("ok", True)) if isinstance(res, dict) else True
    return {
        "ok": ok,
        "args": args,
        "result": res,
        "summary": _summarize_result(name, res),
        "time": dt,
        "sources_added": len(ctx.get("sources") or []) > sources_before,
        "new_report": new_report,
    }
