"""阶段一模型服务测速脚本：实测 Qwen3-32B-AWQ、Qwen3-VL-4B（文本+看图）、bge-m3、bge-reranker。"""
import base64
import io
import json
import subprocess
import time
from pathlib import Path

import httpx

PROJECT = Path(__file__).resolve().parent.parent
OUT = PROJECT / "docs" / "STAGE1_BENCHMARK.json"
OUT.parent.mkdir(parents=True, exist_ok=True)


def make_test_png_b64() -> str:
    """生成一张极小但合法的 PNG（64x64 蓝底白块）用于视觉接口连通与延迟测试。"""
    import struct
    import zlib

    w, h = 64, 64
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            inside = 16 <= x < 48 and 16 <= y < 48
            raw.extend((255, 255, 255) if inside else (29, 78, 216))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )
    return base64.b64encode(png).decode()


def bench_chat(cli: httpx.Client, base_url: str, model: str, messages: list, extra: dict | None = None) -> dict:
    body = {
        "model": model,
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
        "temperature": 0.2,
        "max_tokens": 256,
        **(extra or {}),
    }
    t0 = time.perf_counter()
    first = None
    text = ""
    usage = {}
    with cli.stream("POST", f"{base_url}/chat/completions", json=body) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line.startswith("data:"):
                continue
            d = line[5:].strip()
            if d == "[DONE]":
                break
            obj = json.loads(d)
            if obj.get("usage"):
                usage = obj["usage"]
            for ch in obj.get("choices", []):
                delta = ch.get("delta") or {}
                piece = (delta.get("reasoning_content") or "") + (delta.get("content") or "")
                if piece:
                    first = first or time.perf_counter()
                    text += delta.get("content") or ""
    t1 = time.perf_counter()
    ct = usage.get("completion_tokens", 0)
    gen_dur = max(t1 - (first or t0), 1e-6)
    return {
        "ttft_s": round((first or t1) - t0, 3),
        "total_s": round(t1 - t0, 3),
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "completion_tokens": ct,
        "tokens_per_s": round(ct / gen_dur, 1),
        "sample_answer": text.strip()[:160],
    }


def gpu_snapshot() -> list[dict]:
    out = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=index,name,memory.used,memory.total,utilization.gpu", "--format=csv,noheader,nounits"],
        text=True,
    )
    rows = []
    for ln in out.strip().splitlines():
        idx, name, used, total, util = [x.strip() for x in ln.split(",")]
        rows.append({"gpu": int(idx), "name": name, "used_mib": int(used), "total_mib": int(total), "util_pct": int(util)})
    return rows


def main():
    prompt = [{"role": "user", "content": "请简要说明行政处罚设定与实施的基本原则（分3点概括，150字以内）。"}]
    results = {"tested_at": time.strftime("%Y-%m-%d %H:%M:%S"), "gpus": gpu_snapshot(), "benchmarks": {}}
    with httpx.Client(timeout=180, trust_env=False) as cli:
        # 预热 + 正式测速 Qwen3-32B-AWQ（关闭思考与开启思考各测一次）
        print("测试 Qwen3-32B-AWQ (non-thinking)...")
        bench_chat(cli, "http://127.0.0.1:8010/v1", "qwen3-32b", prompt,
                   {"chat_template_kwargs": {"enable_thinking": False}, "max_tokens": 32})
        results["benchmarks"]["qwen3-32b_fast"] = bench_chat(
            cli, "http://127.0.0.1:8010/v1", "qwen3-32b", prompt,
            {"chat_template_kwargs": {"enable_thinking": False}},
        )

        print("测试 Qwen3-32B-AWQ (thinking)...")
        results["benchmarks"]["qwen3-32b_thinking"] = bench_chat(
            cli, "http://127.0.0.1:8010/v1", "qwen3-32b", prompt,
            {"chat_template_kwargs": {"enable_thinking": True}, "max_tokens": 512},
        )

        print("测试 Qwen3-VL-4B (文本)...")
        bench_chat(cli, "http://127.0.0.1:8011/v1", "qwen3-vl-4b", prompt, {"max_tokens": 32})
        results["benchmarks"]["qwen3-vl-4b_text"] = bench_chat(
            cli, "http://127.0.0.1:8011/v1", "qwen3-vl-4b", prompt
        )

        print("测试 Qwen3-VL-4B (多模态看图)...")
        b64 = make_test_png_b64()
        mm_prompt = [{
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                {"type": "text", "text": "这张图片里有什么颜色和形状？一句话回答。"},
            ],
        }]
        results["benchmarks"]["qwen3-vl-4b_vision"] = bench_chat(
            cli, "http://127.0.0.1:8011/v1", "qwen3-vl-4b", mm_prompt, {"max_tokens": 128}
        )

        print("测试 bge-m3 向量化 (64 条并发批)...")
        t0 = time.perf_counter()
        texts = [f"中华人民共和国行政处罚法第{i}条测试文本" for i in range(1, 65)]
        r = cli.post("http://127.0.0.1:8012/v1/embeddings", json={"model": "bge-m3", "input": texts})
        r.raise_for_status()
        dt = time.perf_counter() - t0
        dim = len(r.json()["data"][0]["embedding"])
        results["benchmarks"]["bge-m3_batch64"] = {
            "latency_s": round(dt, 3),
            "items_per_s": round(64 / dt, 1),
            "dim": dim,
        }

        print("测试 bge-reranker 重排序 (30 条候选)...")
        t0 = time.perf_counter()
        cands = [f"第{i}条 违法行为在二年内未被发现的，不再给予行政处罚。" for i in range(1, 31)]
        r = cli.post("http://127.0.0.1:8013/rerank",
                     json={"model": "bge-reranker", "query": "行政处罚的追责期限是多久", "documents": cands})
        r.raise_for_status()
        dt = time.perf_counter() - t0
        results["benchmarks"]["bge-reranker_top30"] = {"latency_s": round(dt, 3)}

    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
