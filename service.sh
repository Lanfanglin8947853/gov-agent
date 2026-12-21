#!/usr/bin/env bash
# GovAgent 一键启动 / 停止 / 重启 / 状态检查脚本（模型集群 + 网页后端）
# 用法:
#   ./service.sh start            # 一键启动全部（vl -> embed -> rerank -> main -> web）
#   ./service.sh stop             # 一键停止全部并释放全部显存
#   ./service.sh restart          # 一键重启全部
#   ./service.sh status           # 查看所有服务在线状态与 GPU 显存
#   ./service.sh start models     # 仅启动 4 个 vLLM 模型服务（不含网页）
#   ./service.sh start web        # 仅启动网页后端 (:8090)
#   ./service.sh start main       # 单独操作指定服务（main|vl|embed|rerank|ollama|web）
set -u

cd "$(dirname "$0")"
PROJECT=$(pwd)
VLLM_PY=/data/home/lfl/.conda/envs/llm_rag/bin/python
WEB_PY=$PROJECT/.venv/bin/python
MODELS=/data/home/lfl/llm_gov_rag/models
LOGDIR=$PROJECT/runtime/logs
WEB_HOST=${WEB_HOST:-0.0.0.0}
WEB_PORT=${WEB_PORT:-8090}
SERVER_IP=${SERVER_IP:-192.168.69.236}
mkdir -p "$LOGDIR"

export VLLM_USE_FLASHINFER_SAMPLER=0
export HF_HUB_OFFLINE=1
export TOKENIZERS_PARALLELISM=false

MODEL_LIST=(vl embed rerank main)
ALL_START=(vl embed rerank main web)
ALL_STOP=(web main rerank embed vl ollama)

declare -A GPU PORT NEED HEALTH DESC CMD
GPU[vl]=0;       PORT[vl]=8011;     NEED[vl]=17000;   HEALTH[vl]="/v1/models";    DESC[vl]="Qwen3-VL-4B (视觉+轻量)"
GPU[embed]=0;    PORT[embed]=8012;  NEED[embed]=3000; HEALTH[embed]="/v1/models"; DESC[embed]="bge-m3 (1024维向量)"
GPU[rerank]=0;   PORT[rerank]=8013; NEED[rerank]=2500;HEALTH[rerank]="/v1/models";DESC[rerank]="bge-reranker-v2-m3"
GPU[main]=1,2;   PORT[main]=8010;   NEED[main]=22000; HEALTH[main]="/v1/models";  DESC[main]="Qwen3-32B-AWQ (TP=2主力)"
GPU[ollama]=0;   PORT[ollama]=11500;NEED[ollama]=19000;HEALTH[ollama]="/v1/models";DESC[ollama]="Qwen3.5-27B (单卡降级)"
GPU[web]=CPU;    PORT[web]=$WEB_PORT;NEED[web]=0;     HEALTH[web]="/api/health";  DESC[web]="FastAPI + Vue3 网页端"

CMD[vl]="CUDA_VISIBLE_DEVICES=0 $VLLM_PY -m vllm.entrypoints.openai.api_server --model $MODELS/Qwen3-VL-4B-Instruct --served-model-name qwen3-vl-4b --max-model-len 16384 --gpu-memory-utilization 0.68 --max-num-seqs 8 --limit-mm-per-prompt '{\"image\":4,\"video\":0}' --enable-auto-tool-choice --tool-call-parser hermes --host 127.0.0.1 --port 8011"
CMD[embed]="CUDA_VISIBLE_DEVICES=0 $VLLM_PY -m vllm.entrypoints.openai.api_server --model $MODELS/bge-m3 --served-model-name bge-m3 --runner pooling --convert embed --max-model-len 8192 --gpu-memory-utilization 0.10 --host 127.0.0.1 --port 8012"
CMD[rerank]="CUDA_VISIBLE_DEVICES=0 $VLLM_PY -m vllm.entrypoints.openai.api_server --model $MODELS/bge-reranker-v2-m3 --served-model-name bge-reranker --runner pooling --max-model-len 8192 --gpu-memory-utilization 0.08 --host 127.0.0.1 --port 8013"
CMD[main]="CUDA_VISIBLE_DEVICES=1,2 $VLLM_PY -m vllm.entrypoints.openai.api_server --model $MODELS/Qwen3-32B-AWQ --served-model-name qwen3-32b --tensor-parallel-size 2 --max-model-len 16384 --gpu-memory-utilization 0.90 --max-num-seqs 8 --enable-auto-tool-choice --tool-call-parser hermes --reasoning-parser qwen3 --host 127.0.0.1 --port 8010"

