# Lifecycle ANPR: design documentation

Status: **design in review, no code written yet. Scope narrowed to the ANPR job: read the front vehicle's plate with high accuracy, confirm with the backend, hand over to the hardware controller (document 00).** Updated after reading the existing `anpr-detections`, `anpr` and `backend` code, the `.creds/` folder, the footage bucket and the weighbridge databases in `.data/`, and after the client's decisions on the 5-day trial, the deferred controller changes and the image route.
Last updated: 2026-12-04.

This folder is the single source of truth for what we are building and why. Read the documents in order. Each one stands on its own, and each links to the diagram page that matches it.

| # | Document | What it answers |
|---|---|---|
| 00 | [Current scope and decisions](00-current-scope-and-decisions.md) | **Start here.** The narrowed job, the accuracy programme, and my answers to the open questions |
| 01 | [Product and scope](01-product-and-scope.md) | What are we building, for which site, what does success mean, what is out of scope |
| 02 | [System architecture](02-system-architecture.md) | Which services exist, where they run, how they talk, how Docker fits |
| 03 | [Monorepo and engineering standards](03-monorepo-and-engineering-standards.md) | Repository layout, strict typing rules, contracts, CI |
| 04 | [ANPR models and pipeline](04-anpr-models-and-pipeline.md) | Detection, front/rear filter, OCR, Oman plate rules, scoring |
| 05 | [Edge gate runtime](05-edge-gate-runtime.md) | The per-gate hardware, the 500 ms budget, offline behaviour, barrier and light control |
| 06 | [Continuous learning](06-continuous-learning.md) | How the models improve without a software release |
| 07 | [Dashboard and API](07-dashboard-and-api.md) | Frontend pages, user roles, API surface, realtime events |
| 08 | [Data model and retention](08-data-model-and-retention.md) | Entities, storage, privacy and retention |
| 09 | [Testing and validation](09-testing-and-validation.md) | Golden set, benchmark spike, test layers, acceptance criteria |
| 10 | [Roadmap, risks and open questions](10-roadmap-risks-open-questions.md) | Build order, what could go wrong, what still needs an answer |
| 11 | [Gulf plate regions](11-gulf-plate-regions.md) | Plate layouts for Oman, the UAE, Saudi Arabia, Kuwait, Qatar and Bahrain, and what they require from the pipeline |
| 12 | [Footage bootstrap](12-footage-bootstrap.md) | What the footage bucket holds, and how it becomes the first dataset, golden set and replay set |
| 13 | [Existing systems and integration](13-existing-systems-and-integration.md) | The existing detect service, hardware controller, backend, models and credentials, and how the new design connects to them |
| 14 | [Docker and deployment](14-docker-and-deployment.md) | Images, Compose files, secrets, builds and releases for every app |

**Start here for the running system:** [15 Training hub runbook](15-training-hub-runbook.md).

## Diagrams

All diagrams are in one draw.io file: [`anpr-model-design.drawio`](anpr-model-design.drawio). Open it at app.diagrams.net or in the draw.io desktop app.

| Page | Title | Used in |
|---|---|---|
| 1 | ANPR pipeline | 04 |
| 2 | OCR detail | 04 |
| 3 | Self-improvement loop | 06 |
| 4 | Per-gate setup | 02, 05 |
| 5 | Auto-train, no new release | 06 |
| 6 | 500 ms budget (Orin Nano) | 05 |
| 7 | Offline + online data flywheel | 06 |

The diagrams predate some later decisions (listed in the decision log in document 01), in particular the **backend verification step** (D13), the **permissive detector** (D12) and the **edge-only 500 ms scope** (D14). Where a diagram and a document disagree, **the document wins** and the diagram should be updated.

## Conventions used in these documents

- **Decided** means the user confirmed it. **Assumed** means I chose a default that still needs confirmation. **Open** means a question with no answer yet.
- Numbers for latency and accuracy are planning estimates until measured on real hardware (see document 09).
