"""OpenAI 兼容模型客户端：流式输出、思考内容分离、用量统计、健康检查。"""
import json
import os
import time
from typing import AsyncIterator

import httpx

from .settings import MODELS

_client = httpx.AsyncClient(timeout=httpx.Timeout(600, connect=5), trust_env=False)


def _headers(m: dict) -> dict:
    h = {"Content-Type": "application/json"}
    key_env = m.get("api_key_env")
    if key_env and os.environ.get(key_env):
        h["Authorization"] = f"Bearer {os.environ[key_env]}"
    return h


def calc_cost(m: dict, prompt_tokens: int, completion_tokens: int) -> float:
    return (prompt_tokens * m.get("price_in", 0) + completion_tokens * m.get("price_out", 0)) / 1e6


async def health(model_id: str) -> bool:
    m = MODELS[model_id]
    if m.get("api_key_env") and not os.environ.get(m["api_key_env"]):
        return False
    try:
        r = await _client.get(f"{m['base_url']}/models", headers=_headers(m), timeout=2)
        return r.status_code == 200
    except Exception:
        return False


async def stream_chat(model_id: str, messages: list, temperature: float = 0.3,
                      max_tokens: int = 4096, enable_thinking: bool | None = None,
                      tools: list | None = None) -> AsyncIterator[dict]:
    """逐块产出事件：{"type": "reasoning"|"content"|"usage"|"tool_calls", ...}"""
    m = MODELS[model_id]
    body = {
        "model": m["model"],
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if tools:
        body["tools"] = tools
    if m.get("thinking") and enable_thinking is not None and "11500" not in m["base_url"]:
        # vLLM 上的 Qwen3：通过 chat_template_kwargs 开关思考模式
        body["chat_template_kwargs"] = {"enable_thinking": enable_thinking}
    t0 = time.time()
    first = None
    usage = None
    tool_calls: dict[int, dict] = {}
    async with _client.stream("POST", f"{m['base_url']}/chat/completions",
                              headers=_headers(m), json=body) as r:
        if r.status_code != 200:
            text = (await r.aread()).decode(errors="ignore")
            raise RuntimeError(f"模型服务返回 {r.status_code}: {text[:300]}")
        async for line in r.aiter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            chunk = json.loads(data)
            if chunk.get("usage"):
                usage = chunk["usage"]
            for ch in chunk.get("choices", []):
                delta = ch.get("delta") or {}
                rc = delta.get("reasoning_content") or delta.get("reasoning")
                if rc:
                    first = first or time.time()
                    yield {"type": "reasoning", "text": rc}
                if delta.get("content"):
                    first = first or time.time()
                    yield {"type": "content", "text": delta["content"]}
                for tc in delta.get("tool_calls") or []:
                    slot = tool_calls.setdefault(tc.get("index", 0), {"id": "", "name": "", "arguments": ""})
                    slot["id"] = tc.get("id") or slot["id"]
                    fn = tc.get("function") or {}
                    slot["name"] += fn.get("name") or ""
                    slot["arguments"] += fn.get("arguments") or ""
    if tool_calls:
        yield {"type": "tool_calls", "calls": list(tool_calls.values())}
    t1 = time.time()
    pt = (usage or {}).get("prompt_tokens", 0)
    ct = (usage or {}).get("completion_tokens", 0)
    yield {
        "type": "usage",
        "prompt_tokens": pt,
        "completion_tokens": ct,
        "ttft": round((first or t1) - t0, 3),
        "total_time": round(t1 - t0, 3),
        "tokens_per_s": round(ct / (t1 - first), 1) if first and (t1 - first) >= 0.2 else None,
        "cost": round(calc_cost(m, pt, ct), 6),
    }


async def embed(texts: list[str], base_url: str, model: str) -> list[list[float]]:
    r = await _client.post(f"{base_url}/embeddings", json={"model": model, "input": texts}, timeout=120)
    r.raise_for_status()
    data = sorted(r.json()["data"], key=lambda d: d["index"])
    return [d["embedding"] for d in data]


async def rerank(query: str, docs: list[str], base_url: str, model: str) -> list[float]:
    r = await _client.post(f"{base_url}/rerank", json={"model": model, "query": query, "documents": docs},
                           timeout=60)
    r.raise_for_status()
    scores = [0.0] * len(docs)
    for item in r.json()["results"]:
        scores[item["index"]] = item["relevance_score"]
    return scores
