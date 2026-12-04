# 03. Monorepo and engineering standards

> **Scope status (see document 00):** in scope for the apps that exist now (the edge service, evaluation tool, trainer, mocks, footage job). `apps/web` and `apps/api` are parked.

## Repository layout

One repository holds everything. The planned layout:

```text
lifecycle-anpr/
  apps/
    web/              React + TypeScript dashboard
    api/              Node.js + TypeScript central API
    edge-runtime/     Python edge runtime for the Jetson Orin Nano
    central-worker/   Python worker for files, replay, teacher verification, dataset builds
    trainer/          Python GPU training and evaluation jobs
    mock-backend/     Test double for the backend vehicle-details API (development and CI)
    mock-controller/  Test double for the hardware controller (development and CI)
    footage-sync/     One-off job that copies footage from the cloud bucket (document 12)
  packages/
    contracts/        Single source of truth for all message and API shapes (TypeScript schemas)
    contracts-py/     Python models generated from the contracts (never edited by hand)
    anpr-core/        Python library: pipeline stages, plate rules, voting, scoring
    anpr-eval/        Python evaluation harness and command-line tool
    ui-kit/           Shared React components built on shadcn/ui (only if web grows a second consumer)
  infra/
    compose/          Docker Compose files: dev, central, edge, bench (document 14)
    provisioning/     Host scripts for a Jetson: power mode, clocks, time sync, directories
  tools/              Code generation, benchmark and maintenance scripts
  docs/               This documentation
```

Rules for the layout:

- `apps` are deployable. `packages` are libraries and must not import from `apps`.
- `anpr-core` is shared by the edge runtime, the central worker and the evaluation tool, so a plate is read **identically** everywhere. This is what makes offline evaluation trustworthy.
- `contracts` is the only place a message shape is defined by hand.

## Bringing in the existing code

`apps/edge-runtime` starts from the existing `anpr-detections` repository (decision D17), brought in with its history. The intake follows these rules:

- **The behaviour is kept first, the structure second.** Its existing tests (about 295) are brought across and must keep passing before any refactoring.
- **Strict typing is added module by module,** starting with the modules that cross a boundary (configuration, the hand-over and verification clients, the audit database). Third-party training and inference libraries that have no type information are wrapped behind small typed interfaces, so the rest of the code stays strict.
- **The Python version follows the device.** The Jetson runs Python 3.10 on JetPack 6, so the edge app and the shared library are checked against 3.10. Other Python apps may use a newer version but must not use features the edge cannot run in shared code.
- **Ultralytics is removed from the production path** (decision D12). The existing models and code remain useful as a baseline and as a teacher for labeling (document 13).
- The hardware controller (`anpr`) and the backend are **separate repositories** and are not moved into this monorepo. They are reached only through their HTTP contracts, which are copied into `packages/contracts` and tested against the mocks.

## Tooling

| Area | Tool |
|---|---|
| JavaScript and TypeScript workspaces | pnpm workspaces, with Turborepo for cached builds and tests |
| Python workspaces and dependencies | uv workspaces, with a locked environment per app |
| Cross-language tasks | A top-level task runner (Make or just) with one command per common action |
| Containers | Docker and Docker Compose; buildx for the arm64 edge image (document 14) |
| CI | Runs every check below on every change; merging is blocked on any failure |

## Strict typing policy

Strict typing is a requirement for **all** code.

### Python

- Type checker in strict mode (mypy `--strict` or pyright strict; one is chosen and used everywhere).
- No `Any` except at a documented boundary, with a comment explaining why. No untyped function definitions.
- Data crossing a boundary (API, files, config, queue, database) is a validated Pydantic v2 model, never a loose dictionary.
- Linting and formatting with Ruff, with a broad rule set enabled. Docstrings only where they explain something non-obvious.
- Tests with pytest; test code is also type checked.

### TypeScript (Node and React)

- `strict` turned on, plus `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes` and `noImplicitOverride`.
- ESLint with typescript-eslint in its strict, type-checked configuration. `any` and non-null assertions are errors.
- Runtime validation with Zod at every boundary: HTTP bodies, query strings, environment variables, WebSocket messages, anything read from disk or the database.
- No type casts to silence the compiler; fix the type instead.
- Tests with Vitest (Node and React) and Playwright for end-to-end flows.

## Contracts: one definition, both languages

The edge (Python) and the API (Node) must agree exactly on message shapes.

1. Shapes are defined once in `packages/contracts` (Zod schemas).
2. A generation step produces JSON Schema and an OpenAPI document.
3. Another generation step turns the JSON Schema into the Pydantic models in `packages/contracts-py`.
4. CI regenerates both outputs and fails if the committed copies differ. Nobody edits generated files.
5. Every contract carries a version. A breaking change needs a new version and a migration plan, because edge devices may run an older runtime for a while.

## Quality gates in CI

Every change must pass all of these:

1. Formatting and lint, Python and TypeScript.
2. Strict type check, Python and TypeScript.
3. Unit tests.
4. Contract regeneration check (generated files unchanged).
5. Container image builds for every app, including the arm64 edge image.
6. Integration tests against the Compose stack (database, object store, API, a simulated edge).
7. For changes to `anpr-core` or models: the evaluation harness on the golden set, with a regression threshold.

## Version control and releases

- Trunk-based development: short-lived branches, review before merge.
- Conventional commit messages.
- A **software release** is a tagged version that produces container images for each app. Releases are rare and deliberate.
- A **model release** is not a software release. It is a registry entry (see document 06). Keeping these separate is a core design rule.
- The edge runtime declares which contract versions and which model contract it supports, and refuses a model or config it cannot run.

## Where the edge language question stands

The Orin Nano latency budget is tight (document 05). The plan is to write the edge runtime in Python, with the heavy work (decode, preprocessing, inference) done by native components: hardware decode through GStreamer or DeepStream, TensorRT for the models, and GPU preprocessing. Python only wires these together and handles decisions.

If the benchmark spike (document 09) shows Python cannot meet the budget, a small native component for the hot path is the fallback. That would be an explicit, reviewed exception to the Python-plus-Node-plus-React rule, so it is flagged here as a risk (R3 in document 10) rather than decided.
