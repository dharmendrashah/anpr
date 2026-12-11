#!/usr/bin/env bash
# Run the same checks as CI in a clean environment (no Ultralytics), before every push.
set -euo pipefail
cd "$(dirname "$0")/.."
export UV_PROJECT_ENVIRONMENT="${TMPDIR:-/tmp}/anpr-ci-env"
uv sync --locked --all-packages --python 3.11 --quiet
uv run ruff check .
uv run ruff format --check .
uv run mypy packages/anpr-core/src packages/anpr-core/tests packages/anpr-gcp/src packages/anpr-gcp/tests apps/ml/src apps/ml/tests apps/hub/src apps/hub/tests apps/edge/src apps/edge/tests apps/agent/src apps/agent/tests tools
uv run pytest -q --cov=anpr_core --cov=anpr_gcp --cov=anpr_ml --cov=anpr_hub --cov=anpr_edge --cov=anpr_agent --cov-fail-under=80

cd apps/web
pnpm install --frozen-lockfile --silent
before="$(cat src/api/types.gen.ts src/api/classes.gen.ts)"
pnpm --silent gen:types
[ "$before" = "$(cat src/api/types.gen.ts src/api/classes.gen.ts)" ] || { echo "generated types were stale; commit the regenerated files"; exit 1; }
pnpm --silent typecheck
pnpm --silent test
pnpm --silent build
echo "all checks passed"
