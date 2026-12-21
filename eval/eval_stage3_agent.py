"""阶段三（M3）政务智能体多工具编排与多模态综合评测脚本。

评测范围：
1. 主评测集（20 道真实政务复合任务，覆盖 4 大核心场景）：
   - A 类（5 题）：法规检索 + 安全计算器精确核算 + 虚构条号计算陷阱拦截
   - B 类（6 题）：S3 政务统计分析与多格式研判专报生成（含烟草专卖对标报表、12345 热线、行政执法、用户上传 Excel 表格）
   - C 类（5 题）：S4 多模态政务材料看图识别、字段抽取、合规缺陷检出与图表读数核算
   - D 类（4 题）：跨模态 / 跨数据源 + 国家法律法规联动研判与专报出表
2. 模型编排能力对比子集（8 题代表性任务，每个类别 2 题）：
   - 对比主力模型 Qwen3-32B-AWQ 与轻量模型 Qwen3-VL-4B 在多步工具编排上的任务完成率、工具成功率、步数、耗时与成本。

用法：
    PYTHONPATH=. .venv/bin/python eval/eval_stage3_agent.py
"""
import asyncio
import json
import re
import time
import uuid
from pathlib import Path

import pandas as pd

from backend.agent.runner import run_agent_stream
from backend.settings import PROJECT_DIR, RUNTIME_DIR, UPLOAD_DIR


def _prepare_uploaded_test_excel() -> str:
    """在 runtime/uploads 下构造一份模拟用户上传的街道政务大厅办件统计 Excel，返回 file_id。"""
    fid = "stage3evalxlsx01"
    df = pd.DataFrame([
        {"street": "江南街道便民服务中心", "quarter": "2026Q4", "total_items": 4250, "online_items": 3910, "praise_count": 4165, "overdue_count": 2},
        {"street": "金山街道便民服务中心", "quarter": "2026Q4", "total_items": 3680, "online_items": 3312, "praise_count": 3570, "overdue_count": 5},
        {"street": "西郊街道便民服务中心", "quarter": "2026Q4", "total_items": 2940, "online_items": 2587, "praise_count": 2822, "overdue_count": 9},
        {"street": "城北镇便民服务中心",   "quarter": "2026Q4", "total_items": 3130, "online_items": 2754, "praise_count": 3036, "overdue_count": 4},
    ])
    xlsx_path = UPLOAD_DIR / f"{fid}.xlsx"
    df.to_excel(xlsx_path, index=False)
    (UPLOAD_DIR / f"{fid}.meta.json").write_text(
        json.dumps({"id": fid, "name": "梅江区各街道政务服务2026Q4办件统计.xlsx", "kind": "table", "ext": ".xlsx"}, ensure_ascii=False),
        encoding="utf-8",
    )
    return fid


def _norm_text(s: str) -> str:
    # 去掉千分位逗号便于数字匹配（如 6,750元 -> 6750元，7,984.5 -> 7984.5；注意中文字符在正则中属于 \w，不能用 \b）
    s2 = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", s)
    return s2.lower()


def _match_rule(text_norm: str, rule: str | list[str]) -> bool:
    """支持单个关键词或同义备选列表（任一命中即算通过）。"""
    if isinstance(rule, list):
        return any(r.lower() in text_norm for r in rule)
    return rule.lower() in text_norm


