"""统一路由执行调度器：
将多模型路由决策（route_request）、三种执行拓扑（direct_rag / react / langgraph）、
质量门控失败自动升级（4B -> 32B）以及双维度成本账单合并为单一流式入口，
供在线 Web 对话接口（chat.py）与离线路由对比评测（eval_stage4_routing.py）共用。
"""
import base64
import mimetypes
import time
from typing import Any, AsyncIterator

from .. import llm
from ..agent.runner import run_agent_stream
from ..agent.workflow import run_langgraph_stream
from ..prompts import EXACT_MISS_NOTE, GENERAL_SYSTEM, KB_SYSTEM, format_sources
from ..rag.retriever import get_index
from ..rag.verify import verify_answer
from ..settings import APP_NAME, MODELS
from ..tools.vision_tool import resolve_image_path
from .pricing import compute_billing
from .router import LARGE_MODEL, check_quality_gate, route_request


def _image_part(file_id: str) -> dict:
    p = resolve_image_path(file_id)
    if not p or not p.exists():
        raise ValueError(f"图片不存在：{file_id}")
    mime = mimetypes.guess_type(p.name)[0] or "image/png"
    b64 = base64.b64encode(p.read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}


async def _run_direct_rag_once(
    model_id: str,
    user_content: str,
    history: list[dict],
    images: list[str],
    use_kb: bool,
    thinking: bool,
    top_k: int,
    temperature: float,
) -> AsyncIterator[dict]:
    """轻量单轮混合检索 + 生成拓扑（针对无需多步工具的单跳法规/政务问答，极致压缩延迟与 Prompt Token）。"""
    t0 = time.time()
    hits: list[dict] = []
    retrieval = None
    index = get_index()
    if use_kb and index.ready:
        yield {"type": "status", "text": "正在检索法律法规知识库…"}
        retrieval = await index.search(user_content, k=top_k)
        hits = retrieval["hits"]
        srcs = [
            {k: h[k] for k in ("law", "article", "chapter", "section", "version_date", "text", "score", "file")}
            for h in hits
        ]
        yield {
            "type": "sources",
            "sources": srcs,
            "steps": retrieval["steps"],
            "mode": retrieval["mode"],
            "time": retrieval["time"],
        }
    elif use_kb:
        yield {"type": "sources", "sources": [], "steps": ["知识库尚未构建，按通用模式回答"], "mode": "none", "time": 0.0}

    if use_kb and retrieval is not None:
        system = KB_SYSTEM.format(app=APP_NAME, sources=format_sources(hits))
        if retrieval["mode"] == "exact_miss":
            law = retrieval["law"]
            system += "\n" + EXACT_MISS_NOTE.format(
                law=law,
                article=retrieval["article"],
                n=retrieval["law_articles"],
                date=index.laws[law]["version_date"],
            )
    else:
        system = GENERAL_SYSTEM.format(app=APP_NAME)

    messages: list[dict] = [{"role": "system", "content": system}]
    for r in history:
        messages.append({"role": r["role"], "content": r["content"]})
    if images and MODELS[model_id].get("vision"):
        parts = [_image_part(i) for i in images] + [{"type": "text", "text": user_content}]
        messages.append({"role": "user", "content": parts})
    else:
        messages.append({"role": "user", "content": user_content})

    yield {"type": "status", "text": f"{MODELS[model_id]['name']} 正在生成…"}
    content = ""
    pt, ct, ttft, tps = 0, 0, None, None
    async for ev in llm.stream_chat(model_id, messages, temperature=temperature, enable_thinking=thinking):
        if ev["type"] == "content":
            content += ev["text"]
            yield ev
        elif ev["type"] == "reasoning":
            yield ev
        elif ev["type"] == "usage":
            pt = ev.get("prompt_tokens", 0)
            ct = ev.get("completion_tokens", 0)
            ttft = ev.get("ttft")
            tps = ev.get("tokens_per_s")

    if index.ready and content.strip():
        vitems = verify_answer(content, hits, index)
        if vitems:
            yield {"type": "verify", "items": vitems}

    dt = round(time.time() - t0, 3)
    bill = compute_billing(model_id, pt, ct, dt, used_kb_retrieval=bool(use_kb and index.ready))
    yield {
        "type": "usage",
        "prompt_tokens": pt,
        "completion_tokens": ct,
        "ttft": ttft if ttft is not None else dt,
        "total_time": dt,
        "tokens_per_s": tps,
        "cost": bill["token_cost"],
        "token_cost": bill["token_cost"],
        "gpu_cost": bill["gpu_cost"],
        "tool_steps": 0,
        "orchestration": "direct_rag",
    }


