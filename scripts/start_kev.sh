#!/usr/bin/env bash
# Start the local Kev (/v1/systemone) decision-model server.
# Reads KEV_RUN_ID and KEV_BASE_URL from .env (defaults to jaredpalmer/kev-0.8b on port 8009).
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KEV_DIR="${ROOT_DIR}/.tools/kev"

if [[ -f "${ROOT_DIR}/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "${ROOT_DIR}/.env"
  set +a
fi

KEV_RUN_ID="${KEV_RUN_ID:-jaredpalmer/kev-0.8b}"
KEV_PORT="${KEV_PORT:-8009}"

if [[ ! -d "${KEV_DIR}/kev" ]]; then
  mkdir -p "${ROOT_DIR}/.tools"
  git clone --depth 1 https://github.com/jaredpalmer/kev.git "${KEV_DIR}"
  rm -rf "${KEV_DIR}/runs" "${KEV_DIR}/evals" "${KEV_DIR}/.git" "${KEV_DIR}/playground" "${KEV_DIR}/space" "${KEV_DIR}/experiments"
fi

cd "${KEV_DIR}"
if [[ ! -d "${KEV_DIR}/.venv" ]]; then
  uv sync --extra serve
fi

export PYTHONUNBUFFERED=1
export HF_HUB_DISABLE_XET=1
exec uv run --extra serve python -m kev.serve --run "${KEV_RUN_ID}" --port "${KEV_PORT}"