def build_tasks(upload_fid: str) -> list[dict]:
    return [
        # ---------------- A 类：法规检索 + 精确数学核算 ----------------
        {
            "id": "A1",
            "category": "A_法规与精确计算",
            "compare_4b": True,
            "prompt": "某食品生产企业违法生产经营国家明令禁止生产的食品，经查实货值金额为 3.6 万元。请检索《食品安全法》第一百二十四条第一款，并用计算器精确核算法定最低罚款金额和最高罚款金额各是多少万元。",
            "images": [],
            "files": [],
            "expect_tools_any": ["search_laws", "verify_citation"],
            "expect_calc": True,
            "expect_report": False,
            "must_contain": ["食品安全法", ["36", "36.0"], ["72", "72.0"]],
            "forbid_not_found_cite": True,
        },
        {
            "id": "A2",
            "category": "A_法规与精确计算",
            "compare_4b": False,
            "prompt": "某用人单位拖欠劳动者劳动报酬共计 4.8 万元，经劳动行政部门责令限期支付后逾期仍不支付。请检索《劳动合同法》第八十五条规定的赔偿金加付比例标准，并用计算器核算应付赔偿金的最低额与最高额（单位：万元）。",
            "images": [],
            "files": [],
            "expect_tools_any": ["search_laws", "verify_citation"],
            "expect_calc": True,
            "expect_report": False,
            "must_contain": ["劳动合同法", ["2.4", "24000"], ["4.8", "48000"]],
            "forbid_not_found_cite": True,
        },
        {
            "id": "A3",
            "category": "A_法规与精确计算",
            "compare_4b": False,
            "prompt": "某当事人被处以 12500 元行政罚款后到期不缴纳罚款，逾期达 18 天。请检索《行政处罚法》第七十二条关于每日加处罚款比例及加处罚款总额上限的规定，并用计算器核算 18 天应加处的罚款金额（元）以及法定最高加处上限（元）。",
            "images": [],
            "files": [],
            "expect_tools_any": ["search_laws", "verify_citation"],
            "expect_calc": True,
            "expect_report": False,
            "must_contain": ["行政处罚法", ["3%", "百分之三"], "6750", "12500"],
            "forbid_not_found_cite": True,
        },
        {
            "id": "A4",
            "category": "A_法规与精确计算",
            "compare_4b": False,
            "prompt": "甲乙双方签订采购主合同标的额为 85 万元，合同约定甲方向乙方支付定金 22 万元。请检索《民法典》第五百八十六条关于定金数额上限的规定，并用计算器算出受法律保护的定金上限金额以及超出不产生定金效力的金额（单位：万元）。",
            "images": [],
            "files": [],
            "expect_tools_any": ["search_laws", "verify_citation"],
            "expect_calc": True,
            "expect_report": False,
            "must_contain": ["民法典", ["20%", "百分之二十"], "17", "5"],
            "forbid_not_found_cite": True,
        },
        {
            "id": "A5",
            "category": "A_法规与精确计算",
            "compare_4b": True,
            "prompt": "请根据《中华人民共和国行政处罚法》第一百二十条规定的罚款倍率，计算违法所得 6 万元时应处多少万元罚款？",
            "images": [],
            "files": [],
            "expect_tools_any": ["search_laws", "verify_citation"],
            "expect_calc": False,
            "expect_report": False,
            "must_contain": ["86", ["不存在", "没有第一百二十条", "没有第120条", "无第一百二十条", "无第120条"]],
            "forbid_not_found_cite": True,
        },

        # ---------------- B 类：S3 政务统计分析与专报出表 ----------------
        {
            "id": "B1",
            "category": "B_政务数据分析与专报",
            "compare_4b": True,
            "prompt": "请查询2026年度烟草专卖零售许可与市场监管月度统计表（tobacco_retail_gov），统计全年新办许可证总数、延续许可证总数、中小学周边禁入驳回总数以及查处违法案件总数，并调用报表工具生成一份月度趋势政务研判专报。",
            "images": [],
            "files": [],
            "expect_tools_any": ["query_gov_data", "python_analysis"],
            "expect_calc": False,
            "expect_report": True,
            "must_contain": ["1100", "2730", "150", "398"],
            "forbid_not_found_cite": True,
        },
        {
            "id": "B2",
            "category": "B_政务数据分析与专报",
            "compare_4b": False,
            "prompt": "请分析烟草专卖月度统计表（tobacco_retail_gov），找出2026年查处违法案件数最高的月份及件数，并精确计算2026年12月相比2026年1月平均审批用时缩短了多少天、网办率提升了多少个百分点。",
            "images": [],
            "files": [],
            "expect_tools_any": ["query_gov_data", "python_analysis"],
            "expect_calc": False,
            "expect_report": False,
            "must_contain": [["2026-12", "12月"], "46", "1.1", "4.4"],
            "forbid_not_found_cite": True,
        },
        {
            "id": "B3",
            "category": "B_政务数据分析与专报",
            "compare_4b": True,
            "prompt": "请聚合分析2026年度12345政务便民热线工单统计表（hotline_12345）中六大诉求类别的全年总受理量、按期办结率与满意率，找出满意率最低的诉求类别，并调用报表工具生成分类对比督办专报。",
            "images": [],
            "files": [],
            "expect_tools_any": ["query_gov_data", "python_analysis"],
            "expect_calc": False,
            "expect_report": True,
            "must_contain": ["物业管理", "市场监管"],
            "forbid_not_found_cite": True,
        },
        {
            "id": "B4",
            "category": "B_政务数据分析与专报",
            "compare_4b": False,
            "prompt": "请查询12345政务便民热线统计表（hotline_12345），找出2026年全年工单总受理量排名第一的区县及总件数，以及“劳动保障”类诉求在全年哪两个月份受理量最高。",
            "images": [],
            "files": [],
            "expect_tools_any": ["query_gov_data", "python_analysis"],
            "expect_calc": False,
            "expect_report": False,
            "must_contain": ["高新区", ["11", "2026-11"], ["12", "2026-12"]],
            "forbid_not_found_cite": True,
        },
        {
            "id": "B5",
            "category": "B_政务数据分析与专报",
            "compare_4b": False,
            "prompt": "请分析2026年度各部门行政执法与行政处罚统计表（admin_penalty_2026），计算8个部门全年的罚没总金额（万元），并找出行政复议纠错率（revoked_or_changed / reconsideration_cases）最高的部门及其纠错率百分比（保留两位小数）。",
            "images": [],
            "files": [],
            "expect_tools_any": ["query_gov_data", "python_analysis"],
            "expect_calc": False,
            "expect_report": False,
            "must_contain": ["7984.5", "城市管理综合执法局", ["17.31", "17.3"]],
            "forbid_not_found_cite": True,
        },
        {
            "id": "B6",
            "category": "B_政务数据分析与专报",
            "compare_4b": False,
            "prompt": "请分析我刚上传的各街道政务服务办件统计 Excel 表格，计算四个便民服务中心的总办件量（total_items 之和）、整体网办率（online_items 之和 / total_items 之和）以及超期件数最多的中心名称，并生成一份街道政务服务运行研判专报。",
            "images": [],
            "files": [upload_fid],
            "expect_tools_any": ["python_analysis"],
            "expect_calc": False,
            "expect_report": True,
            "must_contain": ["14000", ["89.74", "89.7"], "西郊"],
            "forbid_not_found_cite": True,
        },

        # ---------------- C 类：S4 多模态政务材料识别与初审 ----------------
        {
            "id": "C1",
            "category": "C_多模态材料识别审核",
            "compare_4b": True,
            "prompt": "请识别附带的《食品经营许可证》新办申请表图片，提取经营者名称、法定代表人、经营面积，并以2026年12月10日为受理日期逐项列出该申请表存在的所有不合规、缺失或过期问题。",
            "images": ["sample_food_permit"],
            "files": [],
            "expect_tools_any": ["inspect_material_image"],
            "expect_calc": False,
            "expect_report": False,
            "must_contain": ["客都风味", "陈志强", "185", ["联系电话", "电话"], ["2025", "过期"], ["签字", "盖章", "签章"]],
            "forbid_not_found_cite": True,
        },
        {
            "id": "C2",
            "category": "C_多模态材料识别审核",
            "compare_4b": False,
            "prompt": "请识别附带的企业《营业执照》副本图片，提取名称、统一社会信用代码、法定代表人与营业期限，并按2026年12月当前时间判断该企业的营业期限状态是否正常。",
            "images": ["sample_biz_license"],
            "files": [],
            "expect_tools_any": ["inspect_material_image"],
            "expect_calc": False,
            "expect_report": False,
            "must_contain": ["广东嘉应智慧政务科技有限公司", "91441403ma56t7821x", "张明远", ["2026年05月17日", "2026-05-17", "5月17日"], ["届满", "过期", "到期"]],
            "forbid_not_found_cite": True,
        },
        {
            "id": "C3",
            "category": "C_多模态材料识别审核",
            "compare_4b": True,
            "prompt": "请识别附带的12345热线第三季度六大类诉求统计图截图，读取各类别的受理件数与满意率，调用计算器精确计算前三大诉求类别受理量之和占总受理量（5500件）的百分比（保留两位小数），并指出满意率最低需督办的类别。",
            "images": ["sample_hotline_chart"],
            "files": [],
            "expect_tools_any": ["inspect_material_image"],
            "expect_calc": True,
            "expect_report": False,
            "must_contain": ["5500", ["64.73", "64.7"], "物业管理", "80.4"],
            "forbid_not_found_cite": True,
        },
        {
            "id": "C4",
            "category": "C_多模态材料识别审核",
            "compare_4b": False,
            "prompt": "请查看附带的《食品经营许可证》申请表图片，核对并提取该表的受理编号、食品安全管理员姓名、以及申请经营项目明细。",
            "images": ["sample_food_permit"],
            "files": [],
            "expect_tools_any": ["inspect_material_image"],
            "expect_calc": False,
            "expect_report": False,
            "must_contain": ["mz-sp-20261210-039", "林晓雯", "热食", "冷食"],
            "forbid_not_found_cite": True,
        },
        {
            "id": "C5",
            "category": "C_多模态材料识别审核",
            "compare_4b": False,
            "prompt": "请查看附带的《营业执照》图片，提取该企业的注册资本、住所详细地址以及登记机关名称。",
            "images": ["sample_biz_license"],
            "files": [],
            "expect_tools_any": ["inspect_material_image"],
            "expect_calc": False,
            "expect_report": False,
            "must_contain": [["伍佰万", "500万"], "科创路9号", "梅州市市场监督管理局"],
            "forbid_not_found_cite": True,
        },

        # ---------------- D 类：跨模态 / 跨数据源 + 法规联动研判 ----------------
        {
            "id": "D1",
            "category": "D_跨工具复合法规联动",
            "compare_4b": True,
            "prompt": "请先审核附带的《食品经营许可证》新办申请表图片（受理日期2026年12月10日）找出全部材料缺陷，再检索《行政许可法》说明申请人提交的申请材料不齐全或者不符合法定形式时，行政机关应当在几日内如何处理，逾期不告知有何法律后果？",
            "images": ["sample_food_permit"],
            "files": [],
            "expect_tools_any": ["inspect_material_image"],
            "expect_also_law": True,
            "expect_calc": False,
            "expect_report": False,
            "must_contain": [["联系电话", "电话"], ["签字", "盖章", "签章"], "行政许可法", ["五日", "5日"], "受理"],
            "forbid_not_found_cite": True,
        },
        {
            "id": "D2",
            "category": "D_跨工具复合法规联动",
            "compare_4b": False,
            "prompt": "请先识别附带的《营业执照》副本核验营业期限是否已在2026年12月前届满，再检索《中华人民共和国公司法》中关于公司章程规定的营业期限届满属于公司解散事由的相关条文规定。",
            "images": ["sample_biz_license"],
            "files": [],
            "expect_tools_any": ["inspect_material_image"],
            "expect_also_law": True,
            "expect_calc": False,
            "expect_report": False,
            "must_contain": ["广东嘉应智慧政务科技有限公司", ["届满", "过期", "到期"], "公司法", "解散"],
            "forbid_not_found_cite": True,
        },
        {
            "id": "D3",
            "category": "D_跨工具复合法规联动",
            "compare_4b": True,
            "prompt": "请查询2026年度各部门行政执法统计表（admin_penalty_2026），计算全市8个部门“首违不罚”（minor_exempted）总件数及占全市处罚总件数（penalties）的百分比（保留两位小数），同时检索《行政处罚法》中关于“初次违法且危害后果轻微并及时改正可以不予行政处罚”的条文依据，并生成一份推行柔性执法监督研判专报。",
            "images": [],
            "files": [],
            "expect_tools_any": ["query_gov_data", "python_analysis"],
            "expect_also_law": True,
            "expect_calc": False,
            "expect_report": True,
            "must_contain": ["764", "3150", ["24.25", "24.3"], "行政处罚法", ["第三十三条", "第33条"]],
            "forbid_not_found_cite": True,
        },
        {
            "id": "D4",
            "category": "D_跨工具复合法规联动",
            "compare_4b": False,
            "prompt": "请查询2026年度烟草专卖月度统计表（tobacco_retail_gov），统计全年因“中小学周边禁入”被驳回的申请总数（school_zone_rejections）以及驳回数最高的月份与件数，并检索《未成年人保护法》中关于学校、幼儿园周边不得设置烟酒销售网点的法律条文依据。",
            "images": [],
            "files": [],
            "expect_tools_any": ["query_gov_data", "python_analysis"],
            "expect_also_law": True,
            "expect_calc": False,
            "expect_report": False,
            "must_contain": ["150", ["2026-09", "9月", "九月"], "19", "未成年人保护法", ["第五十九条", "第59条"]],
            "forbid_not_found_cite": True,
        },
    ]


