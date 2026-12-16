#!/usr/bin/env bash
# Run the hub on this machine against the REAL data (Firestore database anpr-hub and the bucket in
# project lh-jss). Whatever you save here is saved in production. It needs .creds/gcp.json and
# HUB_TOKEN in .env. It does not start GPU jobs by itself (auto-train and auto-promote are off).
# Usage: scripts/run-hub-local.sh [port]   (default 8080; the dashboard dev server proxies to 8080)
set -euo pipefail
cd "$(dirname "$0")/.."

set -a
. ./.env
set +a

export GOOGLE_APPLICATION_CREDENTIALS="$PWD/.creds/gcp.json"
export ANPR_PROJECT=lh-jss
export ANPR_RELEASE=local
export ANPR_API_TOKEN="$HUB_TOKEN"
export ANPR_AUTO_PROMOTE=0
export ANPR_AUTO_TRAIN_MIN=0

exec uv run functions-framework --target handler \
  --source apps/hub/src/anpr_hub/main.py --port "${1:-8080}" --debug
