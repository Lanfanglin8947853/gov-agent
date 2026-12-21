"""阶段四多模型路由器：
支持 5 种可选策略（既供在线前端自由切换，也供离线对比实验严格评测）：
1. cascade（默认“自动路由”）：规则快筛 + 模糊边界小模型分类 + 质量门控失败升级（4B -> 32B）+ 复杂任务 LangGraph 编排
2. rule：零延迟纯规则与任务特征评分路由
3. llm_router：调用轻量模型（Qwen3-VL-4B）进行 JSON 意图与难度分类路由
4. always_large：全量路由至主力大模型（Qwen3-32B-AWQ）
5. always_small：全量路由至轻量视觉/文本模型（Qwen3-VL-4B）
"""
import json
import re
import time
from typing import Any

from .. import llm
from ..settings import DEFAULT_MODEL, MODELS, VISION_FALLBACK
from .pricing import compute_billing

LARGE_MODEL = DEFAULT_MODEL or "qwen3-32b"
SMALL_MODEL = VISION_FALLBACK or "qwen3-vl-4b"
FALLBACK_MODEL = "qwen3.5-27b"

STRATEGY_LABELS = {
    "cascade": "混合级联路由（规则+分类+失败升级+LangGraph）",
    "rule": "规则特征路由（零延迟任务分流）",
    "llm_router": "小模型分类器路由（4B 意图与难度判别）",
    "always_large": "固定主力大模型（全量 Qwen3-32B）",
    "always_small": "固定轻量小模型（全量 Qwen3-VL-4B）",
    "manual": "用户手动指定模型",
}

_RE_REPORT = re.compile(r"(专报|报表|可视化|图表|统计图|柱状图|折线图|饼图|研判报告|分析报告|出表)")
_RE_DATA = re.compile(
    r"(统计表|数据集|hotline_12345|admin_penalty|tobacco_retail|12345|热线工单|烟草专卖|"
    r"首违不罚|纠错率|办结率|满意率|罚没|SQL|沙箱|聚合|各部门|各区县|各街道|月度统计)"
)
_RE_CALC = re.compile(
    r"(计算|核算|多少万元|多少元|百分比|占比|倍率|倍数|加处罚款|赔偿金|定金|上限|"
    r"缩短了多少|提升了多少|差值|同比|环比|\d+(?:\.\d+)?\s*(?:万元|元|%))"
)
_RE_LAW = re.compile(
    r"(《[^》]+》|第[零〇一二两三四五六七八九十百千\d]+条|法律|法规|法条|条例|规定|法定|"
    r"行政处罚|行政许可|行政复议|民法典|劳动合同法|食品安全法|公司法|未成年人保护法|"
    r"几日内|多少个工作日|补正|听证|追责期限)"
)
_RE_EXACT_ART = re.compile(r"《[^》]{2,35}》\s*第[零〇一二两三四五六七八九十百千\d]+条")
_RE_MULTI_HOP = re.compile(r"(比较|区别|对比|分别说明|同时检索|哪些法定权利.*履行什么程序|既.*又)")

# 健康检查短期缓存（避免每次请求额外增加 HTTP 探测开销）
_HEALTH_CACHE: dict[str, tuple[float, bool]] = {}


async def _is_online(model_id: str) -> bool:
    now = time.time()
    cached = _HEALTH_CACHE.get(model_id)
    if cached and (now - cached[0]) < 8.0:
        return cached[1]
    ok = await llm.health(model_id)
    _HEALTH_CACHE[model_id] = (now, ok)
    return ok


def analyze_features(content: str, images: list[str], files: list[str], use_kb: bool) -> dict[str, Any]:
    """零延迟提取输入请求的模态、工具需求与复杂度特征。"""
    q = content.strip()
    has_image = len(images) > 0
    has_table = len(files) > 0
    wants_report = bool(_RE_REPORT.search(q))
    wants_data = has_table or bool(_RE_DATA.search(q))
    wants_calc = bool(_RE_CALC.search(q))
    wants_law = bool(_RE_LAW.search(q))
    is_exact_art = bool(_RE_EXACT_ART.search(q))
    is_multi_hop = bool(_RE_MULTI_HOP.search(q)) or q.count("？") + q.count("?") >= 2 or len(q) >= 115

    # 判定意图类别与难度等级
    if has_image and (wants_law or wants_report):
        intent = "cross_modal_law"
        difficulty = "hard"
    elif wants_report:
        intent = "gov_report"
        difficulty = "hard"
    elif wants_data:
        intent = "data_analysis"
        difficulty = "hard"
    elif has_image and wants_calc:
        intent = "vision_calc"
        difficulty = "medium"
    elif has_image:
        intent = "vision_ocr"
        difficulty = "easy"
    elif wants_calc and wants_law:
        intent = "calc_law"
        difficulty = "medium"
    elif wants_calc:
        intent = "math_calc"
        difficulty = "easy"
    else:
        intent = "law_qa" if use_kb else "general_qa"
        if is_exact_art and not is_multi_hop:
            difficulty = "easy"
        elif is_multi_hop and not is_exact_art:
            difficulty = "medium"
        else:
            difficulty = "easy"

    return {
        "has_image": has_image,
        "has_table": has_table,
        "wants_report": wants_report,
        "wants_data": wants_data,
        "wants_calc": wants_calc,
        "wants_law": wants_law,
        "is_exact_art": is_exact_art,
        "is_multi_hop": is_multi_hop,
        "length": len(q),
        "intent": intent,
        "difficulty": difficulty,
    }