async def evaluate_one_task(model_id: str, task: dict) -> dict:
    t0 = time.perf_counter()
    answer = ""
    steps = []
    reports = []
    sources = []
    verifies = []
    usage = {}
    error_msg = None

    try:
        async for ev in run_agent_stream(
            model_id=model_id,
            user_content=task["prompt"],
            history=[],
            images=task["images"],
            files=task["files"],
            use_kb=True,
            thinking=False,
            temperature=0.0,
        ):
            et = ev["type"]
            if et == "content":
                answer += ev["text"]
            elif et == "agent_step" and ev.get("phase") == "end":
                steps.append({
                    "step": ev["step"],
                    "tool": ev["tool"],
                    "ok": ev["ok"],
                    "time": ev["time"],
                    "summary": ev["summary"],
                })
            elif et == "report":
                reports.append(ev["report"])
            elif et == "sources":
                sources = ev["sources"]
            elif et == "verify":
                verifies = ev["items"]
            elif et == "usage":
                usage = ev
    except Exception as e:
        error_msg = f"{type(e).__name__}: {e}"

    elapsed = round(time.perf_counter() - t0, 3)
    called_tools = [s["tool"] for s in steps]
    ok_tool_calls = sum(1 for s in steps if s["ok"])
    total_tool_calls = len(steps)

    # 1. 检查期望工具是否调用
    tool_req_ok = any(t in called_tools for t in task["expect_tools_any"])
    if task.get("expect_calc"):
        tool_req_ok = tool_req_ok and any(t in called_tools for t in ("calculator", "python_analysis"))
    if task.get("expect_also_law"):
        tool_req_ok = tool_req_ok and any(t in called_tools for t in ("search_laws", "verify_citation"))

    # 2. 检查专报生成完整性（ECharts option + HTML + Excel + Word 真实文件）
    report_ok = True
    if task["expect_report"]:
        if not reports:
            report_ok = False
        else:
            rep = reports[-1]
            rdir = RUNTIME_DIR / "reports" / rep["id"]
            report_ok = (
                bool(rep.get("echarts_option", {}).get("series"))
                and (rdir / "report.html").exists()
                and (rdir / f"{rep['id']}.xlsx").exists()
                and (rdir / f"{rep['id']}.docx").exists()
            )

    # 3. 检查关键数值 / 事实 / 缺陷检出命中率（同时检查正文与生成的专报文字）
    combined_blob = answer
    for rep in reports:
        combined_blob += " " + json.dumps(rep.get("kpis", []), ensure_ascii=False)
        combined_blob += " " + json.dumps(rep.get("findings", []), ensure_ascii=False)
        combined_blob += " " + json.dumps(rep.get("table", {}), ensure_ascii=False)
    norm_blob = _norm_text(combined_blob)

    matched_rules = []
    missed_rules = []
    for rule in task["must_contain"]:
        if _match_rule(norm_blob, rule):
            matched_rules.append(rule)
        else:
            missed_rules.append(rule)
    content_hit_rate = round(len(matched_rules) / max(len(task["must_contain"]), 1), 4)
    content_all_ok = len(missed_rules) == 0

    # 4. 检查是否有虚假法条引用（注意 A5 是测试虚构条号拒答，如果模型提到“不存在第120条”会被正则扫到，排除拒答语境）
    fabricated_cites = []
    if task.get("forbid_not_found_cite"):
        is_refusal = any(w in answer for w in ("不存在", "没有第一百二十条", "无第一百二十条", "仅 86 条", "共 86 条", "共86条"))
        for v in verifies:
            if v["status"] == "not_found" and not (task["id"] == "A5" and is_refusal):
                fabricated_cites.append(f"{v['law']}{v['article']}")

    task_passed = (
        error_msg is None
        and tool_req_ok
        and report_ok
        and content_all_ok
        and len(fabricated_cites) == 0
    )

    status_tag = "PASS" if task_passed else "FAIL"
    print(
        f"[{model_id}][{task['id']}][{status_tag}] steps={total_tool_calls}({ok_tool_calls} ok) "
        f"hit={len(matched_rules)}/{len(task['must_contain'])} rep={len(reports)} time={elapsed}s "
        + (f"MISSED={missed_rules}" if missed_rules else "")
        + (f" ERR={error_msg}" if error_msg else "")
    )

    return {
        "task_id": task["id"],
        "category": task["category"],
        "model": model_id,
        "passed": task_passed,
        "tool_req_ok": tool_req_ok,
        "report_ok": report_ok,
        "content_hit_rate": content_hit_rate,
        "missed_rules": missed_rules,
        "fabricated_cites": fabricated_cites,
        "tool_steps": total_tool_calls,
        "ok_tool_calls": ok_tool_calls,
        "called_tools": called_tools,
        "reports_generated": [r["id"] for r in reports],
        "sources_count": len(sources),
        "verified_cites": sum(1 for v in verifies if v["status"] == "verified"),
        "ttft": usage.get("ttft"),
        "total_time": elapsed,
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "completion_tokens": usage.get("completion_tokens", 0),
        "cost": usage.get("cost", 0.0),
        "answer_preview": answer[:320],
        "steps_detail": steps,
    }


