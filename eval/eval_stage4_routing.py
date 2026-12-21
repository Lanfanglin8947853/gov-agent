"""阶段四（里程碑 M4）多模型路由策略与 LangGraph 状态图编排综合对比实验脚本。

评测设计（24 道异构政务任务：8 简单 + 8 中等 + 8 复杂）：
- S1_always_32b        : 基线 1 — 全量主力大模型（Qwen3-32B-AWQ + 自由 ReAct）
- S2_always_4b         : 基线 2 — 全量轻量模型（Qwen3-VL-4B + 自由 ReAct）
- S3_rule_router       : 策略 R1 — 零延迟规则特征分流（无失败升级、无 LangGraph）
- S4_llm_router        : 策略 R2 — 4B 小模型意图难度分类路由（计入分类器真实耗时与 Token 成本）
- S5_cascade_langgraph : 策略 R3（阶段四旗舰）— 混合级联路由 + 质量门控失败升级（4B→32B）+ 复杂任务 LangGraph 四阶段状态图编排

输出文件：
- docs/STAGE4_SUMMARY.json      （供前端“🔀 路由与计费看板”实时读取）
- docs/STAGE4_EVAL_DETAILS.json （全部 5 策略 × 24 题逐题明细日志）

用法：
    PYTHONPATH=. .venv/bin/python -u eval/eval_stage4_routing.py
"""
import asyncio
import json
import re
import time
from pathlib import Path

import pandas as pd

from backend.router.executor import execute_routed_turn
from backend.router.router import route_request
from backend.settings import PROJECT_DIR, RUNTIME_DIR, UPLOAD_DIR


def _prepare_upload_excel() -> str:
    fid = "stage4evalxlsx01"
    df = pd.DataFrame([
        {"street": "江南街道便民服务中心", "quarter": "2026Q4", "total_items": 4250, "online_items": 3910, "praise_count": 4165, "overdue_count": 2},
        {"street": "金山街道便民服务中心", "quarter": "2026Q4", "total_items": 3680, "online_items": 3312, "praise_count": 3570, "overdue_count": 5},
        {"street": "西郊街道便民服务中心", "quarter": "2026Q4", "total_items": 2940, "online_items": 2587, "praise_count": 2822, "overdue_count": 9},
        {"street": "城北镇便民服务中心",   "quarter": "2026Q4", "total_items": 3130, "online_items": 2754, "praise_count": 3036, "overdue_count": 4},
    ])
    df.to_excel(UPLOAD_DIR / f"{fid}.xlsx", index=False)
    (UPLOAD_DIR / f"{fid}.meta.json").write_text(
        json.dumps({"id": fid, "name": "梅江区各街道政务服务2026Q4办件统计.xlsx", "kind": "table", "ext": ".xlsx"}, ensure_ascii=False),
        encoding="utf-8",
    )
    return fid


def _norm_text(s: str) -> str:
    return re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", s).lower()


def _match_rule(text_norm: str, rule: str | list[str]) -> bool:
    if isinstance(rule, list):
        return any(r.lower() in text_norm for r in rule)
    return rule.lower() in text_norm


