"""双维度计费核算器：同时计算 API Token 等效成本与本地 GPU 时租折算成本。"""
import yaml

from ..settings import BACKEND_DIR, MODELS

with open(BACKEND_DIR / "config" / "pricing.yaml", encoding="utf-8") as _f:
    PRICING_CFG = yaml.safe_load(_f)

PRICING_MODELS: dict[str, dict] = PRICING_CFG.get("models", {})
PRICING_AUX: dict[str, dict] = PRICING_CFG.get("auxiliary", {})
HARDWARE_BASELINE: dict = PRICING_CFG.get("hardware_baseline", {})


def get_pricing_table() -> dict:
    return PRICING_CFG


def compute_billing(
    model_id: str,
    prompt_tokens: int,
    completion_tokens: int,
    elapsed_s: float,
    used_kb_retrieval: bool = False,
) -> dict:
    """计算单次模型执行的双维度成本（单位：人民币 元）。"""
    pm = PRICING_MODELS.get(model_id) or MODELS.get(model_id, {})
    p_in = float(pm.get("price_in", 0.0))
    p_out = float(pm.get("price_out", 0.0))
    gpu_rate = float(pm.get("gpu_cost_per_s", 0.0))

    token_cost = (prompt_tokens * p_in + completion_tokens * p_out) / 1e6
    gpu_cost = max(0.0, elapsed_s) * gpu_rate
    aux_cost = 0.0
    if used_kb_retrieval:
        aux_cost += float(PRICING_AUX.get("bge-m3", {}).get("cost_per_call", 0.00002))
        aux_cost += float(PRICING_AUX.get("bge-reranker-v2-m3", {}).get("cost_per_call", 0.00005))

    return {
        "token_cost": round(token_cost, 6),
        "gpu_cost": round(gpu_cost + aux_cost, 6),
        "aux_cost": round(aux_cost, 6),
        "cost": round(token_cost, 6),  # 与阶段一至阶段三统一的主成本口径（Token折算）
    }
