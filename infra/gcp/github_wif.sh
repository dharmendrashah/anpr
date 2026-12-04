#!/usr/bin/env bash
# Let GitHub Actions in one repository deploy the hub without a stored key (Workload Identity
# Federation). Safe to run again. Everything created is prefixed `anpr-`.
#
#   ./infra/gcp/github_wif.sh    prints the two values to put in the workflow
set -euo pipefail

PROJECT="${PROJECT:-lh-jss}"
REGION="${REGION:-asia-south1}"
REPO="${REPO:-dharmendrashah/anpr}"
POOL="anpr-github"
PROVIDER="anpr-github-oidc"
DEPLOYER="anpr-deployer"
BUCKET="anpr-hub-lh-jss"

NUMBER="$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')"
DEPLOYER_EMAIL="${DEPLOYER}@${PROJECT}.iam.gserviceaccount.com"
API_SA_EMAIL="anpr-hub-api@${PROJECT}.iam.gserviceaccount.com"
BUILD_SA_EMAIL="${NUMBER}-compute@developer.gserviceaccount.com"
PRINCIPAL="principalSet://iam.googleapis.com/projects/${NUMBER}/locations/global/workloadIdentityPools/${POOL}/attribute.repository/${REPO}"

exists() { "$@" >/dev/null 2>&1; }

if ! exists gcloud iam workload-identity-pools describe "$POOL" --location global --project "$PROJECT"; then
  gcloud iam workload-identity-pools create "$POOL" --location global --project "$PROJECT" \
    --display-name "ANPR GitHub Actions" >/dev/null
fi

if ! exists gcloud iam workload-identity-pools providers describe "$PROVIDER" \
  --workload-identity-pool "$POOL" --location global --project "$PROJECT"; then
  gcloud iam workload-identity-pools providers create-oidc "$PROVIDER" \
    --workload-identity-pool "$POOL" --location global --project "$PROJECT" \
    --issuer-uri "https://token.actions.githubusercontent.com" \
    --attribute-mapping "google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
    --attribute-condition "assertion.repository == '${REPO}' && assertion.ref == 'refs/heads/main'" >/dev/null
fi

if ! exists gcloud iam service-accounts describe "$DEPLOYER_EMAIL" --project "$PROJECT"; then
  gcloud iam service-accounts create "$DEPLOYER" --project "$PROJECT" \
    --display-name "ANPR hub deployer (GitHub Actions)" >/dev/null
fi

# Only main of this one repository may act as the deployer.
gcloud iam service-accounts add-iam-policy-binding "$DEPLOYER_EMAIL" --project "$PROJECT" \
  --member "$PRINCIPAL" --role roles/iam.workloadIdentityUser >/dev/null

# Least privilege: only anpr- functions and services, the hub bucket, and acting as two accounts.
FUNCTION_CONDITION="expression=resource.name.startsWith('projects/${PROJECT}/locations/${REGION}/functions/anpr-'),title=anpr-functions-only"
SERVICE_CONDITION="expression=resource.name.startsWith('projects/${PROJECT}/locations/${REGION}/services/anpr-'),title=anpr-services-only"
gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:${DEPLOYER_EMAIL}" \
  --role roles/cloudfunctions.developer --condition "$FUNCTION_CONDITION" --quiet >/dev/null
# Asking for an upload link is checked against the folder of all functions, not one function,
# so the name condition cannot cover it (nor the operation it returns). A tiny custom role
# grants only those two permissions.
# `gcloud functions deploy` checks which services are on and which account builds the source.
for role in roles/serviceusage.serviceUsageViewer roles/cloudbuild.builds.editor; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:${DEPLOYER_EMAIL}" \
    --role "$role" --condition=None --quiet >/dev/null
done

# `gcloud functions deploy` also reads the project record to learn its number.
if ! exists gcloud iam roles describe anprProjectReader --project "$PROJECT"; then
  gcloud iam roles create anprProjectReader --project "$PROJECT" \
    --title "ANPR read the project record" --permissions resourcemanager.projects.get >/dev/null
fi
gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:${DEPLOYER_EMAIL}" \
  --role "projects/${PROJECT}/roles/anprProjectReader" --condition=None --quiet >/dev/null
if ! exists gcloud iam roles describe anprFunctionUploader --project "$PROJECT"; then
  gcloud iam roles create anprFunctionUploader --project "$PROJECT" \
    --title "ANPR function source upload" \
    --permissions cloudfunctions.functions.generateUploadUrl,cloudfunctions.operations.get >/dev/null
fi
# keep an existing role in step with this list
gcloud iam roles update anprFunctionUploader --project "$PROJECT" \
  --permissions cloudfunctions.functions.generateUploadUrl,cloudfunctions.operations.get >/dev/null
gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:${DEPLOYER_EMAIL}" \
  --role "projects/${PROJECT}/roles/anprFunctionUploader" --condition=None --quiet >/dev/null
gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:${DEPLOYER_EMAIL}" \
  --role roles/run.admin --condition "$SERVICE_CONDITION" --quiet >/dev/null
gcloud storage buckets add-iam-policy-binding "gs://${BUCKET}" \
  --member "serviceAccount:${DEPLOYER_EMAIL}" --role roles/storage.objectAdmin --quiet >/dev/null
for target in "$API_SA_EMAIL" "$BUILD_SA_EMAIL"; do
  gcloud iam service-accounts add-iam-policy-binding "$target" --project "$PROJECT" \
    --member "serviceAccount:${DEPLOYER_EMAIL}" --role roles/iam.serviceAccountUser >/dev/null
done

echo "workload_identity_provider: projects/${NUMBER}/locations/global/workloadIdentityPools/${POOL}/providers/${PROVIDER}"
echo "service_account: ${DEPLOYER_EMAIL}"
