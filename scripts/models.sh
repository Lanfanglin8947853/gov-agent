#!/usr/bin/env bash
# 模型服务管理：bash scripts/models.sh {start|stop|status} [main|vl|embed|rerank|all]
# 每个服务运行在独立 tmux 会话中，日志写入 runtime/logs/
set -u
cd "$(dirname "$0")/.."
PROJECT=$(pwd)
PY=/data/home/lfl/.conda/envs/llm_rag/bin/python
MODELS=/data/home/lfl/llm_gov_rag/models
LOGDIR=$PROJECT/runtime/logs
mkdir -p "$LOGDIR"

export VLLM_USE_FLASHINFER_SAMPLER=0
export HF_HUB_OFFLINE=1
export TOKENIZERS_PARALLELISM=false

# 名称 | GPU | 端口 | 需要的空闲显存(MiB) | 启动参数
declare -A GPU PORT NEED ARGS
GPU[main]=1,2;  PORT[main]=8010;  NEED[main]=22000
ARGS[main]="--model $MODELS/Qwen3-32B-AWQ --served-model-name qwen3-32b --tensor-parallel-size 2 \
  --max-model-len 16384 --gpu-memory-utilization 0.90 --max-num-seqs 8 \
  --enable-auto-tool-choice --tool-call-parser hermes --reasoning-parser qwen3"

GPU[vl]=0;      PORT[vl]=8011;    NEED[vl]=17000
ARGS[vl]="--model $MODELS/Qwen3-VL-4B-Instruct --served-model-name qwen3-vl-4b \
  --max-model-len 16384 --gpu-memory-utilization 0.68 --max-num-seqs 8 \
  --limit-mm-per-prompt '{\"image\":4,\"video\":0}' --enable-auto-tool-choice --tool-call-parser hermes"

GPU[embed]=0;   PORT[embed]=8012; NEED[embed]=3000
ARGS[embed]="--model $MODELS/bge-m3 --served-model-name bge-m3 --runner pooling --convert embed \
  --max-model-len 8192 --gpu-memory-utilization 0.10"

GPU[rerank]=0;  PORT[rerank]=8013; NEED[rerank]=2500
ARGS[rerank]="--model $MODELS/bge-reranker-v2-m3 --served-model-name bge-reranker --runner pooling \
  --max-model-len 8192 --gpu-memory-utilization 0.08"

ORDER="vl embed rerank main"

free_mem() { nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -i "$1" | tr -d ' '; }

start_one() {
  local n=$1
  if tmux has-session -t "ga_$n" 2>/dev/null; then echo "[$n] 已在运行"; return; fi
  for g in ${GPU[$n]//,/ }; do
    local f; f=$(free_mem "$g")
    if [ "$f" -lt "${NEED[$n]}" ]; then
      echo "[$n] GPU$g 空闲显存 ${f}MiB < 需要 ${NEED[$n]}MiB，跳过"; return 1
    fi
  done
  echo "[$n] 启动于 GPU${GPU[$n]}，端口 ${PORT[$n]}"
  tmux new-session -d -s "ga_$n" \
    "CUDA_VISIBLE_DEVICES=${GPU[$n]} $PY -m vllm.entrypoints.openai.api_server ${ARGS[$n]} \
     --host 127.0.0.1 --port ${PORT[$n]} 2>&1 | tee $LOGDIR/$n.log"
  # 等待就绪（同一张卡上的服务需要串行启动，避免显存估算冲突）
  for i in $(seq 1 120); do
    if curl -s -m 2 "http://127.0.0.1:${PORT[$n]}/v1/models" >/dev/null; then echo "[$n] 就绪 (${i}x5s)"; return 0; fi
    if ! tmux has-session -t "ga_$n" 2>/dev/null; then echo "[$n] 启动失败，见 $LOGDIR/$n.log"; tail -20 "$LOGDIR/$n.log"; return 1; fi
    sleep 5
  done
  echo "[$n] 等待超时，见 $LOGDIR/$n.log"; return 1
}

stop_one() { tmux kill-session -t "ga_$1" 2>/dev/null && echo "[$1] 已停止" || echo "[$1] 未运行"; }

status() {
  for n in $ORDER; do
    if curl -s -m 2 "http://127.0.0.1:${PORT[$n]}/v1/models" >/dev/null; then s="在线"; \
    elif tmux has-session -t "ga_$n" 2>/dev/null; then s="启动中"; else s="离线"; fi
    printf "%-7s GPU%-4s :%s  %s\n" "$n" "${GPU[$n]}" "${PORT[$n]}" "$s"
  done
  nvidia-smi --query-gpu=index,memory.used,memory.total,utilization.gpu --format=csv,noheader
}

action=${1:-status}; target=${2:-all}
[ "$target" = all ] && list=$ORDER || list=$target
case $action in
  start) for n in $list; do start_one "$n"; done ;;
  stop)  for n in $list; do stop_one "$n"; done ;;
  status) status ;;
  *) echo "用法: $0 {start|stop|status} [main|vl|embed|rerank|all]" ;;
esac
