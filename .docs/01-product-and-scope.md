# 01. Product and scope

> **Scope status (see document 00):** the job is now narrowed to reading the front vehicle's plate with high accuracy, confirming it with the backend, and handing it to the hardware controller. The 11 gates, hardware, dashboard and other countries below are **parked**, not removed.

## Purpose

Build an automatic number plate recognition (ANPR) system for **11 gates in Sohar, Oman**. Each gate reads the plate of an approaching vehicle, decides whether to let it in, and operates a boom barrier and a traffic light. The system learns from its own operation: the models improve continuously from data collected at every gate, with humans correcting the hard cases, and without a software release each time.

## The site and the gate setup

| Item | Fact | Status |
|---|---|---|
| Location | Sohar, Al Batinah region, Oman | Decided |
| Number of gates | 11, all identical in equipment | Decided |
| Per gate | 1 camera, 1 NVIDIA Jetson Orin Nano edge controller, 1 boom barrier, 1 traffic light. The **hardware controller runs on the same Jetson** as the edge runtime. | Decided |
| Boom barrier | Already installed. It is opened by a **relay pulse through an ADAM Modbus module**, with **no feedback on the arm position** and **no hardware safety interlock** (document 13). | Decided |
| Vehicle speed | Very slow at the gates, so the plate is visible for many frames | Decided |
| Orin Nano module | Jetson Orin Nano, **8 GB, standard module** (40 TOPS, not the Super). Software: **Jetson Linux (L4T) R36.5.2**, which belongs to the JetPack 6.2 family (CUDA 12.6, TensorRT 10.3, Python 3.10). | Decided |
| Camera | Hikvision DS-2CD2626G2T-IZS: 2 MP RTSP bullet camera, 2.8 to 12 mm motorised lens, ONVIF and ISAPI (details in document 05) | Decided |
| Plate regions | **All Gulf (GCC) countries**: Oman first, then UAE and the others (document 11) | Decided |
| Existing footage | **Google Cloud Storage** bucket `tmsvideo`, folder `recordings/sohar`: about 17,800 MP4 files, about 2.6 TB, 19 November to 4 December 2026, from **four cameras at two weighbridges** (WB01 and WB02). The video is 4 MP (2688 by 1520), not the 2 MP of the new gate camera. Access works with the credentials supplied (document 12). | Decided |
| Access rule | The edge reads the plate and asks the **backend `vehicle-details` API** whether the vehicle exists. **Only the edge verifies.** Only once verified is the plate **handed to the hardware controller**, which must answer **HTTP 200** and operates the barrier. A full-number match opens; an all-digits match opens only with a high-confidence read; 3 or 4 digit matches go to review. If the backend is down the barrier stays closed and **there is no cache**. | Decided |
| Hardware controller at the gates | The existing hardware controller is the actuator at **each of the 11 gates**, running as a **different container and process** from the edge runtime. | Decided |
| Backend identifier | The `wb` value is **entered manually and saved on each edge device**, for documentation and labelling only (it does not decide a match). The production backend address is now in `.creds/` (`tmsbackend.jindalsteel.om`). | Decided |
| Repeated request id | The backend **returns the first answer** when a request `id` is repeated, so retries are safe. | Decided |
| Trial | A **5-day trial** with the model running continuously; letters rule relaxed during the trial (decision D24). | Decided (reading to confirm) |
| Images from the devices | Reach the central server through the **cloud bucket** and through the **central server API** (document 12). | Decided |
| Traffic light and safety interlock | Handled by a **different, separate system** that is already running at the gates and will be integrated **later**. They are **out of scope for the first release**. | Decided |
| Footage access | The client asked to use the **existing key for read-only purposes**. Our tools only list and read; nothing is created or changed in the cloud project. | Decided |
| Weighbridge databases | The four production databases from the weighbridge Jetsons are saved locally in `.data/` (document 12). | Decided |
| Detector licence | A **permissively licensed detector** (Apache-2.0 or similar) for the new product. The existing service uses Ultralytics (AGPL), see document 13. | Decided |
| Existing systems | An existing detect-only service (`anpr-detections`), a hardware controller (`anpr`) and the TMS backend are already running at two weighbridges (document 13). The new work extends them. | Decided |
| Training and central compute | An NVIDIA machine reachable over a RustDesk TCP tunnel | Decided |
| Traffic mix | Likely cars, pickups and heavy trucks, plus vehicles from other GCC countries | Assumed |

