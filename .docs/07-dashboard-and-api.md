# 07. Dashboard and API

> **Scope status (see document 00): parked.** Not needed for the current job. Kept for later.

## Frontend

React with TypeScript, Vite, Tailwind CSS and shadcn/ui. Strict typing throughout (document 03). Data comes from the Node API, validated at the boundary with the shared contracts.

### Users and roles

| Role | Can do |
|---|---|
| Viewer | See the dashboard, events and gate status |
| Operator | Everything a viewer can, plus act on review items, override the barrier for a vehicle, and handle vehicles the backend did not verify |
| Labeler | Work the review and labeling queues, but not the barrier or training |
| ML admin | Build datasets, start training, promote and roll back models |
| Admin | Manage users, gates, cameras and settings |

Every action that affects a barrier, a label or a model is recorded in an audit log with the user and time.

### Pages

| Page | Purpose |
|---|---|
| **Overview** | All 11 gates at a glance: online state, barrier state, last event, latency, temperature, model version. Live event stream. Today's counts: accepted, sent to review, dropped rear. |
| **Gate detail** | One gate: live preview, recent passes, health history, latency charts, current thresholds, trigger zone, manual open and close with a reason |
| **Events and search** | Search plate events by plate, gate, time, status and confidence. View the crop, the read, and the per-frame evidence. Export results. |
| **Review queue** | Uncertain reads waiting for a human. Shows the crop, the proposed text, the orientation call and the reason it was flagged. Confirm, correct, or mark unreadable. Keyboard shortcuts for speed. |
| **Labeling** | Correct plate boxes and text, and mark front or rear. Used for hard samples, the random baseline and the rear audit. |
| **Dropped rear audit** | Sample of dropped vehicles to confirm none were front-facing. Corrections go straight into training data. |
| **Verification log** | Every backend verification call and hand-over: plate, match type, response time, timeouts and errors, whether the hardware controller answered 200 and whether it used the plate, per gate. Shows when the backend or the controller is slow or down and which vehicles were held. |
| **Cameras and onboarding** | Discover cameras on the network, assign to a gate, verify the stream, draw the trigger zone |
| **Datasets** | Dataset versions, their sources, the auto-labeled share, and the golden set |
| **Training** | Start a training run or see an automatic one. Progress, metrics, and the champion versus challenger comparison per gate and plate type |
| **Model registry** | All model versions and their lifecycle state; per-gate pointers; promote, hold or roll back |
| **System health** | Service status, job queue, disk, edge heartbeat history, alerts |
| **Settings** | Users and roles, thresholds, retention, notification rules |

### Interaction principles

- A reviewer can clear an item in a few seconds without leaving the keyboard.
- Anything destructive or barrier-affecting needs a confirmation and a reason.
- The overview updates live without a manual refresh.
- Dark and light modes; works on a wide control-room monitor first and tablets second.

## API

A Node.js and TypeScript service. It exposes a REST API described by the generated OpenAPI document, and a realtime channel for live updates.

### Resource groups

| Group | Examples |
|---|---|
| Gates | List gates, gate detail, gate config, trigger zone, manual open and close |
| Cameras | Discover, register, assign to a gate, verify, health |
| Events | Plate events, dropped events, search, evidence for a single pass |
| Review | Queue, claim an item, submit a correction, skip |
| Verification | Verification and hand-over log, per-gate settings (timeouts, accepted match types, thresholds), backend and hardware controller health, mock mode for testing |
| Datasets | Versions, sources, golden set membership |
| Training | Create a run, status, metrics, cancel |
| Models | Versions, lifecycle state, per-gate pointers, promote, roll back |
| Edge | Device registration, heartbeat, manifest, upload of events, crops and samples |
| Users and audit | Users, roles, audit log |

### Realtime

A server-sent event stream (or WebSocket) delivers live plate events, gate state changes, alerts and training progress to the dashboard.

### Edge-facing endpoints

These differ from the dashboard endpoints in three ways:

- They are authenticated per device.
- They are **idempotent**: every upload carries an event id, so a retry after a network drop never duplicates data.
- They are **versioned**: old edge runtimes keep working while new ones roll out.

### Job handling

Training, dataset builds, replay and teacher verification are jobs. The API creates a job record, a worker picks it up from a Postgres-backed queue, and progress flows back through the database to the dashboard. No separate message broker is added in the first release.

## Behaviour rules the API enforces

- A model cannot be promoted unless every earlier gate has recorded passing evidence.
- A golden-set item cannot be moved into training data.
- A review correction is stored as a new label version, so history is kept.
- Barrier manual overrides are rate limited and always logged.
