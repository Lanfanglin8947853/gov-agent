#!/usr/bin/env bash
# 初始化后端运行环境：基于 llm_rag 的 Python 创建 venv（共享已装包，不修改原环境）
set -e
cd "$(dirname "$0")/.."
BASE=/data/home/lfl/.conda/envs/llm_rag/bin/python
if [ ! -x .venv/bin/python ]; then
  $BASE -m venv --system-site-packages .venv
fi
.venv/bin/pip install -q -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
.venv/bin/python -c "import fastapi, docx, openpyxl, faiss, jieba, rank_bm25, yaml; print('backend env OK')"
mkdir -p runtime/logs data
