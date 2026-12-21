"""阶段四复杂政务任务拆解与有向状态图编排引擎（基于 LangGraph StateGraph）。

设计目标：
解决阶段三自由 ReAct 循环在多依赖政务任务中出现的“并行工具调用早产参数（Premature Parameterization）”与“局部查询遗漏全局汇总”问题，将复杂任务显式拆解为四个受控状态节点：
  START -> planner（任务拆解与拓扑规划）
        -> gatherer（第一阶段：多模态 OCR / 法规检索 / 数据全量取证，禁用早产报表与空算）
        -> [条件边] computer_reporter（第二阶段：基于真实取证结果做二次精确核算与多格式专报出表）
        -> synthesizer（第三阶段：流式生成结构化政务研判结论 + 法条引用核验） -> END
"""
import asyncio
import json
import time
from typing import Any, AsyncIterator, TypedDict

from .. import llm
from ..rag.retriever import get_index
from ..rag.verify import verify_answer
from ..router.pricing import compute_billing
from ..settings import APP_NAME, UPLOAD_DIR
from ..tools.registry import TOOL_LABELS, TOOLS_SCHEMA, execute_tool

try:
    from langgraph.graph import END, START, StateGraph
    HAS_LANGGRAPH = True
except ImportError:  # 本地 Windows 开发环境未装 langgraph 时的轻量兼容垫片（服务器已安装正式 langgraph）
    HAS_LANGGRAPH = False
    START = "__start__"
    END = "__end__"


GATHER_TOOL_NAMES = {
    "inspect_material_image",
    "list_gov_datasets",
    "query_gov_data",
    "python_analysis",
    "search_laws",
    "verify_citation",
}
COMPUTE_REPORT_TOOL_NAMES = {
    "calculator",
    "python_analysis",
    "generate_gov_report",
}


class GovGraphState(TypedDict):
    question: str
    attachment_hint: str
    plan_steps: list[str]
    need_compute: bool
    need_report: bool
    evidence_blocks: list[str]
    compute_blocks: list[str]
    final_answer: str


def _filter_tools(allowed: set[str], use_kb: bool) -> list[dict]:
    names = set(allowed)
    if not use_kb:
        names -= {"search_laws", "verify_citation"}
    return [t for t in TOOLS_SCHEMA if t["function"]["name"] in names]


def _attachment_hint(images: list[str], files: list[str]) -> str:
    lines = []
    if images:
        lines.append(f"- 待核验图片材料 ID：{', '.join(images)}（必须调用 `inspect_material_image` 提取全部字段与合规问题）")
    if files:
        descs = []
        for fid in files:
            mp = UPLOAD_DIR / f"{fid}.meta.json"
            if mp.exists():
                try:
                    orig = json.loads(mp.read_text(encoding="utf-8")).get("name", fid)
                    descs.append(f"{fid}（原名：{orig}）")
                    continue
                except Exception:
                    pass
            descs.append(fid)
        lines.append(f"- 已上传数据表格 file_id：{', '.join(descs)}（可在 `python_analysis` 中调用 `load_dataset('<file_id>')` 分析）")
    return ("【会话附件】\n" + "\n".join(lines) + "\n\n") if lines else ""


def _deterministic_plan(question: str, feats: dict[str, Any], use_kb: bool) -> tuple[list[str], bool, bool]:
    """构建低延迟、确定性的阶段拆解计划（无需额外消耗一次大模型规划调用，亦可清晰展示拓扑步骤）。"""
    steps = []
    if feats.get("has_image"):
        steps.append("阶段1-视觉取证：调用多模态模型提取图片全部登记字段并筛查漏填、过期与签章隐患")
    if feats.get("has_table"):
        steps.append("阶段1-表格探查：读取会话上传的 Excel/CSV 数据表并执行全量统计聚合")
    elif feats.get("wants_data"):
        steps.append("阶段1-数据取证：查询内置政务统计数据库获取明细行与全局汇总指标")
    if use_kb and feats.get("wants_law"):
        steps.append("阶段1-法规溯源：检索国家法律法规知识库获取权威条文依据与条号核验")

    need_report = bool(feats.get("wants_report"))
    need_compute = bool(feats.get("wants_calc") or feats.get("wants_data") or need_report)
    if need_report:
        steps.append("阶段2-核算与出表：基于阶段1真实取证数据精确核算核心 KPI 并生成四格式政务专报")
    elif need_compute:
        steps.append("阶段2-精确核算：基于已获取的真实原始数值执行差值、总和与百分比精确运算")

    steps.append("阶段3-研判合成：汇总全部取证结果、报表结论与法条角标，生成规范政务回复并做引用核验")
    return steps, need_compute, need_report


