"""并发性能压测：实测 Qwen3-32B-AWQ 与 Qwen3-VL-4B 在并发度 1 / 2 / 4 / 8 下的 TTFT、P95 延迟与系统总吞吐。

用法:
    PYTHONPATH=. .venv/bin/python -m eval.bench_concurrency
输出:
    docs/STAGE2_CONCURRENCY.json
"""
import asyncio
import json
import time
from pathlib import Path

from backend import llm

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/STAGE2_CONCURRENCY.json"

PROMPTS = [
    "行政机关在作出行政处罚决定之前，应当告知当事人哪些事项？请简要分点说明（120字以内）。",
    "申请政府信息公开时，行政机关不能当场答复的，法定答复期限是多少？延期有什么规定？（120字以内）",
    "用人单位自用工之日起超过一个月不满一年未与劳动者订立书面劳动合同的，应当承担什么责任？（120字以内）",
    "设定和实施行政许可应当遵循哪些基本原则？请分3点概括（120字以内）。",
    "哪些行政处罚案件当事人有权要求举行听证？请简要列举（120字以内）。",
    "工伤职工停工留薪期一般不超过多长时间？工资福利待遇如何发放？（120字以内）",
    "不动产登记机构自受理登记申请之日起，一般应当在多少个工作日内办结？（120字以内）",
    "政府采购采用公开招标方式的，自招标文件开始发出之日起至投标人提交投标文件截止之日止不得少于多少日？（120字以内）",
]


def pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((len(s) - 1) * p))))
    return round(s[idx], 3)


async def one_req(model_id: str, q: str) -> dict:
    t0 = time.perf_counter()
    ttft = None
    ct = 0
    async for ev in llm.stream_chat(
        model_id,
        [{"role": "user", "content": q}],
        temperature=0.0,
        max_tokens=200,
        enable_thinking=False,
    ):
        if ev["type"] == "content" and ttft is None:
            ttft = time.perf_counter() - t0
        elif ev["type"] == "usage":
            ct = ev.get("completion_tokens", 0)
            ttft = ttft if ttft is not None else ev.get("ttft", 0)
    total = time.perf_counter() - t0
    return {"ttft": ttft or total, "total": total, "tokens": ct}


async def bench_level(model_id: str, conc: int, total_reqs: int = 8) -> dict:
    sem = asyncio.Semaphore(conc)

    async def worker(i: int):
        async with sem:
            return await one_req(model_id, PROMPTS[i % len(PROMPTS)])

    t_start = time.perf_counter()
    rows = await asyncio.gather(*(worker(i) for i in range(total_reqs)))
    wall = time.perf_counter() - t_start
    ttfts = [r["ttft"] for r in rows]
    totals = [r["total"] for r in rows]
    sum_toks = sum(r["tokens"] for r in rows)
    return {
        "concurrency": conc,
        "requests": total_reqs,
        "avg_ttft_s": round(sum(ttfts) / len(ttfts), 3),
        "p95_ttft_s": pct(ttfts, 0.95),
        "avg_latency_s": round(sum(totals) / len(totals), 3),
        "p95_latency_s": pct(totals, 0.95),
        "total_tokens": sum_toks,
        "wall_time_s": round(wall, 3),
        "system_tokens_per_s": round(sum_toks / max(wall, 1e-6), 1),
    }


async def main():
    report = {"tested_at": time.strftime("%Y-%m-%d %H:%M:%S"), "models": {}}
    for mid in ("qwen3-32b", "qwen3-vl-4b"):
        print(f"=== 压测模型 {mid} ===", flush=True)
        await one_req(mid, "你好")  # 预热
        levels = []
        for c in (1, 2, 4, 8):
            res = await bench_level(mid, conc=c, total_reqs=max(8, c))
            print(" ", res, flush=True)
            levels.append(res)
        report["models"][mid] = levels
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"压测完成 -> {OUT}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
