#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [ ! -d "apps/web/dist" ]; then
  echo "[CryptoMe] apps/web/dist not found; building frontend..."
  (cd apps/web && npm run build)
fi

exec uv run uvicorn apps.api.main:app --host 127.0.0.1 --port "${PORT:-8000}"
