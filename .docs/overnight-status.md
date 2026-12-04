# Overnight status

Updated by whoever works on the repo last. Read `AGENTS.md` first.

## Mission

Step 1 is the **cloud training hub**: train the YOLO detector from the previous model and the existing data with **human or AI in the loop**, label in a dashboard, deploy on GCP Cloud Functions, with CI/CD.

## Decisions (from the client, 2026-12-04)

| # | Decision |
|---|---|
| U1 | Use Ultralytics YOLO and fine-tune from the previous model. This reverses D12; the AGPL question stays flagged for legal. Keep the trainer and detector behind interfaces. |
| U2 | GCP project `lh-jss`, new resources prefixed `anpr-` only, about USD 30 cap, spot GPUs, VMs delete themselves. Region `asia-south1`. |
| U3 | Push to `main` on `github.com/dharmendrashah/anpr`. CI/CD with GitHub Actions. |
| U4 | Work unattended overnight with wake-ups every 30 minutes until about 07:00 IST, then stop. |
| U6 | Urgent contact: WhatsApp via `tools/notify_human.py` (config in `.creds/notify.json`), only for blocking decisions, budget or security issues. Rules in `AGENTS.md`. |
| U5 | Engineering rules in `AGENTS.md`: SOLID, KISS, YAGNI, tests with every change, lessons-learned log. |

## Environment facts

- Laptop disk is nearly full (about 29 GB free): keep heavy data and training in the cloud.
- gcloud is logged in as the client's account on `lh-jss`. Billing is enabled. APIs enabled include Cloud Functions, Run, Build, Artifact Registry, Scheduler, Pub/Sub, Eventarc, Compute. Firestore and Secret Manager may need enabling.
- GPU quota in `asia-south1`: L4 16, T4 8, V100 8, A100 16.
- Existing, **do not touch**: backend service `jss-linqhaul`, VM `h-mdm`, Cloud SQL `jss-development-db`, buckets `tmsvideo` (read, plus the `images/` prefix the devices write to), `jss-qc`, `gcf-*`.
- Device images already uploaded to `gs://tmsvideo/images/sohar/`: wb1-right 3,039 files, wb2-right 1,084 files (still uploading; wb1-left and wb2-left not yet).
- Deep Learning VM image families: `common-cu129-ubuntu-2204-nvidia-580`, `pytorch-2-9-cu129-ubuntu-2204-nvidia-580`.
- Tools present: gcloud, docker (7.7 GB), node 25, pnpm, uv, python 3.11/3.13/3.14, gh (logged in as dharmendrashah).

## Plan

- [x] T0 Rules: `AGENTS.md`, `.docs/lessons-learned.md`, this file
- [x] T1 Python workspace + `packages/anpr-core` (pure domain with tests): boxes, YOLO label format, splits without leakage, triage, auto-accept rule, promotion gate. 80 tests, 100% coverage on core, ruff and mypy strict clean. Pushed (commit 11cbe6e); CI queued.
- [ ] T2 `apps/ml`: Ultralytics adapters (pre-label, export dataset, train, evaluate) behind interfaces, CLI, tests with fakes, local CPU smoke test on real images
- [ ] T3 GCP bootstrap script (idempotent) and run it: bucket, Firestore, service accounts, secret, Workload Identity for GitHub
- [ ] T4 `apps/hub`: HTTP API (Cloud Function) with Firestore and GCS adapters, tests with fakes, deploy
- [ ] T5 `apps/web`: dashboard (review queue with box editor, datasets, training, models), tests, served by the hub
- [ ] T6 CI/CD: GitHub Actions (checks, build, deploy)
- [ ] T7 Real end-to-end run: import baseline models and images, pre-label, build dataset, train on a spot GPU, evaluate, register as candidate
- [ ] T8 Documentation updates

## Running now

- Scheduled wake-up job `aut_240fb54c0001xh09Omj3aDEeKo`, every 30 minutes until 2026-12-05 07:00 IST.

No cloud jobs yet.

## Cloud resources created (ledger)

| Resource | Created | Est. cost | Delete when |
|---|---|---|---|
| (none yet) | | | |

Estimated spend so far: USD 0. Cap: USD 30.

## Open questions for the human

None yet.

## Notes

- An end-to-end run tonight cannot include real human review, so the first candidate model is trained on AI-proposed labels. It is registered as a **candidate** and cannot be promoted until a human-reviewed golden set exists (the promotion gate enforces this).
