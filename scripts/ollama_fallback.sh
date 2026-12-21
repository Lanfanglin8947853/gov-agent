#!/usr/bin/env bash
# 单卡降级方案：当 GPU1/GPU2 被占用、无法运行 Qwen3-32B-AWQ 时，
# 在 GPU0 上启动用户态 Ollama（端口 11500），复用系统已下载的 qwen3.5:27b。
# 用法：bash scripts/ollama_fallback.sh {start|stop|status}
set -u
cd "$(dirname "$0")/.."
PROJECT=$(pwd)
LOGDIR=$PROJECT/runtime/logs
mkdir -p "$LOGDIR"

SYS_MODELS=/usr/share/ollama/.ollama/models
if [ ! -d "$SYS_MODELS" ]; then
  SYS_MODELS=$(find / -maxdepth 5 -type d -path "*/ollama*models" 2>/dev/null | head -1)
fi

case ${1:-status} in
  start)
    if tmux has-session -t ga_ollama 2>/dev/null; then echo "[ollama] 已在运行"; exit 0; fi
    echo "[ollama] 启动用户态 Ollama 于 GPU0，端口 11500（模型库：$SYS_MODELS）"
    tmux new-session -d -s ga_ollama \
      "CUDA_VISIBLE_DEVICES=0 OLLAMA_HOST=127.0.0.1:11500 OLLAMA_MODELS=$SYS_MODELS \
       /usr/local/bin/ollama serve 2>&1 | tee $LOGDIR/ollama.log"
    for i in $(seq 1 30); do
      if curl -s -m 2 http://127.0.0.1:11500/v1/models >/dev/null; then
        echo "[ollama] 就绪 (:11500)"
        curl -s http://127.0.0.1:11500/api/tags | head -c 300; echo
        exit 0
      fi
      sleep 1
    done
    echo "[ollama] 启动超时，见 $LOGDIR/ollama.log"; exit 1 ;;
  stop)
    tmux kill-session -t ga_ollama 2>/dev/null && echo "[ollama] 已停止" || echo "[ollama] 未运行" ;;
  status)
    curl -s -m 2 http://127.0.0.1:11500/v1/models >/dev/null && echo "ollama  GPU0  :11500  在线" || echo "ollama  GPU0  :11500  离线" ;;
esac