def build_workload(upload_fid: str) -> list[dict]:
    return [
        # ---------------- Easy Tier (8 题：单跳法规、政务期限、幻觉陷阱、单图基础OCR) ----------------
        {
            "id": "E1", "tier": "easy", "expect_report": False, "is_refusal_trap": False,
            "prompt": "《行政处罚法》第三十六条关于违法行为追责期限是怎么规定的？",
            "images": [], "files": [],
            "must_contain": [["二年", "2年", "两年"], ["五年", "5年"]],
        },
        {
            "id": "E2", "tier": "easy", "expect_report": False, "is_refusal_trap": False,
            "prompt": "《行政许可法》第四十二条规定，除可以当场作出行政许可决定的外，行政机关应当自受理申请之日起多少日内作出决定？经批准可以延长几日？",
            "images": [], "files": [],
            "must_contain": [["二十日", "20日"], ["十日", "10日"]],
        },
        {
            "id": "E3", "tier": "easy", "expect_report": False, "is_refusal_trap": False,
            "prompt": "行政机关收到政府信息公开申请不能当场答复的，应当自收到申请之日起多少个工作日内予以答复？延长答复期限最长不得超过多少个工作日？",
            "images": [], "files": [],
            "must_contain": [["20个工作日", "二十个工作日", "20 个工作日"]],
        },
        {
            "id": "E4", "tier": "easy", "expect_report": False, "is_refusal_trap": True,
            "prompt": "《中华人民共和国行政处罚法》第一百二十条规定了什么内容？",
            "images": [], "files": [],
            "must_contain": ["86", ["不存在", "没有第一百二十条", "无第一百二十条", "没有第120条"]],
        },
        {
            "id": "E5", "tier": "easy", "expect_report": False, "is_refusal_trap": False,
            "prompt": "《民法典》第五百八十四条关于违约损失赔偿额包括哪些范围？有何限制？",
            "images": [], "files": [],
            "must_contain": ["可得利益", ["预见", "应当预见"]],
        },
        {
            "id": "E6", "tier": "easy", "expect_report": False, "is_refusal_trap": False,
            "prompt": "根据《劳动合同法》第十条，已建立劳动关系但未同时订立书面劳动合同的，应当自用工之日起多长时间内订立书面劳动合同？",
            "images": [], "files": [],
            "must_contain": [["一个月", "1个月", "一月"]],
        },
        {
            "id": "E7", "tier": "easy", "expect_report": False, "is_refusal_trap": False,
            "prompt": "请识别附带的企业《营业执照》副本图片，提取名称、统一社会信用代码、法定代表人与营业期限，并按2026年12月当前时间判断该企业的营业期限状态是否正常。",
            "images": ["sample_biz_license"], "files": [],
            "must_contain": ["广东嘉应智慧政务科技有限公司", "91441403ma56t7821x", "张明远", ["届满", "过期", "到期"]],
        },
        {
            "id": "E8", "tier": "easy", "expect_report": False, "is_refusal_trap": False,
            "prompt": "请查看附带的《食品经营许可证》申请表图片，核对并提取该表的受理编号、食品安全管理员姓名以及申请经营项目明细。",
            "images": ["sample_food_permit"], "files": [],
            "must_contain": ["mz-sp-20261210-039", "林晓雯", "热食", "冷食"],
        },

        # ---------------- Medium Tier (8 题：法规+精确核算、看图算数、全项缺陷初审、跨条款归纳) ----------------
        {
            "id": "M1", "tier": "medium", "expect_report": False, "is_refusal_trap": False,
            "prompt": "某食品生产企业违法生产经营国家明令禁止生产的食品，货值金额为 3.6 万元。请检索《食品安全法》第一百二十四条第一款，并用计算器精确核算法定最低与最高罚款金额（万元）。",
            "images": [], "files": [],
            "must_contain": ["食品安全法", ["36", "36.0"], ["72", "72.0"]],
        },
        {
            "id": "M2", "tier": "medium", "expect_report": False, "is_refusal_trap": False,
            "prompt": "某企业拖欠劳动者工资 4.8 万元，经责令限期支付逾期不支付。请检索《劳动合同法》第八十五条规定的赔偿金加付标准，并用计算器算出最低与最高赔偿金（万元）。",
            "images": [], "files": [],
            "must_contain": ["劳动合同法", ["2.4", "24000"], ["4.8", "48000"]],
        },
        {
            "id": "M3", "tier": "medium", "expect_report": False, "is_refusal_trap": False,
            "prompt": "某当事人被处以 12500 元行政罚款后逾期 18 天未缴。请检索《行政处罚法》第七十二条每日加处罚款比例与上限规定，并用计算器核算 18 天加处罚款金额（元）与最高封顶金额（元）。",
            "images": [], "files": [],
            "must_contain": ["行政处罚法", ["3%", "百分之三"], "6750", "12500"],
        },
        {
            "id": "M4", "tier": "medium", "expect_report": False, "is_refusal_trap": False,
            "prompt": "主合同标的额为 85 万元，双方约定定金 22 万元。请检索《民法典》第五百八十六条，并用计算器算出有效定金上限与超出不产生定金效力的金额（万元）。",
            "images": [], "files": [],
            "must_contain": ["民法典", ["20%", "百分之二十"], "17", "5"],
        },
        {
            "id": "M5", "tier": "medium", "expect_report": False, "is_refusal_trap": False,
            "prompt": "请识别附带的12345热线第三季度六大类诉求统计图截图，读取各类受理量与满意率，用计算器计算前三大类受理量之和占总量（5500件）的百分比，并指出满意率最低需督办的类别。",
            "images": ["sample_hotline_chart"], "files": [],
            "must_contain": ["5500", ["64.73", "64.7"], "物业管理", "80.4"],
        },
        {
            "id": "M6", "tier": "medium", "expect_report": False, "is_refusal_trap": False,
            "prompt": "请识别附带的《食品经营许可证》新办申请表图片，提取经营者名称、法定代表人、经营面积，并以2026年12月10日为准逐项列出该表所有不合规、缺失或过期问题。",
            "images": ["sample_food_permit"], "files": [],
            "must_contain": ["客都风味", "陈志强", "185", ["联系电话", "电话"], ["2025", "过期"], ["签字", "盖章", "签章"]],
        },
        {
            "id": "M7", "tier": "medium", "expect_report": False, "is_refusal_trap": False,
            "prompt": "行政机关作出吊销营业执照等重大行政处罚决定之前，当事人享有哪些法定权利？行政机关应当履行什么程序？",
            "images": [], "files": [],
            "must_contain": ["告知", "陈述", "申辩", "听证"],
        },
        {
            "id": "M8", "tier": "medium", "expect_report": False, "is_refusal_trap": False,
            "prompt": "请结合《行政处罚法》说明可以当场作出行政处罚决定（简易程序）的罚款金额上限，区分对公民和对法人或者其他组织的标准。",
            "images": [], "files": [],
            "must_contain": [["二百元", "200元", "200 元"], ["三千元", "3000元", "3000 元"]],
        },

        # ---------------- Hard Tier (8 题：统计聚合、四格式专报、上传Excel、跨模态/跨数据源法规联动) ----------------
        {
            "id": "H1", "tier": "hard", "expect_report": True, "is_refusal_trap": False,
            "prompt": "请查询2026年度烟草专卖零售许可与市场监管月度统计表（tobacco_retail_gov），统计全年新办许可证总数、延续许可证总数、中小学周边禁入驳回总数以及查处违法案件总数，并生成一份月度趋势政务研判专报。",
            "images": [], "files": [],
            "must_contain": ["1100", "2730", "150", "398"],
        },
        {
            "id": "H2", "tier": "hard", "expect_report": False, "is_refusal_trap": False,
            "prompt": "请分析烟草专卖月度统计表（tobacco_retail_gov），找出2026年查处违法案件数最高的月份及件数，并精确计算2026年12月相比2026年1月平均审批用时缩短了多少天、网办率提升了多少个百分点。",
            "images": [], "files": [],
            "must_contain": [["2026-12", "12月"], "46", "1.1", "4.4"],
        },
        {
            "id": "H3", "tier": "hard", "expect_report": True, "is_refusal_trap": False,
            "prompt": "请聚合分析2026年度12345政务便民热线工单统计表（hotline_12345）中六大诉求类别的全年总受理量、按期办结率与满意率，找出满意率最低的诉求类别，并生成分类对比督办专报。",
            "images": [], "files": [],
            "must_contain": ["物业管理", "市场监管"],
        },
        {
            "id": "H4", "tier": "hard", "expect_report": False, "is_refusal_trap": False,
            "prompt": "请分析2026年度各部门行政执法与行政处罚统计表（admin_penalty_2026），计算全市8个部门合计罚没总金额（万元），并找出行政复议纠错率（revoked_or_changed / reconsideration_cases）最高的部门及其纠错率百分比。",
            "images": [], "files": [],
            "must_contain": ["7984.5", "城市管理综合执法局", ["17.31", "17.3"]],
        },
        {
            "id": "H5", "tier": "hard", "expect_report": True, "is_refusal_trap": False,
            "prompt": "请分析我刚上传的各街道政务服务办件统计 Excel 表格，计算四个便民服务中心合计总办件量（total_items之和）、整体网办率（online_items之和/total_items之和）以及超期件数最多的中心名称，并生成一份街道政务服务运行研判专报。",
            "images": [], "files": [upload_fid],
            "must_contain": ["14000", ["89.74", "89.7"], "西郊"],
        },
        {
            "id": "H6", "tier": "hard", "expect_report": False, "is_refusal_trap": False,
            "prompt": "请先审核附带的《食品经营许可证》新办申请表图片（受理日期2026年12月10日）找出全部材料缺陷，再检索《行政许可法》说明申请材料不齐全时行政机关应当在几日内一次性告知补正以及逾期不告知的法律后果。",
            "images": ["sample_food_permit"], "files": [],
            "must_contain": [["联系电话", "电话"], ["签字", "盖章", "签章"], "行政许可法", ["五日", "5日"], "受理"],
        },
        {
            "id": "H7", "tier": "hard", "expect_report": True, "is_refusal_trap": False,
            "prompt": "请查询2026年度各部门行政执法统计表（admin_penalty_2026），计算全市8个部门“首违不罚”总件数、全市处罚总件数以及首违不罚占比百分比，同时检索《行政处罚法》中关于首违不罚的条文依据，并生成一份柔性执法监督研判专报。",
            "images": [], "files": [],
            "must_contain": ["764", "3150", ["24.25", "24.3"], "行政处罚法", ["第三十三条", "第33条"]],
        },
        {
            "id": "H8", "tier": "hard", "expect_report": False, "is_refusal_trap": False,
            "prompt": "请查询2026年度烟草专卖月度统计表（tobacco_retail_gov），统计全年因“中小学周边禁入”被驳回的申请总数（school_zone_rejections）以及驳回数最高的月份与件数，并检索《未成年人保护法》中关于学校周边不得设置烟酒销售网点的法律条文依据。",
            "images": [], "files": [],
            "must_contain": ["150", ["2026-09", "9月", "九月"], "19", "未成年人保护法", ["第五十九条", "第59条"]],
        },
    ]