## Goals

1. Produce a plate result in **under 500 ms** from frame capture, on the Orin Nano. The backend verification call that follows is separate and has its own time limit (document 05).
2. Ignore **rear-facing** vehicles completely: they never reach plate reading or the access decision.
3. **Keep reading and recording with no network.** The barrier only opens after backend verification, so it stays closed while the backend cannot be reached; reads and events are buffered and synchronised when the network returns.
4. Pool the data from all 11 gates to improve one shared set of models.
5. Keep humans in the loop for uncertain reads, and use their corrections to train.
6. Ship model improvements **without a software release**, with safe rollout and instant rollback.
7. Give operators a **web dashboard** to monitor gates, review plates, label data, and run and promote training.
8. Run everything in **Docker**, in a **monorepo** with **strict typing** in Python and TypeScript.

## What "accuracy" means here

"Near 100%" cannot be promised for every plate: some are dirty, occluded, blurred or non-standard. The target is stated precisely:

- **Accepted-read accuracy:** of the reads the system accepts automatically, the share whose plate text is exactly right. Target: **99.5% or higher**, with a stretch goal of 99.9%.
- **Coverage:** the share of vehicle passes the system accepts automatically. Target to be set after the benchmark; uncertain reads go to review or manual override instead of being guessed.
- Both numbers are measured on the **golden test set**, per gate and per plate type, never on training data.

## Out of scope for the first release

- Rear-plate reading (it is deliberately dropped).
- Speed enforcement, tolling, payments, or integration with Royal Oman Police systems.
- Recognising every special plate type (military, police, diplomatic, export). They are detected and routed by gate rules, but exact-read accuracy targets apply to private, commercial and taxi plates first.
- Multi-site management beyond the 11 Sohar gates.
- Mobile apps.
- **Changes to the hardware controller** (pre-verified hand-over, gate mode, container image). Deferred by the client for now (decision D25).
- **Traffic light control and the hardware safety interlock.** A separate existing system handles them and will be integrated later (decision D23).

## Sub-projects and build order

The work is too large for one specification, so it is split into five sub-projects. Each gets its own plan and build, in this order.

| # | Sub-project | Contents |
|---|---|---|
| 1 | Core pipeline and platform | Monorepo, Docker stack, Postgres, central API skeleton, edge runtime, detector, OCR, tracker, voting, front/rear filter, evaluation harness |
| 2 | Dashboard | React app: live events, plate search, gate status, health |
| 3 | Gates and cameras | Gate registry, camera discovery and onboarding for the 11 gates, health monitoring |
| 4 | Review and labeling | Review queue, plate correction, front/rear labeling, golden set management |
| 5 | Training from the UI | Dataset builds, trainer worker, champion vs challenger comparison, promote and rollback |

## Decision log