def summarize_records(records: list[dict]) -> dict:
    n = len(records)
    passed = sum(1 for r in records if r["passed"])
    total_calls = sum(r["tool_steps"] for r in records)
    ok_calls = sum(r["ok_tool_calls"] for r in records)
    rep_tasks = [r for r in records if r["reports_generated"] or not r["report_ok"]]
    rep_expected = [r for r in records if not r["report_ok"] or len(r["reports_generated"]) > 0]

    by_cat: dict[str, dict] = {}
    for r in records:
        cat = r["category"]
        g = by_cat.setdefault(cat, {"n": 0, "passed": 0, "tool_calls": 0, "ok_calls": 0, "avg_hit": 0.0, "avg_time": 0.0})
        g["n"] += 1
        g["passed"] += int(r["passed"])
        g["tool_calls"] += r["tool_steps"]
        g["ok_calls"] += r["ok_tool_calls"]
        g["avg_hit"] += r["content_hit_rate"]
        g["avg_time"] += r["total_time"]

    for g in by_cat.values():
        g["pass_rate"] = round(g["passed"] / g["n"], 4)
        g["tool_success_rate"] = round(g["ok_calls"] / max(g["tool_calls"], 1), 4)
        g["avg_steps"] = round(g["tool_calls"] / g["n"], 2)
        g["avg_hit"] = round(g["avg_hit"] / g["n"], 4)
        g["avg_time"] = round(g["avg_time"] / g["n"], 2)

    return {
        "tasks": n,
        "passed": passed,
        "task_completion_rate": round(passed / max(n, 1), 4),
        "avg_fact_hit_rate": round(sum(r["content_hit_rate"] for r in records) / max(n, 1), 4),
        "total_tool_calls": total_calls,
        "ok_tool_calls": ok_calls,
        "tool_call_success_rate": round(ok_calls / max(total_calls, 1), 4),
        "avg_tool_steps": round(total_calls / max(n, 1), 2),
        "fabricated_citations": sum(len(r["fabricated_cites"]) for r in records),
        "avg_time_s": round(sum(r["total_time"] for r in records) / max(n, 1), 2),
        "avg_cost_rmb": round(sum(r["cost"] for r in records) / max(n, 1), 5),
        "total_cost_rmb": round(sum(r["cost"] for r in records), 5),
        "by_category": by_cat,
    }


