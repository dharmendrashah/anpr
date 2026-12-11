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
2. **Review**: the page is a table with queue tabs (To review, AI audit, Reviewed and the others), filters for gate, rear box and search, and 25 images a page. Everything you pick is in the address, so a link opens the same list. Click a row, or press Enter on it, to open the image in a popup; Next, Previous and a save move through the list, and the popup itself has a link (`?open=<id>`). Dashed boxes are the AI's. Enter accepts, `s` skips, `u` marks unusable, Delete removes the selected box, keys 1 and 2 choose the class for a new box. A person's review is final.
   **Fixing a mistake:** press **Back** (or `b`) to return to the image you just decided; it opens with the boxes you saved, ready to edit and accept again. Older decisions of the session can be stepped back through one at a time. To undo a decision completely, open the image from the **Reviewed**, **Golden set**, **Auto-accepted** or **Rejected** queue (newest decision first) and press **Send back to review**: the human boxes are cleared and it returns to "To review" with the AI's proposals.
   **Plate number:** each accepted image needs the plate number typed, or the "Cannot be read" tick. The plate is shown enlarged; the box is prefilled with what the device read (often right in the digits, often wrong in the letters), so a good one is one Enter key. The queue "Reviewed, plate number missing" lists images reviewed before this existed. This text is what the plate reader will be trained on (document 16).
3. **Golden set**: in the "Reviewed" queue, add images to the golden set. Aim for 200 or more varied images. Until it exists no model can be promoted.
   The AI draws plate boxes only on truck fronts (a plate elsewhere is dropped). Boxes under 50% confidence, or a plate that is not on the truck, show in red; "Remove doubtful boxes" deletes them in one tap.
4. **Training** page: start a job. Training jobs for different models (plate, truck front, reader) can run together; every other job runs alone. Train jobs fine-tune the current champion of a task on every trusted image (human-reviewed or auto-accepted) and register a **candidate**.
5. With a golden set, the train job measures the candidate and the champion on it. **Promote** only works when the candidate beats the champion by the gate's rules; the reasons are shown when it does not.

## Training time

The Training page shows a running job with a bar, the epoch, the pace, time left and the expected finish clock time, and gives an estimate before you start. Measured on 2026-12-05: the plate model (40 epochs, about 1,900 training images, spot T4) took 17 minutes in all: about 4 minutes to start the machine and prepare the data, about 20 seconds per epoch, about 2 minutes to measure on the golden set and save.

## Jobs

| Job | What it does | Runs on |
|---|---|---|
| Import images | Adds new frames from storage (safe to repeat) | CPU VM, minutes |
| AI pre-label | The current champions propose boxes; plates off the truck are dropped; clean, confident images are auto-accepted | spot GPU, about 10 min |
| Tidy labels | Re-applies the plate-on-truck rule to stored labels; never touches reviewed images | CPU VM, minutes |
| Train a detector | Fine-tunes the champion on every trusted image and registers a candidate | spot GPU, 10 to 20 min |
| Train the plate reader (OCR) | Teaches the reader from the typed plate numbers and measures it on the typed golden plates (document 16) | spot GPU, a few minutes plus start-up |

## Which vehicle counts, and motion blur (measured 2026-12-05)

**One vehicle per frame.** The vehicle that matters is the one nearest the camera on the weighbridge: the largest truck front. In 2,531 real frames the near vehicle covers 4% to 26% of the frame (median 16%); trucks far behind it cover 0.4% to 2%, even when the detector is 88 to 96% sure of them, so confidence cannot be used. Rule (code: `anpr_core.front_rules`): keep the largest truck front and only plates on it; if even the largest is under 3% of the frame it is too far and the image is rejected. The review screen shows other trucks in red and accepts an image only with exactly one truck front. **The device must apply the same rule at run time** (pick the largest truck box, ignore the rest).

**Motion blur.** In a sample of 150 plates, about 11% are smeared beyond reading and about 17% are blurry. Findings:
- Classical deblurring (Wiener deconvolution with a searched motion kernel) was tried on the worst plates. It raises the sharpness number but produces noise and ringing; nothing became readable. The detail was never recorded, so software cannot restore it.
- A simple sharpness score (Laplacian variance) is **not** a reliable readability test: readable plates score as low as 120 and overexposed smears score 300 to 500. Edge strength across the plate relative to its contrast separates better (smeared about 0.5 to 1.0, readable mostly 1.2 to 2.5) but still overlaps, so it is good for ranking frames of the same vehicle, not for rejecting images.
- The same truck (plate 8747) appears in two frames, one smeared and one sharp. Choosing the best of several frames of each vehicle is the effective software fix.
- The effective fix is at the camera: a short exposure (about 1/1000 s or faster), enough light or infrared, a higher frame rate, and a trigger from the weighbridge sensor.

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
