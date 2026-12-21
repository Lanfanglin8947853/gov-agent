# 阶段三（M3）政务智能体工具集接口规范与安全沙箱说明

> 对应模块：`backend/tools/`（`registry.py`、`sandbox.py`、`gov_data.py`、`report_gen.py`、`vision_tool.py`）与 `backend/agent/runner.py`
> 单元测试脚本：`PYTHONPATH=. .venv/bin/python scripts/test_stage3_tools.py`

---

## 一、架构与编排机制概览

在阶段三中，系统从单轮“检索—生成（RAG）”升级为具备多步自主规划、错误自纠正与多模型协同能力的**政务智能体（GovAgent）**：

1. **多步 ReAct / Tool-Calling 循环（`MAX_AGENT_STEPS = 8`）**：
   - 主控模型（默认 `Qwen3-32B-AWQ`，vLLM `--enable-auto-tool-choice --tool-call-parser hermes`）按需发起 1 至多轮工具调用。
   - 当某一步 SQL 字段名或 Python 表达式报错时，执行器将结构化错误信息回填至 `tool` 消息，模型可在下一轮调用 `list_gov_datasets` 自检表结构并自动重试修正。
   - 若达到最大步数限制（8 步），编排器自动追加一轮无工具收敛调用（`tools=None`），保证前端始终获得完整研判结论。
2. **主从多模型跨模态协同**：
   - 即使主控选择纯文本推理更强的 `Qwen3-32B-AWQ`，在遇到政务申请表、证照扫描件或统计图截图时，主控模型可通过 `inspect_material_image` 工具自动调度 GPU 0 上的 `Qwen3-VL-4B` 完成视觉 OCR 与缺陷提取，再由 `Qwen3-32B-AWQ` 联动 `search_laws`、`calculator` 或 `generate_gov_report` 完成法规溯源与综合研判；子模型的 Token 消耗与折算费用自动并入总账。
3. **实时 SSE 事件协议扩展**：
   - 新增 `agent_step`（`phase: "start" | "end"`，含步骤序号、工具名、调用参数、耗时、单行摘要与输出预览）与 `report`（含 ECharts 配置与多格式导出链接），所有元数据持久化于 SQLite `messages.meta`，刷新或切换历史会话可完整复原图表与步骤轨迹。

---

## 二、8 项注册工具接口清单

| 序号 | 工具函数名 | 中文标签 | 输入参数（JSON Schema） | 输出结构摘要 | 核心用途 |
|---|---|---|---|---|---|
| 1 | `search_laws` | 检索法律法规知识库 | `query: str`（必填）, `top_k: int = 5`（1~10） | `{ok, mode, items: [{citation, law, article, location, version_date, text}]}`；虚构条号返回 `mode="exact_miss"` 及该法总条数 | 条号直查与 BM25+向量+RRF+重排混合检索，自动分配连续 `[1]..[N]` 引用编号 |
| 2 | `verify_citation` | 精确核验法条原文 | `law_name: str`, `article: str` | `{ok, status: "exists"\|"not_found"\|"unknown_law", citation_index, text, total_articles}` | 按法律名+条号逐字核查条文是否存在，拦截错引或虚构条号 |
| 3 | `calculator` | 安全数学精确计算 | `expression: str`（支持四则运算、幂运算、`%` 百分号、`round/abs/min/max/sum/sqrt`） | `{ok, expression, normalized, result}` | 纯 AST 节点求值，精确核算罚款倍数区间、加处罚款、定金上限、占比与增幅 |
| 4 | `list_gov_datasets` | 探查可用政务数据集与上传表格 | 无必填参数 | `{ok, builtin_datasets: [...], uploaded_tables: [{file_id, original_name, rows, columns, sample_rows}]}` | 查看内置政务库与当前会话用户上传的 `.xlsx`/`.csv` 文件结构 |
| 5 | `query_gov_data` | SQL 查询政务统计数据库 | `sql: str`（仅允许 `SELECT` / `WITH`） | `{ok, columns, row_count, truncated, rows}` | 对内置 SQLite 政务统计库（`?mode=ro` 硬件只读）执行分组聚合与排序查询 |
| 6 | `python_analysis` | Python 沙箱统计分析 | `code: str`（预置 `pd`, `np`, `load_dataset(name)`, `query_sql(sql)`） | `{ok, stdout, time, error?}` | 受限子进程执行复杂交叉统计、比率计算及用户上传 Excel/CSV 深度分析 |
| 7 | `generate_gov_report` | 生成政务研判图表与多格式专报 | `title`, `subtitle`, `kpis`, `chart_type`（`bar`\|`line`\|`pie`\|`mixed`）, `chart_title`, `categories`, `series`, `table_columns`, `table_rows`, `findings`, `recommendations` | `{ok, report_id, title, view_url, excel_url, word_url}`（并通过 SSE 推送完整 `echarts_option`） | 一次调用同步生成：① 聊天内嵌交互式 ECharts 卡片；② 独立政务专报网页（支持打印 PDF）；③ Excel 报表（`.xlsx`）；④ Word 专报（`.docx`） |
| 8 | `inspect_material_image` | 多模态政务材料视觉识别与初审 | `image_id: str`（上传图片 ID 或内置样例 ID）, `check_focus: str` | `{ok, image_id, vision_model, extracted_result}` | 调用本地 `Qwen3-VL-4B` 对申请表、营业执照、统计图截图进行 OCR 字段抽取与漏填/过期/未签章核查 |