async def run_langgraph_stream(
    model_id: str,
    user_content: str,
    history: list[dict],
    features: dict[str, Any],
    images: list[str] | None = None,
    files: list[str] | None = None,
    use_kb: bool = True,
    thinking: bool = False,
    temperature: float = 0.1,
) -> AsyncIterator[dict]:
    """运行四阶段 LangGraph StateGraph 工作流并实时产出 SSE 事件流。"""
    images = images or []
    files = files or []
    queue: asyncio.Queue[dict | None] = asyncio.Queue()

    ctx: dict[str, Any] = {
        "images": images,
        "files": files,
        "sources": [],
        "reports": [],
        "extra_usage": [],
    }
    metrics = {
        "t0": time.time(),
        "first_ttft": None,
        "pt": 0,
        "ct": 0,
        "token_cost": 0.0,
        "gpu_cost": 0.0,
        "step_no": 0,
    }

    def _record_usage(ev: dict, elapsed_node: float):
        if metrics["first_ttft"] is None and ev.get("ttft") is not None:
            metrics["first_ttft"] = ev["ttft"]
        pt = ev.get("prompt_tokens", 0)
        ct = ev.get("completion_tokens", 0)
        metrics["pt"] += pt
        metrics["ct"] += ct
        bill = compute_billing(model_id, pt, ct, elapsed_node, used_kb_retrieval=False)
        metrics["token_cost"] += bill["token_cost"]
        metrics["gpu_cost"] += bill["gpu_cost"]

    async def _run_tool_phase(
        phase_title: str,
        sys_instruction: str,
        user_prompt: str,
        allowed_tools: list[dict],
        max_rounds: int = 2,
    ) -> list[str]:
        """在单个图节点内执行受限工具集调用，收集结构化证据文本块。"""
        notes: list[str] = []
        if not allowed_tools:
            return notes
        msgs: list[dict] = [
            {"role": "system", "content": sys_instruction},
            {"role": "user", "content": user_prompt},
        ]
        for r_idx in range(1, max_rounds + 1):
            await queue.put({"type": "status", "text": f"LangGraph [{phase_title}] 正在执行（第 {r_idx} 步）…"})
            t_call = time.perf_counter()
            step_text = ""
            step_calls: list[dict] = []
            async for ev in llm.stream_chat(
                model_id,
                msgs,
                temperature=temperature,
                max_tokens=2800,
                enable_thinking=False,
                tools=allowed_tools,
            ):
                if ev["type"] == "content":
                    step_text += ev["text"]
                elif ev["type"] == "tool_calls":
                    step_calls = ev["calls"]
                elif ev["type"] == "usage":
                    _record_usage(ev, time.perf_counter() - t_call)

            if not step_calls:
                if step_text.strip():
                    notes.append(step_text.strip())
                break

            norm_calls = []
            for i, tc in enumerate(step_calls):
                cid = tc.get("id") or f"lg_{metrics['step_no']}_{i}"
                cname = (tc.get("name") or "").strip()
                raw_args = tc.get("arguments") or "{}"
                try:
                    p = json.loads(raw_args)
                    hist_args = raw_args if isinstance(p, dict) else json.dumps({"_v": p}, ensure_ascii=False)
                except Exception:
                    hist_args = json.dumps({"_malformed": raw_args[:300]}, ensure_ascii=False)
                norm_calls.append({"id": cid, "name": cname, "raw": raw_args, "hist": hist_args})

            msgs.append({
                "role": "assistant",
                "content": step_text or "",
                "tool_calls": [
                    {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["hist"]}}
                    for c in norm_calls
                ],
            })

            for c in norm_calls:
                metrics["step_no"] += 1
                sno = metrics["step_no"]
                tname = c["name"]
                tlabel = f"[{phase_title}] {TOOL_LABELS.get(tname, tname)}"
                try:
                    p_args = json.loads(c["raw"]) if c["raw"] else {}
                except Exception:
                    p_args = {"_raw": c["raw"]}

                await queue.put({"type": "status", "text": f"正在执行：{tlabel}…"})
                await queue.put({
                    "type": "agent_step",
                    "phase": "start",
                    "step": sno,
                    "tool": tname,
                    "label": tlabel,
                    "args": p_args,
                })

                exec_out = await execute_tool(tname, c["raw"], ctx)
                res_json = json.dumps(exec_out["result"], ensure_ascii=False)
                if len(res_json) > 7000:
                    res_json = res_json[:7000] + "...(已截断)"

                msgs.append({
                    "role": "tool",
                    "tool_call_id": c["id"],
                    "name": tname,
                    "content": res_json,
                })
                notes.append(f"【工具 {tname} 参数 {json.dumps(exec_out['args'], ensure_ascii=False)} 返回结果】\n{res_json}")

                res_obj = exec_out["result"]
                if tname == "python_analysis" and isinstance(res_obj, dict) and res_obj.get("stdout"):
                    out_prev = res_obj["stdout"][:1500]
                elif tname == "inspect_material_image" and isinstance(res_obj, dict) and res_obj.get("extracted_result"):
                    out_prev = res_obj["extracted_result"][:1500]
                else:
                    out_prev = json.dumps(res_obj, ensure_ascii=False, indent=2)[:1500]

                await queue.put({
                    "type": "agent_step",
                    "phase": "end",
                    "step": sno,
                    "tool": tname,
                    "label": tlabel,
                    "args": exec_out["args"],
                    "ok": exec_out["ok"],
                    "time": exec_out["time"],
                    "summary": exec_out["summary"],
                    "output": out_prev,
                })

                if exec_out.get("sources_added"):
                    await queue.put({
                        "type": "sources",
                        "sources": ctx["sources"],
                        "steps": [f"LangGraph 取证节点累计采纳 {len(ctx['sources'])} 条法规依据"],
                        "mode": "langgraph_rag",
                        "time": exec_out["time"],
                    })
                if exec_out.get("new_report"):
                    await queue.put({"type": "report", "report": exec_out["new_report"]})

        return notes

    # ---------------- 定义 LangGraph 四个节点函数 ----------------
    async def planner_node(state: GovGraphState) -> dict:
        plan_steps, need_comp, need_rep = _deterministic_plan(state["question"], features, use_kb)
        metrics["step_no"] += 1
        sno = metrics["step_no"]
        plan_text = "\n".join(f"{i}. {s}" for i, s in enumerate(plan_steps, 1))
        await queue.put({
            "type": "agent_step",
            "phase": "end",
            "step": sno,
            "tool": "langgraph_planner",
            "label": "🕸️ LangGraph 状态图拓扑拆解",
            "args": {"engine": "LangGraph StateGraph", "intent": features.get("intent"), "difficulty": features.get("difficulty")},
            "ok": True,
            "time": 0.001,
            "summary": f"拆解为 {len(plan_steps)} 个受控执行阶段（先取证 → 后核算/出表 → 终局合成）",
            "output": plan_text,
        })
        return {"plan_steps": plan_steps, "need_compute": need_comp, "need_report": need_rep}

    async def gather_node(state: GovGraphState) -> dict:
        g_tools = _filter_tools(GATHER_TOOL_NAMES, use_kb)
        sys_inst = (
            f"你是“{APP_NAME}”的 LangGraph【阶段1：数据、视觉与法规取证节点】。\n"
            "你的唯一职责是调用取证工具把回答用户问题所需的全部原始数据、图片字段与法律条文一次性查全：\n"
            "1. 若有图片材料 ID，必须调用 `inspect_material_image` 提取全部字段与缺陷。\n"
            "2. 若涉及内置政务表：`tobacco_retail_gov`（仅12行）和 `admin_penalty_2026`（仅8行）请优先用 `python_analysis` 或 `SELECT *` 读取全表并打印所有列的总和（SUM）、最大值行及首末月数值，切忌用狭隘的 LIMIT 1 漏掉全年总计；`hotline_12345` 用 SQL 分组聚合或 `python_analysis` 算出完整汇总。\n"
            "3. 若有上传表格 file_id，调用 `python_analysis` 执行 `df = load_dataset('<file_id>')` 打印列名、总和、占比与极值行。\n"
            "4. 若问题涉及法律条文或法定处理程序，必须调用 `search_laws` 获取权威法条。\n"
            "注意：本节点不要撰写长篇最终报告，只需调用工具把证据取齐。"
        )
        u_prompt = state["attachment_hint"] + "用户任务：\n" + state["question"]
        notes = await _run_tool_phase("阶段1·取证", sys_inst, u_prompt, g_tools, max_rounds=2)
        return {"evidence_blocks": notes}

    async def compute_report_node(state: GovGraphState) -> dict:
        # 若需要专报，开放 calculator + python_analysis + generate_gov_report；若只需补充计算且尚无报告，不开放 generate_gov_report 以免误出表
        allowed = set(COMPUTE_REPORT_TOOL_NAMES)
        if not state["need_report"]:
            allowed.discard("generate_gov_report")
        c_tools = _filter_tools(allowed, use_kb=False)
        ev_text = "\n\n".join(state["evidence_blocks"]) or "（阶段1未返回工具输出）"
        sys_inst = (
            f"你是“{APP_NAME}”的 LangGraph【阶段2：精确核算与专报生成节点】。\n"
            "下面已经提供了阶段1取证得到的真实原始数据/OCR结果：\n"
            "1. 请检查用户问题中要求的所有数值（总和、分母、差值、百分比、最高/最低项）。如果阶段1尚未算出某个差值或百分比，立即基于阶段1的真实数字调用 `calculator` 或 `python_analysis` 算准（严禁编造阶段1没有的数字或虚构往年同比）。\n"
            + (
                "2. 当前任务要求生成政务研判专报！你必须调用 `generate_gov_report` 工具，填入与阶段1真实数据严格一致的 `kpis`、`categories`、`series`、`table_columns`、`table_rows`、`findings` 与 `recommendations`。\n"
                if state["need_report"]
                else "2. 若阶段1证据中的数值已经完整精确，可直接结束本节点进入最终撰写。\n"
            )
        )
        u_prompt = f"【用户原始请求】\n{state['question']}\n\n【阶段1已采集的真实证据】\n{ev_text}"
        c_notes = await _run_tool_phase("阶段2·核算与出表", sys_inst, u_prompt, c_tools, max_rounds=2)
        return {"compute_blocks": c_notes}

    async def synthesize_node(state: GovGraphState) -> dict:
        await queue.put({"type": "status", "text": "LangGraph [阶段3·终局研判] 正在生成规范回复…"})
        all_evidence = "\n\n".join(state["evidence_blocks"] + state["compute_blocks"])
        sys_inst = (
            f"你是“{APP_NAME}”，现在处于 LangGraph【阶段3：终局研判合成节点】。\n"
            "请严格依据下方已采集与核算完毕的真实工具证据，向用户输出完整、准确、条理清晰的中文政务答复：\n"
            "1. 若做过多模态图片核验，必须先列出提取到的关键主体登记信息（包括企业/经营者名称、信用代码/受理编号、法定代表人、面积/经营项目、营业期限/有效期等），再分点列出发现的合规问题。\n"
            "2. 所有统计总量、分母、差值、百分比必须完整写出（例如同时写出分子件数、分母总件数与占比百分比），且 100% 忠于下方工具输出，严禁虚构不存在的同比数据。\n"
            "3. 引用阶段1检索到的法条时，严格写成“《法律全称》第X条”并标注对应角标如 `[1]`、`[2]`。\n"
            "4. 若已生成政务专报，界面已自动渲染交互式图表与网页/Excel/Word下载卡片，正文请聚焦核心数据洞察与监管建议，不要输出 HTML 代码。"
        )
        synth_msgs: list[dict] = [{"role": "system", "content": sys_inst}]
        for h in history[-6:]:
            synth_msgs.append({"role": h["role"], "content": h["content"]})
        synth_msgs.append({
            "role": "user",
            "content": f"【用户问题】\n{state['question']}\n\n【工具取证与核算全量记录】\n{all_evidence}",
        })

        t_syn = time.perf_counter()
        ans = ""
        async for ev in llm.stream_chat(
            model_id,
            synth_msgs,
            temperature=temperature,
            max_tokens=3500,
            enable_thinking=thinking,
            tools=None,
        ):
            if ev["type"] == "reasoning":
                await queue.put(ev)
            elif ev["type"] == "content":
                ans += ev["text"]
                await queue.put(ev)
            elif ev["type"] == "usage":
                _record_usage(ev, time.perf_counter() - t_syn)

        return {"final_answer": ans}

    def route_after_gather(state: GovGraphState) -> str:
        if state.get("need_compute") or state.get("need_report"):
            return "compute_report"
        return "synthesize"

    async def _execute_graph():
        init_state: GovGraphState = {
            "question": user_content,
            "attachment_hint": _attachment_hint(images, files),
            "plan_steps": [],
            "need_compute": False,
            "need_report": False,
            "evidence_blocks": [],
            "compute_blocks": [],
            "final_answer": "",
        }
        try:
            if HAS_LANGGRAPH:
                builder = StateGraph(GovGraphState)
                builder.add_node("planner", planner_node)
                builder.add_node("gather", gather_node)
                builder.add_node("compute_report", compute_report_node)
                builder.add_node("synthesize", synthesize_node)

                builder.add_edge(START, "planner")
                builder.add_edge("planner", "gather")
                builder.add_conditional_edges(
                    "gather",
                    route_after_gather,
                    {"compute_report": "compute_report", "synthesize": "synthesize"},
                )
                builder.add_edge("compute_report", "synthesize")
                builder.add_edge("synthesize", END)
                graph = builder.compile()
                final_state = await graph.ainvoke(init_state)
            else:
                st = dict(init_state)
                st.update(await planner_node(st))  # type: ignore[arg-type]
                st.update(await gather_node(st))   # type: ignore[arg-type]
                if route_after_gather(st) == "compute_report":  # type: ignore[arg-type]
                    st.update(await compute_report_node(st))    # type: ignore[arg-type]
                st.update(await synthesize_node(st))            # type: ignore[arg-type]
                final_state = st

            ans = final_state.get("final_answer", "")
            # 累加子模型（如视觉工具 Qwen3-VL-4B）开销
            for eu in ctx.get("extra_usage") or []:
                ept = eu.get("prompt_tokens", 0)
                ect = eu.get("completion_tokens", 0)
                edt = eu.get("total_time", 0.0)
                metrics["pt"] += ept
                metrics["ct"] += ect
                eb = compute_billing("qwen3-vl-4b", ept, ect, edt, used_kb_retrieval=False)
                metrics["token_cost"] += eb["token_cost"]
                metrics["gpu_cost"] += eb["gpu_cost"]

            # 引用后核验
            idx = get_index()
            if idx.ready and ans.strip():
                vitems = verify_answer(ans, ctx["sources"], idx)
                if vitems:
                    await queue.put({"type": "verify", "items": vitems})

            t_total = round(time.time() - metrics["t0"], 3)
            # 若使用了法规检索，计入一次辅助检索折算
            aux_add = 0.00007 if ctx["sources"] else 0.0
            await queue.put({
                "type": "usage",
                "prompt_tokens": metrics["pt"],
                "completion_tokens": metrics["ct"],
                "ttft": metrics["first_ttft"] if metrics["first_ttft"] is not None else t_total,
                "total_time": t_total,
                "tokens_per_s": round(metrics["ct"] / t_total, 1) if t_total >= 0.2 and metrics["ct"] > 0 else None,
                "cost": round(metrics["token_cost"], 6),
                "token_cost": round(metrics["token_cost"], 6),
                "gpu_cost": round(metrics["gpu_cost"] + aux_add, 6),
                "tool_steps": metrics["step_no"],
                "orchestration": "langgraph",
            })
        except Exception as e:
            await queue.put({"type": "_graph_error", "error": e})
        finally:
            await queue.put(None)

    worker = asyncio.create_task(_execute_graph())
    try:
        while True:
            item = await queue.get()
            if item is None:
                break
            if item.get("type") == "_graph_error":
                raise item["error"]
            yield item
    finally:
        if not worker.done():
            worker.cancel()
