"""阶段三 Agent 工具与安全沙箱单元测试 + Web 接口端到端冒烟验证。

用法:
    PYTHONPATH=. .venv/bin/python scripts/test_stage3_tools.py
"""
import asyncio
import json
from pathlib import Path

import httpx
import pandas as pd

from backend.settings import ADMIN_PASSWORD, ADMIN_USER, RUNTIME_DIR, UPLOAD_DIR
from backend.tools.registry import execute_tool


async def run_unit_tests():
    ctx = {"sources": [], "reports": [], "files": [], "images": [], "extra_usage": []}
    results = []

    def check(name: str, cond: bool, detail: str = ""):
        status = "PASS" if cond else "FAIL"
        print(f"[{status}] {name}" + (f" -> {detail}" if detail else ""))
        results.append({"test": name, "passed": cond, "detail": detail})
        if not cond:
            raise AssertionError(f"测试未通过: {name} ({detail})")

    # 1. 安全计算器
    r1 = await execute_tool("calculator", json.dumps({"expression": "round((1420+1180+960)/5500*100, 2)"}), ctx)
    check("calculator_normal", r1["ok"] and r1["result"]["result"] == 64.73, str(r1["result"]))

    r1_pct = await execute_tool("calculator", json.dumps({"expression": "12500 * 3% * 18"}), ctx)
    check("calculator_percent", r1_pct["ok"] and r1_pct["result"]["result"] == 6750.0, str(r1_pct["result"]))

    r1_evil = await execute_tool("calculator", json.dumps({"expression": "__import__('os').system('id')"}), ctx)
    check("calculator_block_injection", not r1_evil["ok"], str(r1_evil["result"]))

    # 2. Python 沙箱正常分析与安全拦截
    r2 = await execute_tool(
        "python_analysis",
        json.dumps({"code": "df = load_dataset('tobacco_retail_gov')\nprint(int(df['new_permits'].sum()), int(df['illegal_cases'].sum()))"}),
        ctx,
    )
    check("sandbox_load_dataset", r2["ok"] and "1100 398" in r2["result"]["stdout"], r2["result"].get("stdout", ""))

    for bad_label, bad_code in [
        ("sandbox_block_os", "import os\nprint(os.getcwd())"),
        ("sandbox_block_subprocess", "import subprocess\nprint(1)"),
        ("sandbox_block_open", "f = open('/etc/passwd')\nprint(f.read())"),
        ("sandbox_block_dunder", "print((1).__class__.__bases__)"),
    ]:
        rb = await execute_tool("python_analysis", json.dumps({"code": bad_code}), ctx)
        check(bad_label, not rb["ok"], rb["result"].get("error", ""))

    # 3. 只读 SQL 正常查询与写操作拦截
    r3 = await execute_tool(
        "query_gov_data",
        json.dumps({"sql": "SELECT COUNT(*) AS n, SUM(tickets) AS total FROM hotline_12345"}),
        ctx,
    )
    check("sql_readonly_select", r3["ok"] and r3["result"]["rows"][0][0] == 432, str(r3["result"]))

    r3_drop = await execute_tool("query_gov_data", json.dumps({"sql": "DROP TABLE hotline_12345"}), ctx)
    check("sql_block_write", not r3_drop["ok"], r3_drop["result"].get("error", ""))

    # 4. 法规检索与条号精确核验
    r4 = await execute_tool("search_laws", json.dumps({"query": "《行政许可法》第三十二条", "top_k": 3}), ctx)
    check("search_laws_exact", r4["ok"] and len(r4["result"]["items"]) == 1, r4["summary"])

    r4_miss = await execute_tool(
        "verify_citation",
        json.dumps({"law_name": "行政处罚法", "article": "第120条"}),
        ctx,
    )
    check("verify_citation_not_found", r4_miss["ok"] and r4_miss["result"]["status"] == "not_found", r4_miss["summary"])

    # 5. 专报多格式导出（ECharts + HTML + Excel + Word）
    r5 = await execute_tool(
        "generate_gov_report",
        json.dumps({
            "title": "单元测试政务专报",
            "subtitle": "2026年测试数据",
            "kpis": [{"label": "总办件", "value": "1,100 件", "note": "全年汇总"}],
            "chart_type": "bar",
            "categories": ["一季度", "二季度"],
            "series": [{"name": "办件量", "type": "bar", "data": [252, 274]}],
            "table_columns": ["季度", "办件量"],
            "table_rows": [["一季度", 252], ["二季度", 274]],
            "findings": ["二季度办件稳步增长。"],
            "recommendations": ["持续优化网办流程。"],
        }),
        ctx,
    )
    rid = r5["result"].get("report_id", "")
    rdir = RUNTIME_DIR / "reports" / rid
    files_ok = (
        (rdir / "report.html").exists()
        and (rdir / f"{rid}.xlsx").exists()
        and (rdir / f"{rid}.docx").exists()
        and (rdir / "report.json").exists()
    )
    check("generate_gov_report_artifacts", r5["ok"] and files_ok, f"report_id={rid}")

    # 6. 多模态材料视觉识别
    r6 = await execute_tool(
        "inspect_material_image",
        json.dumps({"image_id": "sample_food_permit", "check_focus": "提取经营者名称及所有缺失或过期项"}),
        ctx,
    )
    ext_txt = r6["result"].get("extracted_result", "")
    check(
        "vision_inspect_sample",
        r6["ok"] and ("客都风味" in ext_txt) and ("未填写" in ext_txt or "空白" in ext_txt),
        ext_txt[:90].replace("\n", " "),
    )

    # 7. Web HTTP 接口联调测试（登录 -> presets -> 上传自定义 Excel -> 下载专报 HTML/Excel/Word）
    async with httpx.AsyncClient(base_url="http://127.0.0.1:8090", timeout=60, trust_env=False) as client:
        login_r = await client.post("/api/auth/login", json={"username": ADMIN_USER, "password": ADMIN_PASSWORD})
        check("http_login", login_r.status_code == 200, f"status={login_r.status_code}")
        token = login_r.json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        pre_r = await client.get("/api/stage3/presets", headers=headers)
        pre_j = pre_r.json()
        check(
            "http_stage3_presets",
            pre_r.status_code == 200 and len(pre_j["datasets"]) == 3 and len(pre_j["samples"]) == 3,
            f"datasets={len(pre_j['datasets'])}, samples={len(pre_j['samples'])}",
        )

        # 测试上传一份 Excel 表格
        tmp_xlsx = UPLOAD_DIR / "_tmp_unit_test.xlsx"
        pd.DataFrame([{"street": "江南街道", "cases": 320}, {"street": "梅江街道", "cases": 410}]).to_excel(tmp_xlsx, index=False)
        with tmp_xlsx.open("rb") as f:
            up_r = await client.post(
                "/api/files",
                headers=headers,
                files={"file": ("street_cases.xlsx", f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
        tmp_xlsx.unlink(missing_ok=True)
        up_j = up_r.json()
        check("http_upload_excel", up_r.status_code == 200 and up_j.get("kind") == "table", str(up_j))

        # 验证生成的专报三个下载/浏览端点 + 离线 ECharts 静态资源
        for ep, expected_ct in [
            (f"/api/reports/{rid}/view", "text/html"),
            (f"/api/reports/{rid}/excel", "spreadsheetml"),
            (f"/api/reports/{rid}/word", "wordprocessingml"),
            ("/assets-echarts.js", "javascript"),
        ]:
            resp = await client.get(ep)
            check(f"http_get_{ep.rsplit('/', 1)[-1]}", resp.status_code == 200 and len(resp.content) > 500, f"bytes={len(resp.content)}")

    print(f"\n全部 {len(results)} 项阶段三工具、沙箱安全与 HTTP 联调测试 100% 通过！")


if __name__ == "__main__":
    asyncio.run(run_unit_tests())