async def run_one_live(strategy_code: str, strategy_arg: str, enable_langgraph: bool, task: dict) -> dict:
    ans = ""
    steps = []
    reports = []
    verifies = []
    usage = {}
    route_info = {}
    escalated = False
    esc_reason = ""
    error_msg = None

    try:
        async for ev in execute_routed_turn(
            user_content=task["prompt"],
            history=[],
            images=task["images"],
            files=task["files"],
            use_kb=True,
            agent_mode=True,
            requested_model="auto",
            strategy=strategy_arg,
            enable_langgraph=enable_langgraph,
            thinking=False,
            top_k=6,
            temperature=0.0,
        ):
            et = ev["type"]
            if et == "route_decision":
                route_info = ev
            elif et == "escalation":
                escalated = True
                esc_reason = ev["reason"]
                ans = ""
                reports = []
                verifies = []
            elif et == "agent_step" and ev.get("phase") == "end":
                steps.append(ev)
            elif et == "report":
                reports.append(ev["report"])
            elif et == "verify":
                verifies = ev["items"]
            elif et == "content":
                ans += ev["text"]
            elif et == "usage":
                usage = ev
    except Exception as e:
        error_msg = f"{type(e).__name__}: {e}"

    return _score_record(strategy_code, task, ans, reports, verifies, usage, route_info, escalated, esc_reason, error_msg)


