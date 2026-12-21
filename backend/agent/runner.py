"""多步工具调用 Agent 编排引擎（ReAct / Tool-Calling Loop + SSE 实时事件流）。"""
import json
import time
from typing import AsyncIterator

from .. import llm
from ..rag.retriever import get_index
from ..rag.verify import verify_answer
from ..router.pricing import compute_billing
from ..settings import APP_NAME, UPLOAD_DIR
from ..tools.registry import TOOL_LABELS, TOOLS_SCHEMA, execute_tool

MAX_AGENT_STEPS = 8

AGENT_SYSTEM_PROMPT = """你是“{app}”，一个具备多工具协同编排能力的政务智能体（GovAgent）。你可以通过调用工具完成法律法规检索核验、精确数学计算、政务统计数据分析、交互式研判专报生成以及多模态政务材料看图初审。

【核心工作准则】
1. 法规有据、零编造：
   - 凡涉及具体法律条文、法定程序、审批/补正时限、处罚幅度、复议诉讼规定，必须先调用 `search_laws` 或 `verify_citation` 获取权威条文，严禁凭记忆编造条文或条号。
   - 引用工具返回的法条时，严格使用“《法律全称》第X条”格式，并在句末标注工具给出的角标（如 `[1]`、`[2]`）。
   - 若工具核查返回某条号不存在（`exact_miss` 或 `not_found`），必须直接如实告知用户该条文不存在及该法总条数，严禁顺着错误条号编造。
2. 数值精确、零心算、零虚构：
   - 凡涉及金额、罚款区间、总和汇总、占比、按期办结率、满意率、复议纠错率、月度差值/环比变化等运算，必须调用 `calculator`、`query_gov_data`（用 `SUM(...)` 及 `100.0 * a / b` 浮点除法，避免 SQLite 整数整除为 0）或 `python_analysis` 计算，严禁心算多行数字相加或做减法。
   - 严禁编造数据表中不存在的维度或历史对比数值（例如数据表仅有 2026 年单年数据时，绝不可虚构“同比去年增长 X%”，只能陈述真实计算出的总量、均值、峰值月份、首末月变化或结构占比）。
3. 政务数据研判与专报生成：
   - 系统内置三套政务统计表：
     * `hotline_12345(month, district, category, tickets, resolved_on_time, satisfied, avg_handle_hours)`
     * `admin_penalty_2026(department, inspections, penalties, minor_exempted, hearings, fine_amount_wan, reconsideration_cases, revoked_or_changed)`
     * `tobacco_retail_gov(month, new_permits, renewals, school_zone_rejections, inspections, illegal_cases, fine_wan, avg_approval_days, online_rate_pct)`
   - 若有会话上传的 Excel/CSV 表格，先用 `list_gov_datasets` 查看列结构，再用 `python_analysis` 中 `load_dataset('<file_id>')` 分析；内置表可直接用 `query_gov_data` 或 `python_analysis` 获取真实统计结果。
   - 当用户要求生成“报表”、“专报”、“可视化图表”或“数据分析研判报告”时，必须在拿到真实统计数值后调用 `generate_gov_report` 工具，填入准确的 `kpis`、`categories`、`series`、`table_columns`、`table_rows`、`findings` 与 `recommendations`。
4. 多模态政务材料识别与合规审核：
   - 当会话附带了图片材料 ID 或用户提到了内置材料样例（`sample_food_permit`、`sample_biz_license`、`sample_hotline_chart`）时，必须先调用 `inspect_material_image` 提取图片全部文字字段并核查漏填项、过期日期、未签章或异常指标；如需法规依据或数据核算，再继续调用 `search_laws` 或 `calculator`。
   - 多模态核验的最终回答中，必须先完整列出提取到的核心主体与登记字段信息（尤其是用户点名要求提取的名称、编号、人员、面积、经营项目、期限等），再分点列出合规问题与法律依据。
5. 多子问题闭环与回复风格：
   - 当用户问题包含多个子任务（如“先查总数和最高月份、再算差值或查法条”）时，必须在同一回合内连续调用工具直至所有子问题全部解决，严禁输出“接下来我将计算…请稍等”之类的半截回复提前结束！
   - 使用规范、清晰、有条理的政务中文；若已调用 `generate_gov_report`，界面会自动展示交互式图表卡片及专报网页/Excel/Word 下载按钮，你在正文中只需简明总结核心统计数据、研判结论与工作建议，不要输出原始 HTML 代码。"""