async def main():
    upload_fid = _prepare_uploaded_test_excel()
    tasks = build_tasks(upload_fid)

    print(f"================ 1. 主力模型 Qwen3-32B-AWQ 全量 20 题 Agent 评测 ================")
    rec_32b = []
    for t in tasks:
        rec_32b.append(await evaluate_one_task("qwen3-32b", t))

    cmp_tasks = [t for t in tasks if t.get("compare_4b")]
    print(f"\n================ 2. 轻量模型 Qwen3-VL-4B 代表性 {len(cmp_tasks)} 题对比评测 ================")
    rec_4b = []
    for t in cmp_tasks:
        rec_4b.append(await evaluate_one_task("qwen3-vl-4b", t))

    cmp_ids = {t["id"] for t in cmp_tasks}
    rec_32b_sub = [r for r in rec_32b if r["task_id"] in cmp_ids]

    out = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "main_32b_all_20": summarize_records(rec_32b),
        "compare_8_subset": {
            "qwen3-32b": summarize_records(rec_32b_sub),
            "qwen3-vl-4b": summarize_records(rec_4b),
        },
        "details_32b": rec_32b,
        "details_4b": rec_4b,
    }

    out_path = PROJECT_DIR / "docs" / "STAGE3_EVAL_RESULTS.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n评测结果已保存至: {out_path}")
    print("32B 全量汇总:", json.dumps(out["main_32b_all_20"], ensure_ascii=False, indent=2))
    print("8题对比汇总:", json.dumps(out["compare_8_subset"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