---

## 三、内置政务资源与 Web 导出端点

### 1. 内置 S3 政务统计数据集（`data/gov_datasets/`）
- `tobacco_retail_gov`（12 行 × 9 列）：**2026 年度烟草专卖零售许可与市场监管月度统计**（对标梅州烟草政务报表场景，含新办/延续许可、中小学周边禁入驳回、巡查户次、查处案件、罚没金额、审批用时、网办率）。
- `hotline_12345`（432 行 × 7 列）：**2026 年度 12345 政务便民热线工单统计**（12 个月 × 6 个区县 × 6 大类诉求，含受理量、按期办结数、满意数、平均办结时长）。
- `admin_penalty_2026`（8 行 × 8 列）：**2026 年度各部门行政执法与行政处罚监督统计**（8 个执法部门的检查次数、处罚数、首违不罚数、听证数、罚没金额、行政复议与纠错件数）。

### 2. 内置 S4 多模态政务核验样例（`data/gov_samples/`）
- `sample_food_permit`（`food_permit_application.png`）：《食品经营许可证》新办申请表扫描件（预置联系电话未填、健康证 2025-11-30 过期、申请人未签章 3 处合规隐患）。
- `sample_biz_license`（`business_license_sample.png`）：企业《营业执照》副本核验件（预置营业期限至 2026-05-17 已届满隐患）。
- `sample_hotline_chart`（`hotline_chart_snapshot.png`）：12345 热线季度六大诉求类别柱状统计图截图。

### 3. 新增后端 HTTP 接口
- `POST /api/files`：支持上传图片（`.png/.jpg/.webp/.bmp/.gif`）与数据表格（`.xlsx/.xls/.csv`，最大 15 MB）。
- `GET /api/stage3/presets`：返回内置数据集与多模态样例清单。
- `GET /api/datasets/{table_name}/excel`：下载内置数据集源 Excel 文件。
- `GET /api/reports/{rid}/view`：打开独立政务研判专报 HTML 页面（引用本地离线 `/assets-echarts.js`，无需外网 CDN）。
- `GET /api/reports/{rid}/excel`：下载带表头样式与双工作表的 `.xlsx` 统计报表。
- `GET /api/reports/{rid}/word`：下载结构化排版的 `.docx` 研判专报文档。

---

## 四、代码执行与数据查询安全防护机制

针对服务器无 Docker / 无 root 权限的实验室环境，`sandbox.py` 与 `gov_data.py` 实施了四层纵深隔离：

1. **纯 AST 数学表达式求值（`calculator`）**：不使用 `eval()`，仅递归解析数值常量、算术运算符与白名单数学函数，嵌套深度上限 40 层、幂指数上限 `1000`。
2. **静态 AST 语法树白名单审查（`python_analysis`）**：
   - 仅允许导入 `math, statistics, json, re, collections, itertools, functools, datetime, decimal, fractions, numpy, pandas, sqlite3`；
   - 严禁导入 `os, sys, subprocess, socket, pathlib, shutil, httpx` 等系统/网络模块；
   - 严禁调用 `eval, exec, compile, __import__, open, getattr, setattr` 及任何双下划线属性（如 `__class__`, `__subclasses__`, `__globals__`），彻底阻断沙箱逃逸与任意文件读写。
3. **隔离临时目录与子进程资源限额**：
   - 使用 `python -I`（隔离模式）在独立 `TemporaryDirectory` 中启动子进程，清理敏感环境变量；
   - 通过 `resource.setrlimit` 限制 CPU 时间（10s）与最大文件写入字节（4 MB），外层 `subprocess.run(timeout=15.0)` 强制超时回收，并限制 `OMP_NUM_THREADS=1` 防止占满宿主机 CPU 线程。
4. **SQLite 引擎级只读连接**：
   - `query_gov_data` 与沙箱内 `query_sql` 均校验 `SELECT`/`WITH` 前缀，并通过 SQLite URI `file:.../gov_data.db?mode=ro` 以底层只读模式挂载数据库，任何写操作在引擎层直接拒绝。
