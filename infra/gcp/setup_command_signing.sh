#!/usr/bin/env bash
# Make the key the hub signs gate commands with, and switch signing on for the next deploy.
# Safe to run again: an existing key is kept, never replaced. The key is never printed or saved
# outside Secret Manager.
#
#   gcloud auth login            (once, as someone who may create secrets in the project)
#   ./infra/gcp/setup_command_signing.sh
#   git add infra/gcp/command-signing.enabled && git commit && git push
#
# After the next hub deploy each gate keeps the public key the first time it reports. Changing the
# key later means deleting command-key.pem on every gate by hand.
set -euo pipefail
cd "$(dirname "$0")/../.."

PROJECT="${PROJECT:-lh-jss}"
SECRET="anpr-command-signing-key"
API_SA="anpr-hub-api@${PROJECT}.iam.gserviceaccount.com"
DEPLOYER="anpr-deployer@${PROJECT}.iam.gserviceaccount.com"

if gcloud secrets describe "$SECRET" --project "$PROJECT" >/dev/null 2>&1; then
  echo "the secret $SECRET exists; keeping it"
else
  openssl genrsa 3072 2>/dev/null \
    | gcloud secrets create "$SECRET" --project "$PROJECT" --replication-policy automatic \
        --data-file=- >/dev/null
  echo "created the secret $SECRET"
fi

gcloud secrets add-iam-policy-binding "$SECRET" --project "$PROJECT" \
  --member "serviceAccount:${API_SA}" --role roles/secretmanager.secretAccessor >/dev/null
gcloud secrets add-iam-policy-binding "$SECRET" --project "$PROJECT" \
  --member "serviceAccount:${DEPLOYER}" --role roles/secretmanager.viewer >/dev/null

touch infra/gcp/command-signing.enabled
echo "now commit infra/gcp/command-signing.enabled and push to deploy"
