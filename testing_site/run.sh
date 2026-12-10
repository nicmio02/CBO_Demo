#!/usr/bin/env bash
# Start Testing_CBO_Testing on this machine only.
#
#   testing_site/run.sh          build the UI once, serve everything on http://127.0.0.1:$TESTING_SITE_PORT (default 8200)
#   testing_site/run.sh --dev    API on :$TESTING_SITE_PORT (default 8200) plus Vite with hot reload on http://127.0.0.1:5174
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
FRONTEND="$ROOT/testing_site/frontend"
PORT="${TESTING_SITE_PORT:-8200}"
export TESTING_SITE_PORT="$PORT"

if [ ! -x "$PY" ]; then
  echo "No .venv in $ROOT. Create it and install: pip install -r backend/requirements.txt" >&2
  exit 1
fi
if [ ! -d "$FRONTEND/node_modules" ]; then
  (cd "$FRONTEND" && npm install --no-audit --no-fund)
fi

cd "$ROOT"
if [ "${1:-}" = "--dev" ]; then
  "$PY" -m uvicorn testing_site.server.main:app --host 127.0.0.1 --port "$PORT" &
  API_PID=$!
  trap 'kill $API_PID 2>/dev/null' EXIT
  (cd "$FRONTEND" && npm run dev)
else
  (cd "$FRONTEND" && npx vite build --logLevel warn)
  echo "Testing_CBO_Testing: http://127.0.0.1:$PORT"
  exec "$PY" -m uvicorn testing_site.server.main:app --host 127.0.0.1 --port "$PORT"
fi
