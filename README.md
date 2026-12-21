# 政务智能助手（GovAgent）—— 面向政务与法律场景的多模型多模态 Agent 系统

本项目是围绕**大语言模型智能体（LLM Agent）、检索增强生成（RAG）、多模态材料审核、政务统计专报生成以及多模型成本感知路由编排**构建的完整研究原型系统，部署于实验室 3 × NVIDIA RTX 3090 服务器（无 Docker / 无 root 纯用户态环境）。

---

## 一、核心特性一览

1. **多模型本地集群与一键启停（M1）**
   - `Qwen3-32B-AWQ`（GPU 1+2，TP=2，端口 `:8010`）：主力推理、复杂工具规划与专报撰写；
   - `Qwen3-VL-4B-Instruct`（GPU 0，端口 `:8011`）：多模态视觉 OCR 初审、轻量法规快速问答与意图难度分类器；
   - `bge-m3`（`:8012`）+ `bge-reranker-v2-m3`（`:8013`）：1024 维稠密向量编码与 Cross-Encoder 精排；
   - `Qwen3.5-27B`（Ollama `:11500` 可选）与商业云端 API 预留：当主力显卡被占用时自动降级接管。
2. **权威法律法规混合检索与法条零幻觉核验（M1 & M2）**
   - 收录 **1,171 部**国家现行法律与行政法规，按“条”结构化切分为 **58,163 条**；
   - 支持 **中文数词规范化条号直查 + BM25 + `bge-m3` 向量 + RRF 融合 + `bge-reranker-v2-m3` 重排 + 后置 `verify_answer` 逐条真伪核验**；
   - 在 404 题标准化评测集上将准确率从裸模型的 **25.5%** 提升至 **89.6%（4B 达 91.6%）**，虚构法条编造从 **14 条降至 0 条**。
3. **8 项政务工具、四层安全沙箱与“梅州烟草式”四格式专报（M3）**
   - 工具箱涵盖法规检索、条号精确核验、纯 AST 数学计算器、数据集探查、SQLite 只读查询（`?mode=ro`）、受限子进程 Python 沙箱及多模态材料看图审核；
   - 一次分析同步生成 **① 对话内嵌交互式 ECharts 图表卡片、② 独立可打印政务专报网页（离线内网无 CDN 依赖）、③ Excel 报表（`.xlsx`）、④ Word 专报（`.docx`）**；
   - 内置烟草专卖月度监管、12345 政务热线、行政执法监督 3 套统计库（亦支持上传自定义 Excel/CSV）及 3 张证照/申请表多模态核验样张。
4. **双维计费、三层多模型路由与 LangGraph 状态图编排（M4）**
   - 同步计量 **商业 API Token 等效成本** 与 **本地 GPU 时租折算成本**（`backend/config/pricing.yaml`）；
   - 支持 **混合级联路由（默认 `🔀 自动路由`，含 4 项质量门控 `4B → 32B` 失败自动升级）**、规则路由与 4B 分类器路由；
   - 基于 `LangGraph`（`StateGraph`）构建 `Planner → Gatherer → Compute & Report → Synthesizer` 四阶段状态图，将高复杂度政务任务通过率从自由 ReAct 的 **62.5% 提升至 100.0%（+37.5%）**。
5. **iOS 与 Android 双端手机客户端支持**
   - **Android 原生客户端**：基于 Capacitor + Android SDK 打包正式签名 `mobile_dist/gov-agent-android.apk`（支持动态配置服务器 IP、后置相机直拍审证照与唤醒系统下载专报文件）；
   - **iOS 独立全屏客户端**：同时提供免 Mac 签名且无 7 天过期限制的 **Apple 官方 WebClip 配置描述文件（`/api/mobile/ios.mobileconfig`）+ 全屏独立 PWA**，以及完整的 `frontend/ios/` Xcode 工程与 `.github/workflows/build-ios-android.yml` 云端 macOS `.ipa` 自动构建流水线；
   - 后端上传接口内置手机拍照 **EXIF 旋转自动矫正**与超大图等比压缩，适配 iPhone/安卓竖拍证照场景。

---

## 二、目录结构