async def _run_topology(
    orchestration: str,
    model_id: str,
    user_content: str,
    history: list[dict],
    features: dict[str, Any],
    images: list[str],
    files: list[str],
    use_kb: bool,
    thinking: bool,
    top_k: int,
    temperature: float,
) -> AsyncIterator[dict]:
    if orchestration == "langgraph":
        async for ev in run_langgraph_stream(
            model_id=model_id,
            user_content=user_content,
            history=history,
            features=features,
            images=images,
            files=files,
            use_kb=use_kb,
            thinking=thinking,
            temperature=min(temperature, 0.15),
        ):
            yield ev
    elif orchestration == "react":
        async for ev in run_agent_stream(
            model_id=model_id,
            user_content=user_content,
            history=history,
            images=images,
            files=files,
            use_kb=use_kb,
            thinking=thinking,
            temperature=temperature,
        ):
            yield ev
    else:
        async for ev in _run_direct_rag_once(
            model_id=model_id,
            user_content=user_content,
            history=history,
            images=images,
            use_kb=use_kb,
            thinking=thinking,
            top_k=top_k,
            temperature=temperature,
        ):
            yield ev


async def execute_routed_turn(
    user_content: str,
    history: list[dict],
    images: list[str] | None = None,
    files: list[str] | None = None,
    use_kb: bool = True,
    agent_mode: bool = True,
    requested_model: str | None = "auto",
    strategy: str = "cascade",
    enable_langgraph: bool = True,
    thinking: bool = False,
    top_k: int = 6,
    temperature: float = 0.2,
) -> AsyncIterator[dict]:
    """完整执行一次带多模型路由、可选质量门控失败升级与双维成本审计的请求。"""
    images = images or []
    files = files or []
    t_turn_start = time.time()

    decision = await route_request(
        content=user_content,
        images=images,
        files=files,
        use_kb=use_kb,
        agent_mode=agent_mode,
        requested_model=requested_model,
        strategy=strategy,
        enable_langgraph=enable_langgraph,
    )

    initial_model = decision["model_id"]
    final_model = initial_model
    orch = decision["orchestration"]

    yield {
        "type": "route_decision",
        "initial_model": initial_model,
        "model": final_model,
        "model_name": MODELS[final_model]["name"],
        "strategy": decision["strategy"],
        "intent": decision["intent"],
        "difficulty": decision["difficulty"],
        "orchestration": orch,
        "route_reason": decision["reason"],
        "router_cost": decision["router_cost"],
        "router_gpu_cost": decision["router_gpu_cost"],
    }

    # 第一轮执行
    ans_1 = ""
    steps_1: list[dict] = []
    reports_1: list[dict] = []
    sources_1: list[dict] = []
    verify_1: list[dict] = []
    usage_1: dict[str, Any] = {}

    async for ev in _run_topology(
        orchestration=orch,
        model_id=initial_model,
        user_content=user_content,
        history=history,
        features=decision["features"],
        images=images,
        files=files,
        use_kb=use_kb,
        thinking=thinking,
        top_k=top_k,
        temperature=temperature,
    ):
        et = ev["type"]
        if et == "content":
            ans_1 += ev["text"]
            yield ev
        elif et == "agent_step":
            if ev.get("phase") == "end":
                steps_1.append(ev)
            yield ev
        elif et == "report":
            reports_1.append(ev["report"])
            yield ev
        elif et == "sources":
            sources_1 = ev.get("sources") or []
            yield ev
        elif et == "verify":
            verify_1 = ev.get("items") or []
            # 若允许升级，先做门控判定再决定是否下发最终 verify
            if not decision["allow_escalation"]:
                yield ev
        elif et == "usage":
            usage_1 = ev
        else:
            yield ev

    escalated = False
    escalation_reason = ""
    usage_2: dict[str, Any] = {}

    if decision["allow_escalation"] and initial_model != LARGE_MODEL:
        passed_gate, gate_reason = check_quality_gate(
            answer=ans_1,
            agent_steps=steps_1,
            reports=reports_1,
            sources=sources_1,
            verify_items=verify_1,
            decision=decision,
        )
        if not passed_gate and await llm.health(LARGE_MODEL):
            escalated = True
            escalation_reason = gate_reason
            final_model = LARGE_MODEL
            # 升级后若包含工具/报表/图片需求，优先采用更稳健的 langgraph 或 react
            esc_orch = (
                "langgraph"
                if (enable_langgraph and agent_mode and (decision["features"]["wants_report"] or decision["features"]["wants_data"]))
                else ("react" if agent_mode and (orch != "direct_rag" or images or files) else orch)
            )
            orch = esc_orch
            yield {
                "type": "escalation",
                "from_model": initial_model,
                "from_model_name": MODELS[initial_model]["name"],
                "to_model": LARGE_MODEL,
                "to_model_name": MODELS[LARGE_MODEL]["name"],
                "orchestration": esc_orch,
                "reason": gate_reason,
            }

            async for ev2 in _run_topology(
                orchestration=esc_orch,
                model_id=LARGE_MODEL,
                user_content=user_content,
                history=history,
                features=decision["features"],
                images=images,
                files=files,
                use_kb=use_kb,
                thinking=thinking,
                top_k=top_k,
                temperature=temperature,
            ):
                if ev2["type"] == "usage":
                    usage_2 = ev2
                else:
                    yield ev2
        else:
            if verify_1:
                yield {"type": "verify", "items": verify_1}

    # 汇总全链路用量与双维度成本（含分类器 + 初试 + 升级重试）
    t_wall = round(time.time() - t_turn_start, 3)
    tot_pt = decision.get("router_tokens", 0) + usage_1.get("prompt_tokens", 0) + usage_2.get("prompt_tokens", 0)
    tot_ct = usage_1.get("completion_tokens", 0) + usage_2.get("completion_tokens", 0)
    tot_tok_cost = round(
        decision.get("router_cost", 0.0) + usage_1.get("token_cost", usage_1.get("cost", 0.0)) + usage_2.get("token_cost", usage_2.get("cost", 0.0)),
        6,
    )
    tot_gpu_cost = round(
        decision.get("router_gpu_cost", 0.0) + usage_1.get("gpu_cost", 0.0) + usage_2.get("gpu_cost", 0.0),
        6,
    )
    final_steps = usage_2.get("tool_steps", 0) if escalated else usage_1.get("tool_steps", 0)
    final_ttft = usage_1.get("ttft", t_wall)
    final_tps = usage_2.get("tokens_per_s") if escalated else usage_1.get("tokens_per_s")

    yield {
        "type": "usage",
        "prompt_tokens": tot_pt,
        "completion_tokens": tot_ct,
        "ttft": final_ttft,
        "total_time": t_wall,
        "tokens_per_s": final_tps,
        "cost": tot_tok_cost,
        "token_cost": tot_tok_cost,
        "gpu_cost": tot_gpu_cost,
        "router_cost": round(decision.get("router_cost", 0.0), 6),
        "tool_steps": final_steps,
        "strategy": decision["strategy"],
        "initial_model": initial_model,
        "final_model": final_model,
        "escalated": escalated,
        "escalation_reason": escalation_reason,
        "orchestration": orch,
        "difficulty": decision["difficulty"],
        "intent": decision["intent"],
    }
