# 08. Data model and retention

> **Scope status (see document 00):** the retention rules apply now. The central data model is parked until a central tier is built; the edge keeps its local audit database.

This describes the entities and rules in words. The exact schema is produced during implementation planning.

## Entities

### Sites and equipment

| Entity | Key fields | Notes |
|---|---|---|
| Gate | id, name, position, enabled, region settings, trigger zone, thresholds, model pointers | 11 gates |
| Camera | id, gate, stream address, resolution, frame rate, measured stream delay, status | One per gate |
| Edge device | id, gate, credentials, hardware info, software version, last heartbeat | One per gate, plus the bench device |
| Device state | barrier state, light state, last command, faults, temperature, throttling | Updated by heartbeat |

### Events

| Entity | Key fields | Notes |
|---|---|---|
| Plate event | id, gate, camera, time, plate text, region, plate colour class, score, per-character confidence, orientation, decision, model versions, crop reference | One per vehicle pass that reached OCR |
| Dropped event | id, gate, time, reason, orientation scores, motion signal, crop reference | One per vehicle dropped as rear |
| Frame evidence | event, frame time, crop, per-frame read | Supports review and explains a read |
| Decision | event, outcome (hand over, hold, review), rule applied, verification and hand-over records | Why the plate was or was not handed over |

### Review and labeling

| Entity | Key fields | Notes |
|---|---|---|
| Review item | event, reason flagged, status, assigned user | Queue entry |
| Label | item or crop, plate box, text, orientation, labeler, version, source (human, teacher, auto) | Every change is a new version |
| Verification record | event, request id, request time, response time, HTTP status, match type, matched value, next action, backend vehicle reference, outcome (strong, weak, not found, duplicate, timeout, error) | One per backend call; the audit trail for every opening |
| Hand-over record | event, request time, response time, HTTP status, ignored flag and reason, controller detection id | One per post to the hardware controller |

### Learning

| Entity | Key fields | Notes |
|---|---|---|
| Sample | crop, gate, bucket (hard, high-confidence, baseline, rear audit), status | What edges upload |
| Dataset version | id, sources, counts per gate and bucket, auto-labeled share, golden set flag | Immutable once built |
| Training run | dataset version, base model, settings, metrics, status, trigger | Manual, scheduled or automatic |
| Model version | type, artifact, engine reference, contract version, state, evidence per gate, created from run | Lifecycle states in document 06 |
| Gate model pointer | gate, model type, version, previous version | Switching and rolling back |
| Evaluation result | model, dataset (golden), slice (gate, region, plate type), metrics, latency | Evidence for promotion |

### Operations

| Entity | Key fields |
|---|---|
| Job | type, parameters, status, progress, result |
| User | name, role, status |
| Audit log | user, action, target, time, reason |
| Alert | type, gate, severity, state |

## Storage

| Data | Where |
|---|---|
| Relational data above | PostgreSQL |
| Crops, frames, clips, datasets, model artifacts and engines | Object store (MinIO) |
| Edge local buffer | A small local database plus files on the edge disk |

Plate events and crops are the largest datasets. Video is not stored routinely: crops and metadata are, which keeps disk use and privacy exposure small. Short clips are kept only for replay and review, within the retention limits below.

## Privacy and retention

A plate number can identify a person. Oman has a personal data protection law. **The exact retention periods and any consent or notice requirements must be confirmed with the client's legal advisers** before go-live. Until confirmed, the design uses these defaults, all configurable:

| Data | Default retention |
|---|---|
| Accepted plate events (text, time, gate) | Set by the client's policy; kept as long as operational need requires |
| Crops of accepted reads not selected for training | Short, for example 30 days |
| Crops selected for training | Kept with the dataset version, with access limited to the ML roles |
| Dropped rear records | Short, for example 14 days, longer only if sampled for audit |
| Review items | Kept until the label is committed, then follow the crop's rule |
| Audit log | Long, because it records who did what |

Controls:

- Access is by role; viewers cannot download crops.
- Training datasets are stored only on the central server, never copied to personal machines.
- A deletion job enforces retention and records what it removed.
- Plate text in logs is masked outside of the dashboard and database.
- The RustDesk tunnel is for maintenance and does not carry data transfer.
- The weighbridge databases in `.data/` contain plate text, times and image paths. They are treated as personal data: kept on the central server and this workstation only, excluded from version control (`.gitignore`), and deleted when the bootstrap work no longer needs them.
