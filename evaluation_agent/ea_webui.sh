#!/bin/bash
# Web UI for Open-EA. It listens on 127.0.0.1 only; open it through an SSH tunnel from your own computer.
#   ea_webui.sh start | stop | status        (port: EA_WEBUI_PORT, default 7860)
set -euo pipefail
PORT="${EA_WEBUI_PORT:-7860}"
APP=/opt/Evaluation-Agent/webui/ea_webui.py
PY=/opt/venvs/vbench/bin/python
LOG=/var/log/open-ea/webui.log
# server-local settings, kept out of the repo; EA_SSH_LOGIN is what people type after `ssh`,
# e.g. EA_SSH_LOGIN="root@1.2.3.4 -p 22"
if [ -r /etc/t2v_eval.env ]; then . /etc/t2v_eval.env; fi
LOGIN="${EA_SSH_LOGIN:-<用户>@<服务器地址> -p <SSH端口>}"

up() { curl -sf -m 3 "http://127.0.0.1:$PORT/api/ping" > /dev/null; }
hint() {
  echo "浏览器打开 http://localhost:$PORT （要先有 SSH 隧道）。"
  echo "如果这次登录没有带 -L，在自己电脑的终端里另开一个隧道（窗口保持不关）："
  echo "  ssh -N -L $PORT:127.0.0.1:$PORT $LOGIN"
}

case "${1:-}" in
  start)
    if up; then echo "网页已经在运行（端口 $PORT）"; hint; exit 0; fi
    if ss -ltn | grep -q "127.0.0.1:$PORT \|\*:$PORT \|0.0.0.0:$PORT "; then
      echo "端口 $PORT 被别的程序占用了，换一个：EA_WEBUI_PORT=7861 $0 start" >&2; exit 1
    fi
    EA_WEBUI_PORT=$PORT setsid nohup "$PY" "$APP" >> "$LOG" 2>&1 < /dev/null &
    for i in $(seq 1 30); do
      if up; then echo "网页已启动（端口 $PORT，日志 $LOG）"; hint; exit 0; fi
      sleep 0.5
    done
    echo "网页没有启动成功，看日志：tail $LOG" >&2; exit 1
    ;;
  stop)
    if pkill -f "$APP"; then echo "网页已停止。语言模型服务不受影响，要停它们用网页上的「停止」或 open_ea.sh stop。"
    else echo "网页没有在运行"; fi
    ;;
  status)
    if up; then echo "网页运行中（端口 $PORT）"; else echo "网页没有运行"; fi
    /opt/Evaluation-Agent/open_ea.sh status
    ;;
  *)
    sed -n '2,3p' "$0"; exit 2
    ;;
esac
