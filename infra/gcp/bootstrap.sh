#!/usr/bin/env bash
# Create the cloud resources of the ANPR training hub. Safe to run again: existing things are kept.
#
# Everything is prefixed `anpr-` and lives in project lh-jss, region asia-south1. Nothing that
# already exists in the project (backend, tmsvideo recordings, VM h-mdm, Cloud SQL) is modified.
#
#   ./infra/gcp/bootstrap.sh            create or verify everything
#   DRY_RUN=1 ./infra/gcp/bootstrap.sh  print the commands without running them
set -euo pipefail

PROJECT="${PROJECT:-lh-jss}"
REGION="${REGION:-asia-south1}"
BUCKET="anpr-hub-lh-jss"
DATABASE="anpr-hub"
API_SA="anpr-hub-api"
TRAINER_SA="anpr-trainer"
TOKEN_SECRET="anpr-hub-api-token"
ULTRALYTICS_SECRET="anpr-ultralytics-api-key"
DRY_RUN="${DRY_RUN:-0}"

API_SA_EMAIL="${API_SA}@${PROJECT}.iam.gserviceaccount.com"
TRAINER_SA_EMAIL="${TRAINER_SA}@${PROJECT}.iam.gserviceaccount.com"

log() { printf '%s\n' "$*"; }

run() {
  if [[ "$DRY_RUN" == "1" ]]; then
    log "[dry-run] $*"
  else
    "$@"
  fi
}

# Like run, but hides the command's own output (the dry-run line is still shown).
run_quiet() {
  if [[ "$DRY_RUN" == "1" ]]; then
    log "[dry-run] $*"
  else
    "$@" >/dev/null
  fi
}

exists() { "$@" >/dev/null 2>&1; }

ensure_apis() {
  log "APIs"
  run gcloud services enable \
    firestore.googleapis.com secretmanager.googleapis.com iamcredentials.googleapis.com \
    sts.googleapis.com cloudresourcemanager.googleapis.com compute.googleapis.com \
    cloudfunctions.googleapis.com run.googleapis.com cloudbuild.googleapis.com \
    artifactregistry.googleapis.com --project "$PROJECT"
}

ensure_bucket() {
  log "Bucket gs://${BUCKET}"
  if exists gcloud storage buckets describe "gs://${BUCKET}" --project "$PROJECT"; then
    log "  exists"
  else
    run gcloud storage buckets create "gs://${BUCKET}" --project "$PROJECT" \
      --location "$REGION" --uniform-bucket-level-access --public-access-prevention
  fi
}

ensure_firestore() {
  log "Firestore database ${DATABASE}"
  if exists gcloud firestore databases describe --database "$DATABASE" --project "$PROJECT"; then
    log "  exists"
  else
    run gcloud firestore databases create --database "$DATABASE" --location "$REGION" \
      --type firestore-native --project "$PROJECT"
  fi
}

ensure_service_account() {
  local name="$1" description="$2"
  log "Service account ${name}"
  if exists gcloud iam service-accounts describe "${name}@${PROJECT}.iam.gserviceaccount.com" \
    --project "$PROJECT"; then
    log "  exists"
  else
    run gcloud iam service-accounts create "$name" --display-name "$description" \
      --project "$PROJECT"
  fi
}

grant_project_role() {
  local member="$1" role="$2"
  run_quiet gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:${member}" \
    --role "$role" --condition=None --quiet
}

# Compute admin, but only over instances whose name starts with `anpr-`.
grant_scoped_compute_admin() {
  local member="$1"
  local condition="title=anpr-instances-only,expression=resource.type != 'compute.googleapis.com/Instance' || resource.name.extract('/instances/{name}').startsWith('anpr-')"
  run_quiet gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:${member}" \
    --role roles/compute.instanceAdmin.v1 --condition="$condition" --quiet
}

ensure_iam() {
  log "IAM"
  for member in "$API_SA_EMAIL" "$TRAINER_SA_EMAIL"; do
    grant_project_role "$member" roles/datastore.user
    grant_project_role "$member" roles/logging.logWriter
    run_quiet gcloud storage buckets add-iam-policy-binding "gs://${BUCKET}" \
      --member "serviceAccount:${member}" --role roles/storage.objectAdmin --quiet
  done
  # The hub asks a Gemini model on Vertex AI to suggest what a plate says.
  grant_project_role "$API_SA_EMAIL" roles/aiplatform.user
  grant_scoped_compute_admin "$API_SA_EMAIL"
  grant_scoped_compute_admin "$TRAINER_SA_EMAIL"
  # The API may start VMs that run as the trainer account, and sign image URLs as itself.
  run_quiet gcloud iam service-accounts add-iam-policy-binding "$TRAINER_SA_EMAIL" \
    --member "serviceAccount:${API_SA_EMAIL}" --role roles/iam.serviceAccountUser \
    --project "$PROJECT" --quiet
  run_quiet gcloud iam service-accounts add-iam-policy-binding "$API_SA_EMAIL" \
    --member "serviceAccount:${API_SA_EMAIL}" --role roles/iam.serviceAccountTokenCreator \
    --project "$PROJECT" --quiet
}

ensure_secret() {
  local name="$1" accessor="$2"
  log "Secret ${name}"
  if exists gcloud secrets describe "$name" --project "$PROJECT"; then
    log "  exists"
  else
    run gcloud secrets create "$name" --replication-policy automatic --project "$PROJECT"
  fi
  run_quiet gcloud secrets add-iam-policy-binding "$name" --project "$PROJECT" \
    --member "serviceAccount:${accessor}" --role roles/secretmanager.secretAccessor \
    --quiet
}

# Create the dashboard token once. The value is never printed.
ensure_token_value() {
  if exists gcloud secrets versions describe latest --secret "$TOKEN_SECRET" --project "$PROJECT"; then
    log "  token already set"
    return
  fi
  if [[ "$DRY_RUN" == "1" ]]; then
    log "[dry-run] generate a random token and store it in ${TOKEN_SECRET}"
    return
  fi
  openssl rand -hex 24 | gcloud secrets versions add "$TOKEN_SECRET" --data-file=- \
    --project "$PROJECT" >/dev/null
  log "  token created (read it with: gcloud secrets versions access latest --secret ${TOKEN_SECRET})"
}

main() {
  log "Project ${PROJECT}, region ${REGION}"
  [[ "$DRY_RUN" == "1" ]] && log "(dry run: nothing will be changed)"
  ensure_apis
  ensure_bucket
  ensure_firestore
  ensure_service_account "$API_SA" "ANPR hub API (Cloud Function)"
  ensure_service_account "$TRAINER_SA" "ANPR hub training VMs"
  ensure_iam
  ensure_secret "$TOKEN_SECRET" "$API_SA_EMAIL"
  ensure_token_value
  ensure_secret "$ULTRALYTICS_SECRET" "$TRAINER_SA_EMAIL"
  log "Done."
}

main "$@"