SYS_OLLAMA_MODELS=/usr/share/ollama/.ollama/models
[ -d "$SYS_OLLAMA_MODELS" ] || SYS_OLLAMA_MODELS=$(find / -maxdepth 5 -type d -path "*/ollama*models" 2>/dev/null | head -1)
CMD[ollama]="CUDA_VISIBLE_DEVICES=0 OLLAMA_HOST=127.0.0.1:11500 OLLAMA_MODELS=$SYS_OLLAMA_MODELS /usr/local/bin/ollama serve"
CMD[web]="$WEB_PY -m uvicorn backend.main:app --host $WEB_HOST --port $WEB_PORT"

is_healthy() {
  local s=$1
  curl -sf -m 2 "http://127.0.0.1:${PORT[$s]}${HEALTH[$s]}" >/dev/null 2>&1
}

free_mem() {
  nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -i "$1" | tr -d ' '
}

ensure_env_file() {
  if [ ! -f "$PROJECT/.env" ] || ! grep -q '^JWT_SECRET=.\+' "$PROJECT/.env"; then
    local secret
    secret=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
    printf "JWT_SECRET=%s\nADMIN_USER=admin\nADMIN_PASSWORD=admin123\n" "$secret" > "$PROJECT/.env"
  fi
}

start_one() {
  local s=$1
  if [ -z "${PORT[$s]+x}" ]; then echo "[错误] 未知服务: $s"; return 1; fi
  if is_healthy "$s"; then
    echo "[跳过] $s (:${PORT[$s]}) 已在线"
    return 0
  fi

  if [ "${GPU[$s]}" != "CPU" ]; then
    for g in ${GPU[$s]//,/ }; do
      local f
      f=$(free_mem "$g")
      if [ "$f" -lt "${NEED[$s]}" ]; then
        echo "[跳过] $s 需要 GPU$g 空闲 >= ${NEED[$s]} MiB（当前仅 ${f} MiB 空闲）"
        return 1
      fi
    done
  else
    ensure_env_file
  fi

  tmux kill-session -t "ga_$s" 2>/dev/null || true
  echo "[启动] $s (${DESC[$s]}) -> GPU:${GPU[$s]} 端口:${PORT[$s]}"
  tmux new-session -d -s "ga_$s" "${CMD[$s]} 2>&1 | tee $LOGDIR/$s.log"

  local max_tries=120 interval=5
  [ "$s" = "web" ] && { max_tries=60; interval=1; }
  [ "$s" = "ollama" ] && { max_tries=30; interval=1; }

  for i in $(seq 1 "$max_tries"); do
    if is_healthy "$s"; then
      echo "  [就绪] $s 已上线 (耗时 $((i * interval))s)"
      return 0
    fi
    if ! tmux has-session -t "ga_$s" 2>/dev/null; then
      echo "  [失败] $s 进程异常退出，最近日志 ($LOGDIR/$s.log)："
      tail -n 20 "$LOGDIR/$s.log" 2>/dev/null || true
      return 1
    fi
    sleep "$interval"
  done
  echo "  [超时] $s 未在预期时间内就绪，请检查 $LOGDIR/$s.log"
  return 1
}

stop_one() {
  local s=$1
  if [ -z "${PORT[$s]+x}" ]; then echo "[错误] 未知服务: $s"; return 1; fi
  local p=${PORT[$s]}
  local pids
  pids=$(ss -ltnp 2>/dev/null | grep ":$p " | grep -oP 'pid=\K[0-9]+' | sort -u || true)

  if [ -z "$pids" ] && ! tmux has-session -t "ga_$s" 2>/dev/null; then
    return 0
  fi

  echo "[停止] $s (:${p})"
  if [ -n "$pids" ]; then
    for pid in $pids; do
      pkill -TERM -P "$pid" 2>/dev/null || true
      kill -TERM "$pid" 2>/dev/null || true
    done
    for _ in $(seq 1 15); do
      local alive=0
      for pid in $pids; do
        kill -0 "$pid" 2>/dev/null && alive=1
      done
      [ "$alive" -eq 0 ] && break
      sleep 1
    done
    for pid in $pids; do
      if kill -0 "$pid" 2>/dev/null; then
        pkill -9 -P "$pid" 2>/dev/null || true
        kill -9 "$pid" 2>/dev/null || true
      fi
    done
  fi
  tmux kill-session -t "ga_$s" 2>/dev/null || true
}

status_all() {
  echo "==================== GovAgent 服务状态 ===================="
  printf "%-8s %-8s %-7s %-8s %s\n" "服务" "位置" "端口" "状态" "说明"
  echo "-----------------------------------------------------------"
  for s in vl embed rerank main ollama web; do
    local st="离线"
    if is_healthy "$s"; then
      st="在线"
    elif tmux has-session -t "ga_$s" 2>/dev/null; then
      st="启动中"
    fi
    # ollama 为可选降级，离线且未启动时不干扰主视图也保留一行清晰标注
    printf "%-8s %-8s :%-6s %-8s %s\n" "$s" "GPU:${GPU[$s]}" "${PORT[$s]}" "$st" "${DESC[$s]}"
  done
  echo "-------------------- GPU 显存与利用率 ---------------------"
  nvidia-smi --query-gpu=index,name,memory.used,memory.total,utilization.gpu --format=csv,noheader
  if is_healthy web; then
    echo "-----------------------------------------------------------"
    echo "网页访问地址: http://${SERVER_IP}:${WEB_PORT}"
  fi
  echo "==========================================================="
}

ACTION=${1:-status}
TARGET=${2:-all}

resolve_list() {
  local mode=$1 tgt=$2
  case "$tgt" in
    all)
      if [ "$mode" = "stop" ]; then echo "${ALL_STOP[@]}"; else echo "${ALL_START[@]}"; fi ;;
    models)
      if [ "$mode" = "stop" ]; then echo "main rerank embed vl"; else echo "${MODEL_LIST[@]}"; fi ;;
    *)
      echo "$tgt" ;;
  esac
}

case "$ACTION" in
  start)
    for s in $(resolve_list start "$TARGET"); do
      start_one "$s" || true
    done
    status_all
    ;;
  stop)
    for s in $(resolve_list stop "$TARGET"); do
      stop_one "$s"
    done
    if [ "$TARGET" = "all" ] || [ "$TARGET" = "models" ]; then
      # 清理当前用户可能残留的 vLLM EngineCore / Worker 子进程（不影响其他用户与系统服务）
      pkill -9 -u "$USER" -f 'VLLM::' 2>/dev/null || true
      sleep 2
    fi
    status_all
    ;;
  restart)
    bash "$PROJECT/service.sh" stop "$TARGET"
    sleep 2
    bash "$PROJECT/service.sh" start "$TARGET"
    ;;
  status)
    status_all
    ;;
  *)
    echo "用法: $0 {start|stop|restart|status} [all|models|web|main|vl|embed|rerank|ollama]"
    exit 1
    ;;
esac