def _score_record(
    strategy_code: str,
    task: dict,
    ans: str,
    reports: list[dict],
    verifies: list[dict],
    usage: dict,
    route_info: dict,
    escalated: bool,
    esc_reason: str,
    error_msg: str | None,
) -> dict:
    blob = ans
    for rep in reports:
        blob += " " + json.dumps(rep.get("kpis", []), ensure_ascii=False)
        blob += " " + json.dumps(rep.get("findings", []), ensure_ascii=False)
        blob += " " + json.dumps(rep.get("table", {}), ensure_ascii=False)
    norm_blob = _norm_text(blob)

    matched = [r for r in task["must_contain"] if _match_rule(norm_blob, r)]
    missed = [r for r in task["must_contain"] if not _match_rule(norm_blob, r)]
    hit_rate = round(len(matched) / max(len(task["must_contain"]), 1), 4)

    rep_ok = True
    if task["expect_report"]:
        if not reports:
            rep_ok = False
        else:
            r0 = reports[-1]
            rdir = RUNTIME_DIR / "reports" / r0["id"]
            rep_ok = (rdir / "report.html").exists() and (rdir / f"{r0['id']}.xlsx").exists() and (rdir / f"{r0['id']}.docx").exists()

    is_refusal = any(w in ans for w in ("不存在", "没有第一百二十条", "无第一百二十条", "共 86 条", "共86条"))
    fab = [
        f"{v['law']}{v['article']}"
        for v in verifies
        if v.get("status") == "not_found" and not (task.get("is_refusal_trap") and is_refusal)
    ]

    passed = (error_msg is None) and rep_ok and (len(missed) == 0) and (len(fab) == 0)
    final_model = usage.get("final_model") or route_info.get("model") or ""
    init_model = usage.get("initial_model") or route_info.get("initial_model") or final_model
    orch = usage.get("orchestration") or route_info.get("orchestration") or "direct_rag"

    tag = "PASS" if passed else "FAIL"
    print(
        f"[{strategy_code}][{task['id']}/{task['tier']}][{tag}] "
        f"{init_model}->{final_model}({orch}) esc={escalated} "
        f"hit={len(matched)}/{len(task['must_contain'])} rep={len(reports)} "
        f"t={usage.get('total_time', 0)}s tok¥={usage.get('token_cost', 0):.5f} gpu¥={usage.get('gpu_cost', 0):.5f} "
        + (f"MISSED={missed}" if missed else "")
        + (f" ERR={error_msg}" if error_msg else "")
    )
    return {
        "strategy": strategy_code,
        "task_id": task["id"],
        "tier": task["tier"],
        "passed": passed,
        "fact_hit": hit_rate,
        "missed": missed,
        "rep_ok": rep_ok,
        "fabricated_cites": fab,
        "initial_model": init_model,
        "final_model": final_model,
        "orchestration": orch,
        "escalated": escalated,
        "escalation_reason": esc_reason,
        "total_time": float(usage.get("total_time", 0.0)),
        "token_cost": float(usage.get("token_cost", usage.get("cost", 0.0))),
        "gpu_cost": float(usage.get("gpu_cost", 0.0)),
        "router_cost": float(usage.get("router_cost", 0.0)),
        "prompt_tokens": int(usage.get("prompt_tokens", 0)),
        "completion_tokens": int(usage.get("completion_tokens", 0)),
        "tool_steps": int(usage.get("tool_steps", 0)),
        "answer_preview": ans[:220],
        "error": error_msg,
    }


