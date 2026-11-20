#!/usr/bin/env bash
# The API and every worker pool for the screen tests, on a database of their own (`lumina_e2e`).
#
# Run from `e2e/.run`, where no `.env` is within reach: settings look for `.env` and
# `../../.env` from the working directory, and the repository's holds real keys. From here the
# screen tests have none, so nothing they do can reach a paid engine — providers are `fake`,
# and every AI vendor is simply not set up. A test that needs one fails rather than spends.
#
# Every pool: preparing a project from a subtitle file needs no engine, but its first step —
# the sound made ready to hear, which a subtitle file skips — is the asr pool's to run, and
# exports and the editor's copies are the render pool's.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../../.." && pwd)"
py="$repo/services/lumina"
export DATABASE_URL="postgresql+asyncpg://lumina@127.0.0.1:55432/lumina_e2e"
export PROVIDERS_ENABLED=fake

(cd "$py" && uv run --no-sync alembic upgrade head)

run="$here/.run"
mkdir -p "$run"
cd "$run"
"$py/.venv/bin/python" -m lumina.workers.light &
light=$!
"$py/.venv/bin/python" -m lumina.workers.render &
render=$!
"$py/.venv/bin/python" -m lumina.workers.asr &
asr=$!
trap 'kill "$light" "$render" "$asr" 2>/dev/null || true' EXIT INT TERM
"$py/.venv/bin/uvicorn" lumina.api.main:app --host 127.0.0.1 --port "${E2E_API_PORT:-8001}"