```text
gov_agent/
├── backend/
│   ├── api/                # FastAPI 路由：登录鉴权、SSE 流式对话、文件上传、专报导出、评测与路由看板
│   ├── agent/              # runner.py（多步 ReAct 循环）与 workflow.py（LangGraph 四阶段状态图）
│   ├── router/             # pricing.py（双维计费）、router.py（五策略路由器+门控）、executor.py（统一调度）
│   ├── rag/                # ingest.py（按条切分建库）、retriever.py（混合检索）、verify.py（引用后核验）
│   ├── tools/              # registry.py、sandbox.py（四层安全沙箱）、gov_data.py、report_gen.py、vision_tool.py
│   ├── config/             # models.yaml（模型注册表）、pricing.yaml（Token + GPU 双维计费表）
│   └── static/             # Vue 3 编译产出静态资源（含离线 assets-echarts.js）
├── frontend/               # Vue 3 + Vite + TypeScript + ECharts 前端及 Capacitor android/ 与 ios/ 原生工程
├── mobile_dist/            # 编译产出的正式签名 gov-agent-android.apk 安装包（网页端一键下载分发）
├── eval/                   # S1/S2/S3 404题评测集及阶段二、阶段三、阶段四自动化评测脚本
├── scripts/                # 内置数据集与样例图初始化、图标生成、工具/路由单测、Word 报告导出脚本
├── docs/                   # M1–M5 全部实验报告、移动端指南（.md & .docx）与汇报指南
├── build_mobile.ps1        # 本地一键编译前端 + 打包签名 Android APK + 同步服务器脚本
├── service.sh              # 服务器端 tmux 一键启停与 GPU 显存状态监控脚本
├── service.ps1             # 本地 Windows 远程一键启停包装脚本
└── deploy.py               # 本地 → 服务器 SFTP 增量同步与远程命令执行工具
```

---

## 三、快速运维与使用指南

### 1. 一键启动、查看状态与关闭（在本地 Windows PowerShell 执行）

```powershell
# 查看服务器 5 个服务在线状态与 3 张 RTX 3090 显存占用
powershell -ExecutionPolicy Bypass -File d:\test\gov_agent\service.ps1 status

# 一键按序启动全部模型服务（vl / embed / rerank / main）与 Web 端（:8090）
powershell -ExecutionPolicy Bypass -File d:\test\gov_agent\service.ps1 start

# 仅重启 Web 后端与静态前端（修改前后端代码后秒级生效，无需重载大模型）
powershell -ExecutionPolicy Bypass -File d:\test\gov_agent\service.ps1 restart web

# 演示完毕后一键优雅停止所有服务并释放全部 GPU 显存
powershell -ExecutionPolicy Bypass -File d:\test\gov_agent\service.ps1 stop
```

### 2. 内网浏览器访问
- **访问地址**：`http://192.168.69.236:8090`（若电脑开启了系统代理，请将 `192.168.*` 加入直连忽略列表）
- **默认管理员账号**：`admin` / `admin123`
- **FastAPI 自动接口文档**：`http://192.168.69.236:8090/docs`

### 3. 本地修改代码并同步服务器

```powershell
# 1. 若修改了 frontend/ 前端代码，先在本地编译
cd d:\test\gov_agent\frontend
npx.cmd vue-tsc --noEmit
npm.cmd run build

# 2. 增量同步至服务器 /data/home/lfl/gov_agent
cd d:\test\gov_agent
python deploy.py
```

---

## 四、一键复现各阶段评测与测试

在服务器 `/data/home/lfl/gov_agent` 目录下（服务已启动状态下）：

```bash
# 阶段二：404 题检索消融与并发性能评测
PYTHONPATH=. .venv/bin/python eval/run_eval.py --help
PYTHONPATH=. .venv/bin/python eval/bench_concurrency.py

# 阶段三：21 项工具与沙箱安全单测 + 20 题多模态 Agent 综合评测
PYTHONPATH=. .venv/bin/python scripts/test_stage3_tools.py
PYTHONPATH=. .venv/bin/python -u eval/eval_stage3_agent.py

# 阶段四：17 项路由与门控单测 + 24 题 × 5 策略路由与 LangGraph 对比实验
PYTHONPATH=. .venv/bin/python scripts/test_stage4_routing.py
PYTHONPATH=. .venv/bin/python -u eval/eval_stage4_routing.py
```

---

## 五、项目报告与文档索引（`docs/`）

- `docs/STAGE2_EVAL_REPORT.md`：阶段二（M2）404 题检索消融、大小模型对比与幻觉归因报告
- `docs/STAGE3_TOOLS_SPEC.md`：阶段三（M3）8 项政务工具接口规范与四层安全沙箱设计说明
- `docs/STAGE3_AGENT_REPORT.md`：阶段三（M3）多工具编排、多模态审核与专报生成评测报告
- `docs/STAGE4_ROUTING_REPORT.md`：阶段四（M4）多模型路由、双维计费与 LangGraph 编排对比报告
- `docs/STAGE5_MOBILE_WECHAT_SURVEY.md`（及 `.docx`）：移动端、独立 App（iOS/Android）与微信生态接入技术调研及安全合规评估报告
- `docs/FINAL_SUMMARY_AND_RESEARCH_DIRECTIONS.md`（及 `.docx`）：项目综合实验总结与研一 LLM Agent 研究方向提炼报告
- `docs/MOBILE_APP_GUIDE.md`（及 `.docx`）：iOS 与 Android 手机客户端安装、现场演示与云端打包操作指南
- `docs/PRESENTATION_GUIDE.md`（及 `.docx`）：导师当面汇报 PPT 逐页大纲、5 分钟现场演示脚本与高频追问应答指南
