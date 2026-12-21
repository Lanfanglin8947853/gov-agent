"""阶段四（M4）多模型路由、双维计费、失败升级门控与 LangGraph 状态图单元测试。

用法：
    PYTHONPATH=. .venv/bin/python scripts/test_stage4_routing.py
"""
import asyncio
import json

import httpx

from backend.agent.workflow import HAS_LANGGRAPH
from backend.router.pricing import compute_billing, get_pricing_table
from backend.router.router import check_quality_gate, route_request
from backend.settings import ADMIN_PASSWORD, ADMIN_USER


async def main():
    passed_cnt = 0

    def check(name: str, cond: bool, detail: str = ""):
        nonlocal passed_cnt
        print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" -> {detail}" if detail else ""))
        if not cond:
            raise AssertionError(f"测试未通过: {name} ({detail})")
        passed_cnt += 1

    # 1. LangGraph 引擎可用性
    check("langgraph_installed", HAS_LANGGRAPH, f"HAS_LANGGRAPH={HAS_LANGGRAPH}")

    # 2. 双维度计费模型验证
    ptbl = get_pricing_table()
    check("pricing_yaml_loaded", "qwen3-32b" in ptbl["models"] and "qwen3-vl-4b" in ptbl["models"])
    b32 = compute_billing("qwen3-32b", 10000, 1000, 10.0, used_kb_retrieval=True)
    b4 = compute_billing("qwen3-vl-4b", 10000, 1000, 10.0, used_kb_retrieval=True)
    check(
        "dual_billing_ratio",
        b32["token_cost"] > b4["token_cost"] * 6 and b32["gpu_cost"] > b4["gpu_cost"] * 2,
        f"32B={b32}, 4B={b4}",
    )

    # 3. 路由分流决策验证（简单法规 -> 4B direct_rag；复杂专报 -> 32B langgraph；上传表格 -> 32B langgraph）
    d_easy = await route_request("《行政处罚法》第三十六条怎么规定的？", [], [], True, True, "auto", "cascade", True)
    check("route_easy_to_4b_direct", d_easy["model_id"] == "qwen3-vl-4b" and d_easy["orchestration"] == "direct_rag", d_easy["reason"])

    d_hard = await route_request("请分析烟草专卖统计表 tobacco_retail_gov 并生成月度趋势研判专报。", [], [], True, True, "auto", "cascade", True)
    check("route_report_to_32b_langgraph", d_hard["model_id"] == "qwen3-32b" and d_hard["orchestration"] == "langgraph", d_hard["reason"])

    d_excel = await route_request("请帮我分析这份上传表格的数据", [], ["fake_xlsx_id"], True, True, "auto", "cascade", True)
    check("route_excel_to_32b_langgraph", d_excel["model_id"] == "qwen3-32b" and d_excel["orchestration"] == "langgraph", d_excel["reason"])

    d_cls = await route_request("请统计12345热线工单各区县满意率并生成督办专报", [], [], True, True, "auto", "llm_router", False)
    check("route_4b_classifier_live", d_cls["model_id"] == "qwen3-32b" and d_cls["router_cost"] > 0, d_cls["reason"])

    # 4. 质量门控失败升级判定验证（工具报错、漏生专报、疑似虚构条号均必须触发升级）
    ok1, r1 = check_quality_gate("回答内容足够长但是工具失败了。", [{"tool": "query_gov_data", "ok": False}], [], [], [], d_easy)
    check("gate_catch_tool_error", not ok1 and "工具调用异常" in r1, r1)

    ok2, r2 = check_quality_gate("这是文字总结但是忘记生成报表文件。", [], [], [], [], d_hard)
    check("gate_catch_missing_report", not ok2 and "未完成专报" in r2, r2)

    ok3, r3 = check_quality_gate("依据《行政处罚法》第120条应当罚款五倍。", [], [], [], [{"law": "行政处罚法", "article": "第120条", "status": "not_found"}], d_easy)
    check("gate_catch_hallucination", not ok3 and "疑似错引" in r3, r3)

    ok4, r4 = check_quality_gate("根据《中华人民共和国行政处罚法》第三十六条，追责期限为二年 [1]。", [], [], [{"score": 0.9}], [{"law": "中华人民共和国行政处罚法", "article": "第三十六条", "status": "verified"}], d_easy)
    check("gate_pass_valid", ok4, r4)

    # 5. Web HTTP 路由与计费看板接口联调（含一次真实自动路由 SSE 请求落库审计）
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8090", timeout=60, trust_env=False) as client:
        tok = (await client.post("/api/auth/login", json={"username": ADMIN_USER, "password": ADMIN_PASSWORD})).json()["token"]
        hdr = {"Authorization": f"Bearer {tok}"}

        cfg = (await client.get("/api/config")).json()
        check("http_config_auto_default", cfg.get("default_model") == "auto" and cfg.get("default_strategy") == "cascade", str(cfg.get("default_model")))

        ev = (await client.get("/api/router/eval", headers=hdr)).json()
        check("http_router_eval_ready", ev.get("ready") is True and len(ev.get("strategies", [])) == 5)

        pr = (await client.get("/api/router/pricing", headers=hdr)).json()
        check("http_router_pricing", "hardware_baseline" in pr and "qwen3-32b" in pr.get("models", {}))

        # 触发一次真实的自动路由在线对话并校验 call_logs 记录写入
        seen_meta = None
        seen_done = False
        async with client.stream(
            "POST",
            "/api/chat/completions",
            headers=hdr,
            json={"model": "auto", "route_strategy": "cascade", "use_langgraph": True, "content": "《行政处罚法》第三十六条追责期限是多少年？", "use_kb": True, "agent_mode": True},
        ) as resp:
            check("http_sse_auto_route_200", resp.status_code == 200)
            async for line in resp.aiter_lines():
                if line.startswith("data:"):
                    obj = json.loads(line[5:].strip())
                    if obj.get("type") == "meta":
                        seen_meta = obj
                    elif obj.get("type") == "done":
                        seen_done = True
        check("http_sse_routed_to_4b", seen_done and seen_meta and seen_meta.get("model") == "qwen3-vl-4b", str(seen_meta))

        st = (await client.get("/api/router/stats", headers=hdr)).json()
        check("http_router_stats_logged", st["summary"]["total"] > 0 and len(st["recent"]) > 0, f"total={st['summary']['total']}")

    print(f"\n全部 {passed_cnt} 项阶段四路由、双维计费、失败升级门控与在线接口测试 100% 通过！")


if __name__ == "__main__":
    asyncio.run(main())
