#!/usr/bin/env bash
# Run the same checks as CI in a clean environment (no Ultralytics), before every push.
set -euo pipefail
cd "$(dirname "$0")/.."
export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/anpr-ci-env"
uv sync --locked --all-packages --python 3.11 --quiet
uv run ruff check .
uv run ruff format --check .
uv run mypy packages/anpr-core/src packages/anpr-core/tests packages/anpr-gcp/src packages/anpr-gcp/tests apps/ml/src apps/ml/tests tools
uv run pytest -q --cov=anpr_core --cov=anpr_gcp --cov=anpr_ml --cov-fail-under=80
echo "all checks passed"