| # | Decision | Reason |
|---|---|---|
| D1 | Two-stage design (detect, then OCR), not an end-to-end text model | Works with unlabeled footage on day one; each stage can be retrained separately |
| D2 | Human-in-the-loop self-improvement | Safest and most reliable; avoids a model reinforcing its own mistakes |
| D3 | Inference runs **on the edge**, one Orin Nano per gate | Latency, and gates must work without a network |
| D4 | Rear vehicles are dropped before OCR, logged as `dropped_rear` with a reason | Requirement; the audit log keeps wrongly dropped fronts recoverable |
| D5 | Prefer **one detector with three classes** (vehicle_front, vehicle_rear, plate) over two detectors | One inference per frame saves time on the Orin Nano |
| D6 | Shadow testing uses **replayed clips** on the central server and a bench Orin Nano, not live gates | A second model on a live Orin Nano would consume the latency margin |
| D7 | Model updates are **data, not releases**: weights, thresholds and region templates are pulled from a registry | Continuous improvement without redeploying code |
| D8 | High-confidence data is used for training only after **verification** by a larger teacher model and independent checks, with a human audit sample | Unverified self-labels reinforce mistakes |
| D9 | Monorepo with Python (ML and edge), Node + TypeScript (central API), React + TypeScript (dashboard) | Requirement |
| D10 | All code strictly typed, contracts defined once and generated for both languages | Requirement; prevents drift between services |
| D11 | Documentation first: no code until these documents are reviewed | Requirement |
| D12 | Use a **permissively licensed detector**. Shortlist: YOLOX, RTMDet, PP-YOLOE+, and the DETR family (D-FINE, RF-DETR Nano and Small, RT-DETRv2). The benchmark spike picks one. | AGPL licence of Ultralytics YOLO is not acceptable. A free Ultralytics account does not change the licence. |
| D13 | The **backend API verifies** that the vehicle exists; only on success is the plate **handed over to the hardware controller**, which opens the barrier (HTTP 200 expected). The earlier idea that the edge drives the barrier itself is replaced by the hand-over, because the existing hardware controller already owns the barrier, LED signs and audio. | Confirmed by the client, wording refined after reading the existing systems |
| D14 | The 500 ms limit covers **edge work only** (frame capture to plate result). The backend call has its own timeout. | Confirmed by the client |
| D15 | All Gulf countries are in scope, delivered as **plug-in region rule sets**, starting with Oman, then the UAE | Confirmed by the client; Sohar's nearest neighbour is the UAE |
| D16 | The existing footage is the **bootstrap dataset**, sampled and labeled on the central server (document 12) | Gives real data before any gate runs the new system |
| D17 | **`anpr-detections` is the starting point of the edge runtime.** Its capture, tracker, trigger, OCR, policy, audit and CLI code are reused (document 13). | It already runs the right pipeline on the same hardware, with Docker, CI and tests |
| D18 | **Backend down means no entry.** The barrier stays closed and there is **no cache** of earlier verifications. | Confirmed by the client |
| D19 | A full-number match opens the barrier. An all-digits match opens it only with a high-confidence read and agreeing letters. Matches on 3 or 4 digits go to review. | The backend accepts matches on as few as three digits. **Confirmed by the client.** |
| D20 | **Every app and service runs in Docker**, with one Compose layout for development, central, edge and bench (document 14) | Requirement |
| D21 | **Only the edge verifies with the backend.** The hardware controller receives a **pre-verified** hand-over and does not call the backend or create a camera log itself. This is the **target state**; see D25 for the temporary state. | Confirmed by the client; avoids duplicate camera logs and double delay |
| D22 | At every gate the hardware controller is a **separate container and process** from the edge runtime, started from the same Compose file. It runs without any detection models. | Confirmed by the client; keeps memory on the 8 GB device manageable |
| D23 | **Traffic lights and the safety interlock are out of scope** for the first release. A different system already running at the gates handles them and will be integrated later. | Confirmed by the client. The risk of no interlock is therefore **accepted by the client** for this release (risk R9). |
| D24 | **A 5-day trial** with the model running continuously and being improved from real traffic. During the trial an all-digits backend match opens without requiring the letters to agree; matches on 3 or 4 digits still go to review. Afterwards the letters rule (D19) returns, or the trial is extended, based on measured letter accuracy. | Confirmed by the client, wording of the relaxed rule is my reading (document 05). Reason: today's letter reading is weak (document 12) and the model has to learn from real traffic. |
| D25 | **Hardware controller changes are deferred.** Until they are made, the edge hands plates to the existing endpoint unchanged; the controller repeats the backend check and writes its own camera log. | Confirmed by the client ("leave it for now"). A temporary state with known side effects (document 05). |

## Assumptions that need confirmation

1. The backend `vehicle-details` contract in document 13 is what the 11 gates will use, with the `wb` value set per device. How the gate entry process in the backend maps to the 11 gates is still to be confirmed.
2. The new gates use the same barrier hardware family as the weighbridges: an ADAM Modbus relay opened by a pulse. The hardware controller at a gate runs on the **same Jetson** as the edge runtime (confirmed). Its changes are deferred (D25); until then the existing endpoint is used.
3. There is **no hardware safety interlock** and no arm-position feedback from our side. The client says a separate system handles traffic lights and safety and will be used later (D23). I still record this as a physical safety risk that software cannot remove (risk R9).
4. Each camera faces incoming traffic, so a vehicle moving away is a rear-facing vehicle.
5. The central NVIDIA machine can run all central services and training, and the 11 edge controllers reach it over the site LAN or a VPN.
6. The 11 gates use the Hikvision DS-2CD2626G2T-IZS (2 MP), whereas the existing footage is 4 MP from other cameras, so readability at 2 MP has to be measured.

See [document 10](10-roadmap-risks-open-questions.md) for the full list of open questions.
