# AGENTS.md: rules for every session in this repository

Read this file, `.docs/00-current-scope-and-decisions.md` and `.docs/overnight-status.md` before doing anything. These rules apply to every change, including unattended work.

## Principles (always)

**KISS.** Build the simplest thing that works. One obvious way to do each thing. Prefer plain functions and small classes over frameworks and clever patterns. If a reviewer needs a diagram to follow a function, simplify it.

**YAGNI.** Build only what the current step needs. No speculative options, config flags, plugin points or abstractions "for later". Abstract on the third real use, not the first. Delete code that is not used. Parked features (see document 00) stay parked.

**SOLID, applied with judgement.**
- *Single responsibility:* one reason to change per module. Parse, decide and perform I/O in separate functions.
- *Open/closed:* add behaviour by adding a new implementation of an existing interface, not by editing a growing `if` chain.
- *Liskov:* every implementation of an interface behaves the same from the caller's side (fakes included).
- *Interface segregation:* small interfaces named after what the caller needs (`ObjectStore`, `Detector`), not what the vendor offers.
- *Dependency inversion:* business logic depends on small interfaces; Google Cloud, Ultralytics and the file system sit behind adapters that are injected. This is what makes the logic testable without the cloud.

**Clean and safe.**
- Strict types everywhere: Python `mypy --strict`, TypeScript `strict` plus `noUncheckedIndexedAccess`. No `Any`, no `as` casts, no `# type: ignore` without a one-line reason.
- Validate every input at the boundary (pydantic in Python, zod in TypeScript). Inside the boundary, trust the types.
- Errors are explicit: no bare or broad `except`, no swallowed errors, no `print` for diagnostics (use logging). Fail early with a clear message.
- Every network call has a timeout. Retries are bounded and only for idempotent calls.
- Make operations idempotent so a retry or a rerun cannot duplicate or corrupt data.
- No secrets in code, tests, logs, images or commits. Secrets come from Secret Manager or environment variables. Never print a token.
- Names say what things are. Functions are short. Comments explain *why*, not *what*.
- Least privilege: each service account gets only the roles it needs.

## Testing (non-negotiable)

- **Tests ship with the code, in the same commit.** For logic, write the failing test first, then the code.
- **Pyramid:** many fast unit tests (no network, no clock, no randomness without a seed), contract tests at every boundary (API request/response shapes, the label format, the backend contract), a few integration tests that use fakes for Google Cloud, and a manual smoke test for anything that needs real cloud or GPU.
- **Each bug gets a regression test** and an entry in `.docs/lessons-learned.md`. Before writing new code, skim that file and do not repeat a recorded mistake.
- **Test the unhappy paths:** bad input, missing files, timeouts, duplicates, retries, permissions, empty data.
- **CI must be green before a push to `main`:** lint, strict type check, tests, and a coverage floor of 80% on core logic. A failing check is fixed, not skipped or deleted.
- Never fake a result: if something could not be verified (for example a real GPU run), say so in the status file.

## Monorepo

- `packages/anpr-core`: pure Python domain (models, interfaces, rules). No cloud or ML imports.
- `apps/ml`: Python jobs that need Ultralytics (pre-label, export, train, evaluate). Heavy dependencies live only here.
- `apps/hub`: Python HTTP API (Cloud Functions). Depends on core, never on Ultralytics.
- `apps/web`: React and TypeScript dashboard.
- `infra/`: cloud bootstrap and CI helpers. `tools/`: one-off scripts. `.docs/`: documentation.
- Language choice per app, for the job: Python where the ML and the data live, TypeScript where the browser lives. The API contract has **one source of truth** (the Python models) and the TypeScript types are generated from it.
- Python uses `uv`, TypeScript uses `pnpm`. Dependencies are pinned by lock files. Add a dependency only when it removes more code than it adds.

## Git and delivery

- Small commits, conventional messages (`feat:`, `fix:`, `test:`, `docs:`, `ci:`, `chore:`), tests in the same commit.
- Run `./scripts/check.sh` before every push: it runs the same steps as CI in a clean environment. Push to `main` only when it passes. CI repeats it.
- Never commit `.creds/`, `.data/`, model weights, datasets, `.env` files or any secret.

## Cloud rules (project `lh-jss`)

- Create **only new resources prefixed `anpr-`**. Never modify or read-write the existing backend, `tmsvideo` recordings, the VM `h-mdm`, or Cloud SQL `jss-development-db`.
- Spend cap about **USD 30** for the first night. **Spot** GPUs only, and every VM deletes itself after its job. Keep a ledger of what was created and its estimated cost in `.docs/overnight-status.md`. Stop creating paid resources when the ledger reaches the cap.
- Prefer region `asia-south1` (the data is there).
- Before anything destructive or outside these rules, stop and record a question in the status file instead of guessing.

## Unattended work

- Keep `.docs/overnight-status.md` current: what is done, what is next, what is running, the cost ledger, and open questions for the human.
- Do the next unchecked task. Finish it with tests before starting another. Do not start work that cannot be finished and verified safely; leave a clear note instead.
- A task is done only when its tests pass, CI is green and the result is recorded in the status file.

## Urgent contact (WhatsApp)

The human asked to be messaged when something urgent needs a decision. Use `uv run python tools/notify_human.py "<one line, max 140 chars>"`. The endpoint and number are in `.creds/notify.json` and must never be committed or printed.

Send a message **only** when:
- a decision from the human blocks all remaining work, or
- the spend ledger reaches the cap or an unexpected charge appears, or
- a secret may have been exposed, or something touched a resource outside the `anpr-` rules, or
- a cloud job or VM did not clean up and may keep costing money, or
- production might be affected.

Never send for routine progress, a fixable CI failure, or a question that can wait until morning (put those in the status file). Write the reason, not a secret. The tool sends at most one message every 30 minutes; do not use `--force` unless something is actively harmful. After sending, note it in the status file.
