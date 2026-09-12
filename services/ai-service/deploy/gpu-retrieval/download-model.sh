#!/usr/bin/env bash

set -euo pipefail

deployment_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
venv_dir="${deployment_dir}/.venv"
cache_dir="${deployment_dir}/data/tei"
model_id="BAAI/bge-m3"
model_revision="5617a9f61b028005a4858fdac845db406aefb181"

mkdir -p "${cache_dir}"

if [[ ! -x "${venv_dir}/bin/hf" ]]; then
  python3 -m venv "${venv_dir}"
  "${venv_dir}/bin/pip" install "huggingface-hub==1.28.0"
fi

HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}" \
HF_HUB_DISABLE_XET=1 \
  "${venv_dir}/bin/hf" download "${model_id}" \
    --revision "${model_revision}" \
    --cache-dir "${cache_dir}" \
    --exclude '*.DS_Store'
