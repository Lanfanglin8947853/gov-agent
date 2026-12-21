#!/usr/bin/env bash
# 网页后端管理：bash scripts/web.sh {start|stop|restart|status}
cd "$(dirname "$0")/.."
PORT=${WEB_PORT:-8090}
HOST=${WEB_HOST:-0.0.0.0}
mkdir -p runtime/logs
if [ ! -f .env ] || ! grep -q '^JWT_SECRET=.\+' .env; then
  SECRET=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
  printf "JWT_SECRET=%s\nADMIN_USER=admin\nADMIN_PASSWORD=admin123\n" "$SECRET" > .env
fi
case ${1:-status} in
  start)
    if tmux has-session -t ga_web 2>/dev/null; then echo "web 已在运行"; exit 0; fi
    tmux new-session -d -s ga_web ".venv/bin/python -m uvicorn backend.main:app --host $HOST --port $PORT 2>&1 | tee runtime/logs/web.log"
    for i in $(seq 1 60); do
      curl -s -m 2 http://127.0.0.1:$PORT/api/health >/dev/null && { echo "web 就绪: http://192.168.69.236:$PORT"; exit 0; }
      sleep 1
    done
    echo "web 启动超时"; tail -30 runtime/logs/web.log; exit 1 ;;
  stop) tmux kill-session -t ga_web 2>/dev/null && echo "web 已停止" || echo "web 未运行" ;;
  restart) bash "$0" stop; sleep 1; bash "$0" start ;;
  status) curl -s -m 2 http://127.0.0.1:$PORT/api/health && echo || echo "web 离线" ;;
esac
