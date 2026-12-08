#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d frontend/dist ]; then
  echo "首次运行：安装并构建前端…"
  (cd frontend && npm install && npm run build)
fi

cd backend
exec uv run uvicorn app.main:app --host 127.0.0.1 --port "${PORT:-8787}"
