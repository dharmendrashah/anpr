# 02. System architecture

> **Scope status (see document 00):** the edge service, the backend call and the hand-over to the hardware controller are in scope. The central tier beyond what training needs (API, web, users, 11-gate operation) is parked.

Diagram: draw.io page 4 (per-gate setup).

## Overview

The system has two tiers.

- **Edge tier:** 11 identical gates. Each has a camera, a Jetson Orin Nano, a boom barrier and a traffic light. The Orin Nano runs the whole recognition pipeline and the backend check, and hands verified plates to the **hardware controller**, which operates the barrier and light. A gate keeps reading and recording with no network, but it cannot open without the backend (decision D18).
- **Central tier:** one NVIDIA server. It stores events and crops, serves the dashboard, collects data from all gates, trains models, evaluates them, and publishes them through a model registry.

Edge devices send events, crops and health **up**. They pull models and configuration **down**. The edge never depends on the central ANPR tier to make a gate decision; it does depend on the **backend** and the **hardware controller**, which are existing systems (document 13).

## Services

### Edge (one set per gate, on the Jetson Orin Nano)

| Service | Language | Responsibility |
|---|---|---|
| `edge-runtime` | Python | Capture, decode, detect, track, front/rear filter, OCR, vote, validate, backend verification, hand-over to the hardware controller, local buffering, sync, model updates. Evolved from the existing `anpr-detections` service (decision D17). |
| `verification and hand-over clients` (inside the runtime) | Python | Call the backend `vehicle-details` API, apply the match-type rules, and post verified plates to the hardware controller; fail safe on any error |
| `updater` (inside the runtime) | Python | Pull and verify models and config, swap atomically, roll back |
| `hardware-controller` (a separate container) | Python | The existing hardware controller, as a **separate container and process** at each gate (decision D22). It receives pre-verified plates and drives the barrier, LED signs and audio. It runs without detection models. |

The edge ships as **two containers on the Jetson**: the edge runtime (arm64, on the Jetson base image) and the hardware controller (arm64, plain Python). Both share the 8 GB of memory, so each has a limit and the combined use is measured in the benchmark spike.

### Central (one set on the NVIDIA server)

| Service | Language | Responsibility |
|---|---|---|
| `api` | Node.js, TypeScript | REST and realtime API, authentication and roles, gate and camera registry, review queue, training orchestration, model registry service |
| `web` | React, TypeScript | Operator dashboard, review and labeling UI, training and promotion UI |
| `central-worker` | Python | Processes uploaded video and image files, runs the teacher model to verify high-confidence samples, replays clips for shadow testing, builds datasets |
| `trainer` | Python | GPU training and evaluation jobs |
| `postgres` | PostgreSQL | Relational data: gates, cameras, events, review items, datasets, model versions |
| `object store` | MinIO | Crops, frames, clips, datasets, model artifacts |
| `reverse proxy` | nginx or Caddy | TLS, routing to `web` and `api` |

### Bench device

One **spare Jetson Orin Nano**, identical to the gate units, lives with the central server. It is used to build TensorRT engines, to measure latency before any rollout, and to replay clips. It is never connected to a barrier.

## How the pieces talk

| From | To | What | How |
|---|---|---|---|
| Edge | Central `api` | Events, crops, health, samples | HTTPS, store-and-forward, resumable and idempotent |
| Central | Edge | Model artifacts, thresholds, region templates, gate config | Edge polls a manifest over HTTPS, downloads, verifies a checksum |
| `web` | `api` | Dashboard data, actions | HTTPS, plus a server-sent event or WebSocket stream for live updates |
| `api` | `trainer`, `central-worker` | Job requests | Job queue backed by Postgres (no extra broker in the first release) |
| Services | Object store | Binary data | S3-compatible API |

### External systems (outside this project)

