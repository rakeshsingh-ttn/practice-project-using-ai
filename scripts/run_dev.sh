#!/usr/bin/env bash
# Start the backend, the MCP server and the frontend for development.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

cleanup() {
  trap - EXIT INT TERM
  [ -n "${BACKEND_PID:-}" ] && kill "$BACKEND_PID" 2>/dev/null || true
  [ -n "${MCP_PID:-}" ] && kill "$MCP_PID" 2>/dev/null || true
  [ -n "${FRONTEND_PID:-}" ] && kill "$FRONTEND_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "==> Starting backend on :8000"
# Also restarts when .env changes, for example after adding the Gemini key.
(cd backend && uv run uvicorn app.main:app --reload --reload-include .env \
  --host 127.0.0.1 --port 8000) &
BACKEND_PID=$!

echo "==> Starting MCP server on :8001"
(cd backend && uv run python -m app.mcp_server) &
MCP_PID=$!

echo "==> Starting frontend on :5173"
(cd frontend && npm run dev) &
FRONTEND_PID=$!

wait
