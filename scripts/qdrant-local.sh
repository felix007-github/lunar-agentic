#!/usr/bin/env bash
# Start the local Qdrant server used by retrieval (no Docker required).
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
binary="$root/.tools/qdrant/qdrant"
storage="$root/data/qdrant-storage"

if [[ ! -x "$binary" ]]; then
  cat >&2 <<EOF
Qdrant binary not found: $binary

Install it once (macOS arm64):
  mkdir -p .tools/qdrant
  curl -L -o /tmp/qdrant.tar.gz \\
    https://github.com/qdrant/qdrant/releases/download/v1.20.3/qdrant-aarch64-apple-darwin.tar.gz
  tar -xzf /tmp/qdrant.tar.gz -C .tools/qdrant
EOF
  exit 1
fi

http_port="${QDRANT_HTTP_PORT:-16333}"
grpc_port="${QDRANT_GRPC_PORT:-16334}"

for port in "$http_port" "$grpc_port"; do
  if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "Qdrant is already listening on 127.0.0.1:$port; stop that instance first." >&2
    exit 1
  fi
done

export QDRANT__SERVICE__HOST=127.0.0.1
export QDRANT__SERVICE__HTTP_PORT="$http_port"
export QDRANT__SERVICE__GRPC_PORT="$grpc_port"
export QDRANT__STORAGE__STORAGE_PATH="$storage"
export QDRANT__TELEMETRY_DISABLED=true

# Keep Qdrant's working-directory marker inside the ignored tool directory.
cd "$(dirname "$binary")"
exec "$binary"