| System | Role | Interface |
|---|---|---|
| **Backend** (`vehicle-details`) | Confirms that a plate belongs to a vehicle that exists and says how strong the match is. | HTTPS POST from the edge for each accepted plate read, bearer token, 5 second timeout in the existing client. Contract in document 13. |
| **Hardware controller** (the existing `anpr` cycle box) | Receives verified plates, runs the cycle, and operates the barrier, LED signs and audio through an ADAM Modbus module. | HTTP POST to `/api/auto-plate-detection` with a token header; it **always answers HTTP 200** and says in the body whether it used the plate. Contract in document 13. |

The edge calls the backend directly so that the open decision does not depend on the central ANPR server. **Only the edge verifies** (decision D21, the target state): the hardware controller receives a pre-verified hand-over and does not call the backend. Until the controller change is made (D25) it repeats the check. If the backend is unreachable, too slow, or does not verify the vehicle, **nothing is handed over**: the barrier stays closed and the vehicle goes to manual handling.

The contract for every message is defined once and generated into both Python and TypeScript (see document 03).

## Deployment environments

| Environment | Where | Notes |
|---|---|---|
| Development | Developer Mac, CPU only | Docker Compose; no GPU; uses small test models and sample footage |
| Central production | The NVIDIA server | Docker Compose with GPU passthrough (NVIDIA container toolkit) |
| Edge production | Each Orin Nano | One container, managed with the same registry and a documented update procedure |
| Bench | The spare Orin Nano | Same image as the edge; reports latency and replay results to the central tier |

One Compose definition covers development and central production, with overrides for GPU and for dev conveniences. Edge units have their own small Compose definition.

## Failure behaviour

| Failure | Behaviour |
|---|---|
| Central server or network down | Gates keep reading plates and recording events with the last known-good model. The barrier stays closed and the light red, because the vehicle cannot be verified. Events and samples queue locally and upload later. |
| Camera stream lost | Nothing is handed over, barrier stays closed, gate reports unhealthy. |
| Backend down or slow | Nothing is handed over, barrier stays closed, vehicle to manual handling. No cache (D18). |
| Hardware controller unreachable or not answering 200 | The hand-over is retried a few times, then the vehicle goes to manual handling and an alert is raised. |
| Edge process crashes | Restarts automatically. During the restart nothing is handed over, so the barrier stays closed. |
| Plate-result deadline (450 ms) missed | Fail safe: no accepted read, nothing handed over, vehicle goes to review. |
| Bad model update | Updater swaps only after checksum passes; automatic rollback if live metrics drop. |
| Edge disk full | Lowest-priority samples are evicted first; hard samples and events are kept. |

## Security basics

- Edge devices authenticate to the API with per-device credentials; the API rejects unknown devices.
- Dashboard users sign in with roles (document 07). No anonymous access.
- All traffic uses TLS. The RustDesk tunnel is for maintenance access only, not the data path.
- Secrets are supplied through environment configuration, never committed to the repository.
- Plate numbers are personal data; see retention rules in document 08.

## Technology choices

| Area | Choice | Why |
|---|---|---|
| Edge ML runtime | TensorRT FP16 engines, GStreamer hardware decode, Python 3.10 on JetPack 6 | The practical way to hit the latency budget on an Orin Nano; the existing service already uses GStreamer decode |
| Detector | Single-pass, permissively licensed detector (YOLOX, RTMDet, PP-YOLOE+ or a DETR-family model), three classes | One inference per frame; no AGPL obligations |
| OCR | Compact CRNN or SVTR-type recogniser with a CTC head | Small, fast, trainable on synthetic plus real crops |
| Tracker | ByteTrack-style tracker | Light on CPU, good for slow traffic |
| API | Node.js with Fastify, schema validation with Zod | Strong TypeScript support; validation produces both types and JSON Schema |
| Database | PostgreSQL | Reliable, relational, supports job queues |
| Object store | MinIO | S3-compatible, runs in Docker |
| Frontend | React, Vite, Tailwind CSS, shadcn/ui | Requirement |

Library licences are checked before adoption. The detector must be permissively licensed (decision D12); the Ultralytics packages and weights are excluded. See risks R1 and R15 in document 10.
