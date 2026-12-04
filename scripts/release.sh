#!/usr/bin/env bash
# Build the three wheels the worker VMs install and upload them to the hub bucket.
# Prints the release id to pass to `anpr-ml launch --release`.
set -euo pipefail
cd "$(dirname "$0")/.."

BUCKET="${BUCKET:-anpr-hub-lh-jss}"
RELEASE="$(git rev-parse --short=10 HEAD)"
if ! git diff --quiet HEAD --; then
  RELEASE="${RELEASE}-dirty$(date +%H%M%S)"  # uncommitted changes get their own folder
fi

rm -rf dist && mkdir dist
for package in anpr-core anpr-gcp anpr-ml; do
  uv build --package "$package" --wheel --out-dir dist >/dev/null
done
gcloud storage cp dist/*.whl "gs://${BUCKET}/releases/${RELEASE}/" >/dev/null
echo "$RELEASE"
