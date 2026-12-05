# 15. Training hub runbook (as built, 2026-12-04)

This is what exists and how to use it. Earlier documents describe the plan; where they differ, this one is what runs.

## What runs where

| Part | Where | Notes |
|---|---|---|
| Dashboard and API | Cloud Function `anpr-hub` (gen2) in `lh-jss`, `asia-south1`. URL: `https://anpr-hub-fjpq6txaga-el.a.run.app` | One address serves both. Scales to zero. Access token in Secret Manager `anpr-hub-api-token`. |
| Images, models, run logs | Bucket `gs://anpr-hub-lh-jss` (`images/`, `models/`, `runs/<job>/vm.log`, `releases/<id>/`) | Images were copied from `tmsvideo`; the originals are untouched. |
| Records (images, models, jobs) | Firestore database `anpr-hub` | |
| Jobs (ingest, prelabel, train) | A spot VM named `anpr-job-<id>`, started by the hub, deletes itself | L4 first, then T4, zones `-b` then `-a`. Hard limit by `max-run-duration`. |
| CI and deploy | GitHub Actions on `dharmendrashah/anpr` | Every green push to `main` redeploys the function. No stored keys (Workload Identity Federation). |

## How to use it

1. Get the token: `gcloud secrets versions access latest --secret anpr-hub-api-token --project lh-jss`. Open the URL and paste it.
2. **Review**: pick the queue "To review (least sure first)". Dashed boxes are the AI's. Enter accepts, `s` skips, `u` marks unusable, Delete removes the selected box, keys 1 and 2 choose the class for a new box. A person's review is final.
3. **Golden set**: in the "Reviewed" queue, add images to the golden set. Aim for 200 or more varied images. Until it exists no model can be promoted.
   The AI draws plate boxes only on truck fronts (a plate elsewhere is dropped). Boxes under 50% confidence, or a plate that is not on the truck, show in red; "Remove doubtful boxes" deletes them in one tap.
4. **Training** page: start a job (one at a time). Train jobs fine-tune the current champion of a task on every trusted image (human-reviewed or auto-accepted) and register a **candidate**.
5. With a golden set, the train job measures the candidate and the champion on it. **Promote** only works when the candidate beats the champion by the gate's rules; the reasons are shown when it does not.

## Jobs

| Job | What it does | Runs on |
|---|---|---|
| Import images | Adds new frames from storage (safe to repeat) | CPU VM, minutes |
| AI pre-label | The current champions propose boxes; plates off the truck are dropped; clean, confident images are auto-accepted | spot GPU, about 10 min |
| Tidy labels | Re-applies the plate-on-truck rule to stored labels; never touches reviewed images | CPU VM, minutes |
| Train a model | Fine-tunes the champion on every trusted image and registers a candidate | spot GPU, 10 to 20 min |

## Command line (for the engineer)

```
export ANPR_GCP_TOKEN=$(gcloud auth print-access-token)
uv run anpr-ml register-baseline --task plate --weights <file.pt>
uv run anpr-ml enqueue --kind prelabel --params '{"device": "0", "auto_accept_min_confidence": 0.7}'
uv run anpr-ml launch --job-id <id> --release $(./scripts/release.sh)
```

## Infrastructure scripts

- `infra/gcp/bootstrap.sh`: bucket, Firestore, service accounts, secrets (idempotent).
- `infra/gcp/github_wif.sh`: Workload Identity Federation and the deployer account.
- `infra/gcp/deploy_hub.sh`: build and deploy the function (`FIRST_DEPLOY=1` only the first time).

## Known limits

- The first candidate models are trained on AI-proposed labels. They are fine for checking the pipeline, not for production.
- Pre-labelling uses the previous models, so their blind spots are copied into the "auto-accepted" labels. The audit queue (10% of auto-accepted images) exists to catch this; review it.
- Spot GPU capacity in `asia-south1` is not guaranteed. If both zones and both GPU types are full, the job is marked failed with the reason and can be started again later.
- Authentication is one shared token. Google sign-in is the planned replacement.
- The AGPL licence of Ultralytics is flagged for legal review (decision U1).
