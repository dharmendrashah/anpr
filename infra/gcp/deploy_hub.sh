#!/usr/bin/env bash
# Deploy the hub API (and the dashboard, if apps/web has been built) as a Cloud Function.
# Usage: infra/gcp/deploy_hub.sh [release-id]   (default: build and upload a new release)
# The very first deploy needs FIRST_DEPLOY=1 to open the URL to the internet (the hub checks its
# own token). Later deploys keep that setting, so the CI deployer needs no IAM-policy rights.
set -euo pipefail
cd "$(dirname "$0")/../.."

PROJECT="${PROJECT:-lh-jss}"
REGION="${REGION:-asia-south1}"
FUNCTION="anpr-hub"
API_SA="anpr-hub-api@${PROJECT}.iam.gserviceaccount.com"

RELEASE="${1:-$(./scripts/release.sh)}"

SRC="$(mktemp -d)"
trap 'rm -rf "$SRC"' EXIT
mkdir "$SRC/wheels"
cp dist/anpr_core-*.whl dist/anpr_gcp-*.whl "$SRC/wheels/"
uv build --package anpr-hub --wheel --out-dir "$SRC/wheels" >/dev/null

{
  # The build caches the install step by the content of this file. The wheels keep the same file
  # names between releases, so without this line a deploy can silently keep the old code.
  echo "# release ${RELEASE}"
  for wheel in "$SRC"/wheels/*.whl; do echo "./wheels/$(basename "$wheel")"; done
  echo "google-cloud-storage>=2.16"
  echo "google-cloud-firestore>=2.16"
  echo "pillow>=10.3"
  echo "cryptography>=42"
} > "$SRC/requirements.txt"

cat > "$SRC/main.py" <<'PY'
import os
from pathlib import Path

os.environ.setdefault("ANPR_STATIC_DIR", str(Path(__file__).parent / "static"))
from anpr_hub.main import handler  # noqa: E402,F401
PY

if [ -d apps/web/dist ]; then cp -R apps/web/dist "$SRC/static"; fi
# the device agent is served like the installer, with its checksum beside it
mkdir -p "$SRC/static"
python3 tools/build_agent.py "$SRC/static" >/dev/null

# Commands are signed only once infra/gcp/setup_command_signing.sh has made the key and committed
# this flag file. Until then the hub sends unsigned commands and the free shell stays off.
SECRETS="ANPR_API_TOKEN=anpr-hub-api-token:latest"
if [ -f infra/gcp/command-signing.enabled ]; then
  SECRETS="${SECRETS},ANPR_COMMAND_SIGNING_KEY=anpr-command-signing-key:latest"
fi

gcloud functions deploy "$FUNCTION" \
  --gen2 --project "$PROJECT" --region "$REGION" --runtime python311 \
  --source "$SRC" --entry-point handler --trigger-http ${FIRST_DEPLOY:+--allow-unauthenticated} \
  --service-account "$API_SA" \
  --memory 1Gi --cpu 2 --concurrency 8 --min-instances 1 --timeout 120s --max-instances 2 \
  --set-env-vars "ANPR_AUTO_PROMOTE=1,ANPR_PROJECT=${PROJECT},ANPR_RELEASE=${RELEASE},ANPR_SERVICE_ACCOUNT=${API_SA}" \
  --set-secrets "$SECRETS"

gcloud functions describe "$FUNCTION" --gen2 --project "$PROJECT" --region "$REGION" \
  --format="value(serviceConfig.uri)"
