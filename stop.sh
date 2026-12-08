#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PIDS="$(lsof -ti tcp:8787 2>/dev/null || true)"
if [ -z "$PIDS" ]; then
  echo "Paper Reader 未在 8787 端口运行。"
  exit 0
fi

kill $PIDS 2>/dev/null || true
sleep 1
if lsof -ti tcp:8787 >/dev/null 2>&1; then
  kill -9 $(lsof -ti tcp:8787) 2>/dev/null || true
fi
rm -f data/server.pid
echo "已停止 Paper Reader。"