def _build_attachment_hint(images: list[str], files: list[str]) -> str:
    lines = []
    if images:
        lines.append(
            f"- 已附带待核验图片材料 ID：{', '.join(images)}（请调用 `inspect_material_image` 工具传入对应 `image_id` 进行视觉文字提取与合规初审）"
        )
    if files:
        file_descs = []
        for fid in files:
            meta_p = UPLOAD_DIR / f"{fid}.meta.json"
            if meta_p.exists():
                try:
                    orig = json.loads(meta_p.read_text(encoding="utf-8")).get("name", fid)
                    file_descs.append(f"{fid}（原文件名：{orig}）")
                    continue
                except Exception:
                    pass
            file_descs.append(fid)
        lines.append(
            f"- 已上传数据表格文件 file_id：{', '.join(file_descs)}（可调用 `list_gov_datasets` 查看列结构，或在 `python_analysis` 中使用 `load_dataset('<file_id>')` 读取完整表格）"
        )
    if not lines:
        return ""
    return "【当前会话附件上下文】\n" + "\n".join(lines) + "\n\n"


async def run_agent_stream(
    model_id: str,
    user_content: str,
    history: list[dict],
    images: list[str] | None = None,
    files: list[str] | None = None,
    use_kb: bool = True,
    thinking: bool = False,
    temperature: float = 0.2,
) -> AsyncIterator[dict]:
    """执行多步 Agent 工具编排，按 SSE 事件字典逐项异步产出。"""
    images = images or []
    files = files or []

    active_tools = (
        TOOLS_SCHEMA
        if use_kb
        else [t for t in TOOLS_SCHEMA if t["function"]["name"] not in ("search_laws", "verify_citation")]
    )

    sys_prompt = AGENT_SYSTEM_PROMPT.format(app=APP_NAME)
    if not use_kb:
        sys_prompt += "\n\n【注意】当前用户已关闭法规知识库开关，请勿检索法条库，仅使用计算、数据分析、报表生成或视觉工具作答。"

    messages: list[dict] = [{"role": "system", "content": sys_prompt}]
    for h in history:
        messages.append({"role": h["role"], "content": h["content"]})

    hint = _build_attachment_hint(images, files)
    messages.append({"role": "user", "content": hint + user_content})

    ctx: dict = {
        "images": images,
        "files": files,
        "sources": [],
        "reports": [],
        "extra_usage": [],
    }

    t_start = time.time()
    first_ttft: float | None = None
    total_pt = 0
    total_ct = 0
    total_cost = 0.0
    emitted_any_content = False
    full_answer = ""
    tool_step_counter = 0

    for turn_idx in range(1, MAX_AGENT_STEPS + 1):
        yield {"type": "status", "text": f"Agent 正在规划与推理（第 {turn_idx} 轮）…"}

        step_content = ""
        step_calls: list[dict] = []

        async for ev in llm.stream_chat(
            model_id,
            messages,
            temperature=temperature,
            max_tokens=4096,
            enable_thinking=thinking,
            tools=active_tools,
        ):
            if ev["type"] == "reasoning":
                yield ev
            elif ev["type"] == "content":
                if not step_content and emitted_any_content:
                    sep = "\n\n"
                    full_answer += sep
                    yield {"type": "content", "text": sep}
                step_content += ev["text"]
                full_answer += ev["text"]
                emitted_any_content = True
                yield ev
            elif ev["type"] == "tool_calls":
                step_calls = ev["calls"]
            elif ev["type"] == "usage":
                if first_ttft is None:
                    first_ttft = ev.get("ttft")
                total_pt += ev.get("prompt_tokens", 0)
                total_ct += ev.get("completion_tokens", 0)
                total_cost += ev.get("cost", 0.0)

        # 若本轮没有发起任何工具调用，说明已完成最终回答
        if not step_calls:
            break

        # 规范化 tool_calls 并写入对话上下文（若小模型生成了非法 JSON 字符串，历史记录中必须包装为合法 JSON 以防 vLLM Jinja 模板报 400）
        norm_calls = []
        for idx, tc in enumerate(step_calls):
            cid = tc.get("id") or f"call_{turn_idx}_{idx}"
            cname = (tc.get("name") or "").strip()
            raw_cargs = tc.get("arguments") or "{}"
            try:
                parsed_check = json.loads(raw_cargs)
                history_cargs = raw_cargs if isinstance(parsed_check, dict) else json.dumps({"_value": parsed_check}, ensure_ascii=False)
            except Exception:
                history_cargs = json.dumps({"_malformed_arguments": raw_cargs[:400]}, ensure_ascii=False)
            norm_calls.append({"id": cid, "name": cname, "raw_arguments": raw_cargs, "history_arguments": history_cargs})

        messages.append({
            "role": "assistant",
            "content": step_content or "",
            "tool_calls": [
                {
                    "id": tc["id"],
                    "type": "function",
                    "function": {"name": tc["name"], "arguments": tc["history_arguments"]},
                }
                for tc in norm_calls
            ],
        })

        # 逐个执行工具并实时向前端推送步骤卡片事件
        for tc in norm_calls:
            tool_step_counter += 1
            tname = tc["name"]
            tlabel = TOOL_LABELS.get(tname, tname)
            try:
                preview_args = json.loads(tc["raw_arguments"]) if tc["raw_arguments"] else {}
            except Exception:
                preview_args = {"_raw": tc["raw_arguments"]}

            yield {"type": "status", "text": f"正在执行工具：{tlabel}…"}
            yield {
                "type": "agent_step",
                "phase": "start",
                "step": tool_step_counter,
                "tool": tname,
                "label": tlabel,
                "args": preview_args,
            }

            exec_out = await execute_tool(tname, tc["raw_arguments"], ctx)

            # 将工具输出截取合理长度后回填给模型
            result_json = json.dumps(exec_out["result"], ensure_ascii=False)
            if len(result_json) > 7000:
                result_json = result_json[:7000] + "...(结果过长已截断)"

            messages.append({
                "role": "tool",
                "tool_call_id": tc["id"],
                "name": tname,
                "content": result_json,
            })

            # 生成供前端折叠面板查看的精简输出预览
            res_obj = exec_out["result"]
            if tname == "python_analysis" and isinstance(res_obj, dict) and res_obj.get("stdout"):
                output_preview = res_obj["stdout"][:1500]
            elif tname == "inspect_material_image" and isinstance(res_obj, dict) and res_obj.get("extracted_result"):
                output_preview = res_obj["extracted_result"][:1500]
            else:
                output_preview = json.dumps(res_obj, ensure_ascii=False, indent=2)[:1500]

            yield {
                "type": "agent_step",
                "phase": "end",
                "step": tool_step_counter,
                "tool": tname,
                "label": tlabel,
                "args": exec_out["args"],
                "ok": exec_out["ok"],
                "time": exec_out["time"],
                "summary": exec_out["summary"],
                "output": output_preview,
            }

            if exec_out.get("sources_added"):
                yield {
                    "type": "sources",
                    "sources": ctx["sources"],
                    "steps": [f"Agent 工具累计检索采纳 {len(ctx['sources'])} 条法规依据"],
                    "mode": "agent_tool",
                    "time": exec_out["time"],
                }

            if exec_out.get("new_report"):
                yield {"type": "report", "report": exec_out["new_report"]}

    else:
        # 达到最大工具步数后，执行一次无工具汇总输出，确保总能给出完整结论
        yield {"type": "status", "text": "正在汇总全部工具执行结果生成最终研判…"}
        messages.append({
            "role": "user",
            "content": "请立即根据以上所有工具执行结果，用中文给出完整、清晰的最终回答。",
        })
        async for ev in llm.stream_chat(
            model_id,
            messages,
            temperature=temperature,
            max_tokens=4096,
            enable_thinking=thinking,
            tools=None,
        ):
            if ev["type"] == "reasoning":
                yield ev
            elif ev["type"] == "content":
                if not full_answer and emitted_any_content:
                    yield {"type": "content", "text": "\n\n"}
                full_answer += ev["text"]
                yield ev
            elif ev["type"] == "usage":
                total_pt += ev.get("prompt_tokens", 0)
                total_ct += ev.get("completion_tokens", 0)
                total_cost += ev.get("cost", 0.0)

    # 累加子模型（如 Qwen3-VL-4B 视觉工具）的 token 与模拟费用
    extra_gpu_cost = 0.0
    main_pt, main_ct = total_pt, total_ct
    for eu in ctx.get("extra_usage") or []:
        ept = eu.get("prompt_tokens", 0)
        ect = eu.get("completion_tokens", 0)
        total_pt += ept
        total_ct += ect
        total_cost += eu.get("cost", 0.0)
        extra_gpu_cost += compute_billing("qwen3-vl-4b", ept, ect, eu.get("total_time", 0.0))["gpu_cost"]

    # 引用后核验
    idx = get_index()
    if idx.ready and full_answer.strip():
        vitems = verify_answer(full_answer, ctx["sources"], idx)
        if vitems:
            yield {"type": "verify", "items": vitems}

    t_total = round(time.time() - t_start, 3)
    main_bill = compute_billing(model_id, main_pt, main_ct, t_total, used_kb_retrieval=bool(ctx["sources"]))
    yield {
        "type": "usage",
        "prompt_tokens": total_pt,
        "completion_tokens": total_ct,
        "ttft": first_ttft if first_ttft is not None else t_total,
        "total_time": t_total,
        "tokens_per_s": round(total_ct / t_total, 1) if t_total >= 0.2 and total_ct > 0 else None,
        "cost": round(total_cost, 6),
        "token_cost": round(total_cost, 6),
        "gpu_cost": round(main_bill["gpu_cost"] + extra_gpu_cost, 6),
        "tool_steps": tool_step_counter,
        "orchestration": "react",
    }