async def classify_with_small_llm(content: str, has_image: bool, has_table: bool) -> dict[str, Any]:
    """使用轻量模型 Qwen3-VL-4B 执行快速意图与难度分类，并计量分类器本身的开销。"""
    prompt = (
        "你是政务智能体的请求路由分类器。请根据用户问题与附件情况判断任务类型与难度，只输出一行紧凑 JSON，格式严格为：\n"
        '{"intent":"law_qa|calc_law|data_analysis|gov_report|vision_ocr|cross_modal_law","difficulty":"easy|medium|hard"}\n'
        "判定标准：\n"
        "- 单纯询问某条法律规定、办事期限、单张证照常规文字提取 -> easy\n"
        "- 法条检索结合数学金额/比例计算、看统计图算数、多条款综合对比 -> medium\n"
        "- 统计数据库/Excel表格聚合分析、生成可视化研判专报/图表、多模态材料审核联动法规查询 -> hard\n\n"
        f"附件信息：has_image={has_image}, has_table={has_table}\n"
        f"用户问题：{content[:400]}"
    )
    t0 = time.perf_counter()
    raw = ""
    pt, ct = 0, 0
    try:
        async for ev in llm.stream_chat(
            SMALL_MODEL,
            [{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=70,
        ):
            if ev["type"] == "content":
                raw += ev["text"]
            elif ev["type"] == "usage":
                pt = ev.get("prompt_tokens", 0)
                ct = ev.get("completion_tokens", 0)
    except Exception as e:
        return {"ok": False, "error": str(e), "router_cost": 0.0, "router_gpu_cost": 0.0, "router_time": 0.0}

    dt = round(time.perf_counter() - t0, 3)
    bill = compute_billing(SMALL_MODEL, pt, ct, dt, used_kb_retrieval=False)
    m = re.search(r"\{.*\}", raw, re.S)
    parsed = {}
    if m:
        try:
            parsed = json.loads(m.group(0))
        except Exception:
            parsed = {}
    intent = parsed.get("intent") if parsed.get("intent") in (
        "law_qa", "calc_law", "data_analysis", "gov_report", "vision_ocr", "cross_modal_law"
    ) else "law_qa"
    diff = parsed.get("difficulty") if parsed.get("difficulty") in ("easy", "medium", "hard") else "medium"
    return {
        "ok": True,
        "intent": intent,
        "difficulty": diff,
        "prompt_tokens": pt,
        "completion_tokens": ct,
        "router_cost": bill["token_cost"],
        "router_gpu_cost": bill["gpu_cost"],
        "router_time": dt,
    }


def _choose_orchestration(
    intent: str,
    difficulty: str,
    agent_mode: bool,
    enable_langgraph: bool,
    feats: dict[str, Any],
) -> str:
    """根据任务类型选择最优执行拓扑：
    - direct_rag：纯文本法规/政务单轮检索问答（免去 8 工具 Schema Token 开销，响应最快、成本最低）
    - langgraph：存在严格先后数据依赖的复杂政务任务（先取证/查数/OCR -> 后计算/出专报 -> 终局合成核验）
    - react：常规单/双工具调用任务（法规+计算器、单图核验等）
    """
    if not agent_mode:
        return "direct_rag"
    if enable_langgraph and (
        intent in ("gov_report", "data_analysis", "cross_modal_law")
        or (difficulty == "hard" and (feats["wants_data"] or feats["wants_report"] or feats["has_image"]))
    ):
        return "langgraph"
    if (
        intent in ("law_qa", "general_qa")
        and not feats["has_image"]
        and not feats["has_table"]
        and not feats["wants_calc"]
        and not feats["wants_data"]
        and not feats["wants_report"]
    ):
        return "direct_rag"
    return "react"


async def route_request(
    content: str,
    images: list[str] | None = None,
    files: list[str] | None = None,
    use_kb: bool = True,
    agent_mode: bool = True,
    requested_model: str | None = "auto",
    strategy: str = "cascade",
    enable_langgraph: bool = True,
) -> dict[str, Any]:
    """统一路由决策入口，返回选定模型、编排引擎、路由原因、特征画像及分类器开销。"""
    images = images or []
    files = files or []
    feats = analyze_features(content, images, files, use_kb)
    router_cost = 0.0
    router_gpu_cost = 0.0
    router_tokens = 0

    # 1. 用户显式指定具体模型（非 auto）
    if requested_model and requested_model != "auto" and requested_model in MODELS:
        mid = requested_model
        eff_strategy = "manual"
        if not agent_mode and images and not MODELS[mid].get("vision"):
            mid = SMALL_MODEL
            reason = f"手动模式含图片，自动切换至视觉模型 {MODELS[mid]['name']}"
        else:
            reason = f"手动指定 {MODELS[mid]['name']}"
        orch = _choose_orchestration(feats["intent"], feats["difficulty"], agent_mode, enable_langgraph, feats)
        return {
            "model_id": mid,
            "strategy": eff_strategy,
            "intent": feats["intent"],
            "difficulty": feats["difficulty"],
            "orchestration": orch,
            "allow_escalation": False,
            "reason": reason,
            "features": feats,
            "router_cost": 0.0,
            "router_gpu_cost": 0.0,
            "router_tokens": 0,
        }

    # 2. 自动路由策略分支
    eff_strategy = strategy if strategy in STRATEGY_LABELS else "cascade"
    intent = feats["intent"]
    difficulty = feats["difficulty"]
    allow_escalation = False

    if eff_strategy == "always_large":
        mid = LARGE_MODEL
        orch = _choose_orchestration(intent, difficulty, agent_mode, enable_langgraph=False, feats=feats)
        if orch == "direct_rag" and agent_mode:
            # 基线对比时：纯文本单跳问答同样走统一策略便于公平度量
            pass
        reason = f"基线策略（全用主力 {MODELS[mid]['name']}）"

    elif eff_strategy == "always_small":
        mid = SMALL_MODEL
        orch = _choose_orchestration(intent, difficulty, agent_mode, enable_langgraph=False, feats=feats)
        reason = f"基线策略（全用轻量 {MODELS[mid]['name']}）"

    elif eff_strategy == "rule":
        if difficulty == "hard":
            mid = LARGE_MODEL
            reason = f"规则路由：识别为高复杂度任务[{intent}] → 分派主力 {MODELS[mid]['name']}"
        elif intent == "calc_law":
            # 法规+精确计算：规则路由优先分派给轻量 4B（A 类实测 4B 准确率 100% 且省 85% 成本）
            mid = SMALL_MODEL
            reason = f"规则路由：中等计算法规任务[{intent}] → 优先轻量 {MODELS[mid]['name']}"
        else:
            mid = SMALL_MODEL
            reason = f"规则路由：轻量任务[{intent}/{difficulty}] → 分派 {MODELS[mid]['name']} 节省算力"
        orch = _choose_orchestration(intent, difficulty, agent_mode, enable_langgraph=False, feats=feats)

    elif eff_strategy == "llm_router":
        cls_res = await classify_with_small_llm(content, feats["has_image"], feats["has_table"])
        router_cost = cls_res.get("router_cost", 0.0)
        router_gpu_cost = cls_res.get("router_gpu_cost", 0.0)
        router_tokens = cls_res.get("prompt_tokens", 0) + cls_res.get("completion_tokens", 0)
        if cls_res.get("ok"):
            intent = cls_res["intent"]
            difficulty = cls_res["difficulty"]
        # 若上传了表格文件，强制升级为 hard
        if feats["has_table"]:
            difficulty = "hard"
            intent = "gov_report" if feats["wants_report"] else "data_analysis"
        mid = LARGE_MODEL if difficulty == "hard" else SMALL_MODEL
        orch = _choose_orchestration(intent, difficulty, agent_mode, enable_langgraph=False, feats=feats)
        reason = f"4B分类器路由：判别为[{intent}/{difficulty}]（耗时{cls_res.get('router_time', 0)}s）→ {MODELS[mid]['name']}"

    else:
        # cascade：混合级联路由（规则快筛 + 模糊边界分类器 + 失败自动升级 + 复杂任务 LangGraph 状态图编排）
        allow_escalation = True
        # 对明确特征直接 0ms 快筛，仅对中等长度且无明显标签的模糊问题调用 4B 分类器
        is_ambiguous = (
            not feats["has_table"]
            and not feats["wants_report"]
            and not feats["wants_data"]
            and not feats["is_exact_art"]
            and not feats["has_image"]
            and 45 <= feats["length"] <= 140
            and feats["is_multi_hop"]
        )
        if is_ambiguous:
            cls_res = await classify_with_small_llm(content, False, False)
            router_cost = cls_res.get("router_cost", 0.0)
            router_gpu_cost = cls_res.get("router_gpu_cost", 0.0)
            router_tokens = cls_res.get("prompt_tokens", 0) + cls_res.get("completion_tokens", 0)
            if cls_res.get("ok"):
                difficulty = cls_res["difficulty"]

        if difficulty == "hard":
            mid = LARGE_MODEL
            allow_escalation = False
            orch = _choose_orchestration(intent, difficulty, agent_mode, enable_langgraph=enable_langgraph, feats=feats)
            orch_tag = "LangGraph状态图" if orch == "langgraph" else "Agent编排"
            reason = f"自动级联路由：复杂任务[{intent}] → 直派 {MODELS[mid]['name']}（{orch_tag}）"
        else:
            mid = SMALL_MODEL
            orch = _choose_orchestration(intent, difficulty, agent_mode, enable_langgraph=False, feats=feats)
            orch_tag = "快速RAG" if orch == "direct_rag" else "轻量Agent"
            reason = f"自动级联路由：[{intent}/{difficulty}] → 优选 {MODELS[mid]['name']}（{orch_tag} + 质量门控护航）"

    # 3. 硬件在线健康检查与故障自动降级（如 GPU1/2 被占用导致 32B 离线）
    if mid == LARGE_MODEL and not await _is_online(LARGE_MODEL):
        if await _is_online(FALLBACK_MODEL):
            mid = FALLBACK_MODEL
            reason += f" → 主力离线，自动降级至 {MODELS[mid]['name']}"
        elif await _is_online(SMALL_MODEL):
            mid = SMALL_MODEL
            reason += f" → 主力离线，自动降级至 {MODELS[mid]['name']}"
        allow_escalation = False

    return {
        "model_id": mid,
        "strategy": eff_strategy,
        "intent": intent,
        "difficulty": difficulty,
        "orchestration": orch,
        "allow_escalation": allow_escalation,
        "reason": reason,
        "features": feats,
        "router_cost": router_cost,
        "router_gpu_cost": router_gpu_cost,
        "router_tokens": router_tokens,
    }


def check_quality_gate(
    answer: str,
    agent_steps: list[dict],
    reports: list[dict],
    sources: list[dict],
    verify_items: list[dict],
    decision: dict[str, Any],
) -> tuple[bool, str]:
    """轻量模型输出后的质量门控检查：
    返回 (passed: bool, failure_reason: str)。若未通过则触发 4B -> 32B 失败自动升级。
    """
    txt = (answer or "").strip()
    feats = decision.get("features") or {}

    if len(txt) < 15:
        return False, "轻量模型输出过短或为空"

    # 1. 工具调用是否出现错误（如 SQL 语法错、沙箱报错、参数 JSON 解析失败）
    failed_steps = [s for s in agent_steps if s.get("ok") is False]
    if failed_steps:
        return False, f"轻量模型工具调用异常（{failed_steps[0].get('tool')}）"

    # 2. 用户明确要求生成专报/图表，但轻量模型漏调了 generate_gov_report
    if feats.get("wants_report") and not reports:
        return False, "轻量模型未完成专报图表生成"

    # 3. 法条引用核验发现疑似虚构条号（排除“不存在第X条”的正常拒答语境）
    is_refusal = any(w in txt for w in ("不存在", "没有第", "无第", "未收录", "无法确定"))
    bad_cites = [v for v in verify_items if v.get("status") == "not_found"]
    if bad_cites and not is_refusal:
        b0 = bad_cites[0]
        return False, f"法条核验拦截到疑似错引/虚构（《{b0.get('law')}》{b0.get('article')}）"

    # 4. 检索到了高相关度法条（rerank score >= 0.55），轻量模型却误判“无法确定”
    if (
        sources
        and float(sources[0].get("score", 0)) >= 0.55
        and any(w in txt for w in ("根据现有知识库无法确定", "知识库中未找到", "无法回答"))
    ):
        return False, "高置信度检索命中下轻量模型归纳失败"

    return True, "质量门控通过"