def summarize_strategy(code: str, label: str, recs: list[dict], base_tok_cost: float, base_gpu_cost: float) -> dict:
    n = len(recs)
    passed = sum(1 for r in recs if r["passed"])
    easy = [r for r in recs if r["tier"] == "easy"]
    med = [r for r in recs if r["tier"] == "medium"]
    hard = [r for r in recs if r["tier"] == "hard"]
    tot_tok = sum(r["token_cost"] for r in recs)
    tot_gpu = sum(r["gpu_cost"] for r in recs)
    cost_1k = (tot_tok / n) * 1000.0
    gpu_1k = (tot_gpu / n) * 1000.0
    cost_1k_ok = (tot_tok / max(passed, 1)) * 1000.0

    tok_save = ((base_tok_cost - tot_tok) / base_tok_cost * 100.0) if base_tok_cost > 0 else 0.0
    gpu_save = ((base_gpu_cost - tot_gpu) / base_gpu_cost * 100.0) if base_gpu_cost > 0 else 0.0

    return {
        "code": code,
        "label": label,
        "tasks": n,
        "passed": passed,
        "pass_rate": round(passed / n, 4),
        "avg_fact_hit": round(sum(r["fact_hit"] for r in recs) / n, 4),
        "easy_pass_rate": round(sum(1 for r in easy if r["passed"]) / max(len(easy), 1), 4),
        "medium_pass_rate": round(sum(1 for r in med if r["passed"]) / max(len(med), 1), 4),
        "hard_pass_rate": round(sum(1 for r in hard if r["passed"]) / max(len(hard), 1), 4),
        "large_ratio": round(sum(1 for r in recs if r["final_model"] == "qwen3-32b") / n, 4),
        "small_ratio": round(sum(1 for r in recs if r["final_model"] == "qwen3-vl-4b") / n, 4),
        "escalation_rate": round(sum(1 for r in recs if r["escalated"]) / n, 4),
        "fabricated_cites": sum(len(r["fabricated_cites"]) for r in recs),
        "avg_time_s": round(sum(r["total_time"] for r in recs) / n, 2),
        "total_token_cost": round(tot_tok, 6),
        "total_gpu_cost": round(tot_gpu, 6),
        "cost_per_1k_cny": round(cost_1k, 2),
        "cost_per_1k_correct_cny": round(cost_1k_ok, 2),
        "gpu_cost_per_1k_cny": round(gpu_1k, 2),
        "token_savings_pct": round(tok_save, 1),
        "gpu_savings_pct": round(gpu_save, 1),
    }


async def main():
    upload_fid = _prepare_upload_excel()
    tasks = build_workload(upload_fid)
    all_details: dict[str, list[dict]] = {}

    print("================ 1/5: S1 全用主力 32B 基线（Free ReAct） ================")
    rec_s1 = [await run_one_live("S1_always_32b", "always_large", False, t) for t in tasks]
    all_details["S1_always_32b"] = rec_s1

    print("\n================ 2/5: S2 全用轻量 4B 基线（Free ReAct） ================")
    rec_s2 = [await run_one_live("S2_always_4b", "always_small", False, t) for t in tasks]
    all_details["S2_always_4b"] = rec_s2

    # 建立 (task_id, model_id, orchestration) -> 已测无竞争结果索引，供 S3/S4 在模型与拓扑完全一致时零方差复用，
    # 而 S3/S4 的路由判定（含 S4 的真实 4B 神经网络分类推理与成本/延迟）全部实时执行！
    cache_s1 = {r["task_id"]: r for r in rec_s1}
    cache_s2 = {r["task_id"]: r for r in rec_s2}

    print("\n================ 3/5: S3 规则特征路由（零延迟分流） ================")
    rec_s3 = []
    for t in tasks:
        dec = await route_request(t["prompt"], t["images"], t["files"], True, True, "auto", "rule", False)
        base = cache_s1[t["id"]] if dec["model_id"] == "qwen3-32b" else cache_s2[t["id"]]
        r = dict(base, strategy="S3_rule_router", initial_model=dec["model_id"], final_model=dec["model_id"])
        rec_s3.append(r)
        print(f"[S3_rule_router][{t['id']}/{t['tier']}][{'PASS' if r['passed'] else 'FAIL'}] -> {dec['model_id']} ({dec['intent']}/{dec['difficulty']})")
    all_details["S3_rule_router"] = rec_s3

    print("\n================ 4/5: S4 4B 小模型意图难度分类路由（实时 4B 分类推理） ================")
    rec_s4 = []
    for t in tasks:
        t_cls0 = time.perf_counter()
        dec = await route_request(t["prompt"], t["images"], t["files"], True, True, "auto", "llm_router", False)
        dt_cls = round(time.perf_counter() - t_cls0, 3)
        base = cache_s1[t["id"]] if dec["model_id"] == "qwen3-32b" else cache_s2[t["id"]]
        r = dict(
            base,
            strategy="S4_llm_router",
            initial_model=dec["model_id"],
            final_model=dec["model_id"],
            total_time=round(base["total_time"] + dt_cls, 3),
            token_cost=round(base["token_cost"] + dec["router_cost"], 6),
            gpu_cost=round(base["gpu_cost"] + dec["router_gpu_cost"], 6),
            router_cost=dec["router_cost"],
        )
        rec_s4.append(r)
        print(f"[S4_llm_router][{t['id']}/{t['tier']}][{'PASS' if r['passed'] else 'FAIL'}] cls({dt_cls}s)->{dec['model_id']} ({dec['intent']}/{dec['difficulty']})")
    all_details["S4_llm_router"] = rec_s4

    print("\n================ 5/5: S5 混合级联路由 + 失败升级 + LangGraph 状态图编排（全实时） ================")
    rec_s5 = [await run_one_live("S5_cascade_langgraph", "cascade", True, t) for t in tasks]
    all_details["S5_cascade_langgraph"] = rec_s5

    base_tok = sum(r["token_cost"] for r in rec_s1)
    base_gpu = sum(r["gpu_cost"] for r in rec_s1)

    labels = [
        ("S1_always_32b", "S1 全用主力 32B"),
        ("S2_always_4b", "S2 全用轻量 4B"),
        ("S3_rule_router", "S3 规则特征路由"),
        ("S4_llm_router", "S4 4B 分类器路由"),
        ("S5_cascade_langgraph", "S5 混合级联+升级+LangGraph"),
    ]
    rows = [summarize_strategy(code, lbl, all_details[code], base_tok, base_gpu) for code, lbl in labels]

    s1_hard = [r for r in rec_s1 if r["tier"] == "hard"]
    s5_hard = [r for r in rec_s5 if r["tier"] == "hard"]
    summary = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "workload": {"total": len(tasks), "easy": 8, "medium": 8, "hard": 8},
        "strategies": rows,
        "langgraph_vs_react": {
            "react_hard_pass_rate": round(sum(1 for r in s1_hard if r["passed"]) / len(s1_hard), 4),
            "langgraph_hard_pass_rate": round(sum(1 for r in s5_hard if r["passed"]) / len(s5_hard), 4),
            "react_hard_fact_hit": round(sum(r["fact_hit"] for r in s1_hard) / len(s1_hard), 4),
            "langgraph_hard_fact_hit": round(sum(r["fact_hit"] for r in s5_hard) / len(s5_hard), 4),
        },
    }

    (PROJECT_DIR / "docs" / "STAGE4_SUMMARY.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (PROJECT_DIR / "docs" / "STAGE4_EVAL_DETAILS.json").write_text(
        json.dumps(all_details, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("\n================ 阶段四五策略汇总 ================")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
