# 10. Roadmap, risks and open questions

## Roadmap (focused, see document 00)

| Phase | Work | Output |
|---|---|---|
| 0. Foundations | Monorepo, strict tooling, Dockerfiles and Compose for the apps that exist now (edge service, evaluation tool, trainer, mock backend, mock controller, footage job), CI, intake of the existing `anpr-detections` code with its tests passing | A gated repository whose images build and start |
| 1. Ground truth and baseline | Download the footage that overlaps the database detections (tens of GB). A person checks about 300 passes by eye. Build the first trusted test set. Measure the **existing** models on it, digits and letters separately | The true letter accuracy, a baseline, and the answer to "are the backend's letters the plate's letters?" |
| 2. Accuracy work | Rebuild the letter reader (both scripts, synthetic and real data), add voting across frames, calibrate and abstain, compare permissive detectors, check the container on Jetson Linux R36.5.2 and the latency | A model that beats the baseline on the trusted test set |
| 3. The service | Edge service from the existing code: front-facing only, backend client with the match-type rules and `candidateCount` if available, hand-over of the backend-confirmed plate to the existing controller endpoint, local audit records, tests against the two mocks | A service that passes the bench tests |
| 4. 5-day trial | One device first (WB01 inbound camera), then the others. Daily review of every hand-over, daily measures, stop rule (document 00, answer 1) | A trial report and the first real corrections |
| 5. Keep improving | Daily corrections feed retraining, gated by the trusted test set; the model file is swapped by hand | Accuracy rising toward the stage targets |

**Later (parked):** gates and hardware, dashboard and API, automatic rollout, other countries, the controller changes, the traffic light and the interlock.

## Risks

| # | Risk | Impact | Mitigation |
|---|---|---|---|
| R1 | The **existing** service and models use Ultralytics (AGPL-3.0). A free account does not change this. | Legal and commercial | The new production detector is permissively licensed (D12). Use of the existing models as a teacher to produce labels needs a quick legal review (document 13). |
| R2 | The edge plate result is not ready within 500 ms on the Orin Nano | Core requirement | Benchmark spike first; tiny or small model; native decode and TensorRT; fail-safe deadline; smaller input |
| R3 | Python wiring overhead is too high for the edge hot path | Latency | GStreamer hardware decode and TensorRT so Python only orchestrates; fall back to a small native component as an approved exception |
| R4 | The gate camera is a general surveillance camera: IR glare on reflective plates, 2 MP resolution, stream delay | Accuracy and latency | Tune shutter, IR, WDR and stream settings in the spike; set zoom and trigger zone so the plate is 120 to 150 pixels wide; consider white-light supplement at night |
| R5 | **Heat and memory on the Orin Nano.** The existing plan records about 93 degrees Celsius at 15 W and 81% memory with swap in use when the full existing app ran | Latency, reliability | Cooled, shaded enclosure; the new edge service stays well below the existing memory use; zero swap in steady state; hot-soak test; temperature alerts |
| R6 | The footage may be hard to label at scale, and 2.6 TB is costly to copy | Slow start, cost | Sampling plan and in-region processing (document 12) |
| R7 | The auto-labeled pool contains mistakes and the model learns them | Accuracy | Verification by teacher and checks, a capped share, human audit, kill switch |
| R8 | Wrongly dropped front-facing vehicles | Lost reads | Two-signal orientation call, uncertain vehicles go to review, audit of dropped records |
| R9 | **No hardware safety interlock and no barrier arm feedback from our side.** The relay pulse is fire and forget. | Physical safety (a barrier may close on a vehicle) | **Accepted by the client for the first release** (D23): a separate existing system handles traffic lights and safety and will be integrated later. Software cannot remove this risk; the release notes say so. |
| R10 | Plate data privacy and retention rules | Legal | Confirm with legal advisers; configurable retention; access by role |
| R11 | Plate variety across six countries and seven UAE emirates is large, and public sources disagree on some formats | Accuracy on non-Omani vehicles | Plug-in rule sets verified against real samples; plate-type classifier; unknown formats go to review |
| R12 | Edge devices run an old runtime while the API moves on | Breakage | Versioned contracts and edge endpoints; compatibility tests |
| R13 | A bad model reaches many gates | Operations | Four promotion gates, canary, per-gate pointer, automatic rollback |
| R14 | A single central server is a single point of failure for learning and the dashboard | Availability | Gates keep reading and recording offline; backups of the database and object store; documented restore |
| R15 | Pretrained weights may carry restrictions even when the code is permissive, and common pretraining images have mixed licences | Legal | Check each weight file's licence; fine-tune heavily on our own footage; legal review before go-live |
| R16 | **The backend accepts weak matches** (as few as three digits, any vehicle registered in the last 24 hours), so a misread or a wrong vehicle can verify | Security | Match-type rules (strong match only, `ALL_DIGITS` conditionally), a high read-confidence threshold, both scripts agreeing, hold for review (document 13) |
| R17 | The backend or the hardware controller is slow or down, so no vehicle can enter | Availability | By decision there is no cache (D18). Timeouts, health monitoring and alerts, manual override by operators, mocks for tests |
| R18 | A secret is shared in chat or committed to the repository | Security | Secrets only in environment configuration; `.creds/` excluded from version control; rotate any key that has been pasted anywhere |
| R19 | A retry after a lost reply could return no verdict | Lost verdicts | **Resolved:** the backend returns the first answer for a repeated `id` (confirmed). The edge reuses the same `id` for retries, and the mock reproduces this. |
| R20 | The footage credential is the project's **default Compute Engine service account**, which can be broad | Security | Use it for read-only operations only (client instruction); the tools never write or delete. Move to a dedicated read-only account when convenient. |
| R21 | The 4 MP footage does not match the 2 MP gate camera | Accuracy surprises | Downscaled frames in training and in the golden set; measure at 1080p (document 12) |
| R22 | The existing controller verifies with the backend and creates a camera log itself | Duplicate records (two camera logs per vehicle), extra delay | **Target (D21):** only the edge verifies. **For now (D25):** the controller change is deferred, so the duplicates are **accepted as a temporary state** and recorded; remove them when the controller is changed. |
| R23 | The existing controller is built for weighbridge cycles (pad sensors, weighing, exit), not simple gates, and its changes are deferred (D25) | It may decline plates at a gate (pad occupied, busy, cooldown) | Record every ignored reply with its reason and report it in the trial (document 09); the gate mode in document 13 is the fix when the work is taken up |
| R29 | **The relaxed letters rule during the trial** lets an all-digits match open without agreeing letters | A different vehicle with the same digits could be let in | Only for the five days; matches on 3 or 4 digits still go to review; every opening is recorded and reviewed daily; an agreed stop rule (document 09); the letters rule returns afterwards unless the data supports otherwise |
| R24 | **Two containers share one 8 GB Jetson** (edge runtime and controller). The full existing app was recorded at 81% memory with swap in use. | Latency, instability | The controller runs with detection off; separate memory limits; combined-use test in the benchmark spike |
| R25 | The gates run Jetson Linux **R36.5.2**, and NVIDIA publishes no `r36.5` container base image. The existing image uses `r36.4.0` and a JetPack 6.1 PyTorch wheel. | Image may not work or may drift | Test on a real device in the spike; keep all gates and the bench device on the same release; record the version and refuse engines built for another |
| R27 | **The letters are the weak part of today's OCR** (document 12: about a third of the letters it emits match the backend, and half of the reads carry none). Under decision D19 many vehicles would be held for review at first. | Many holds, operator load | Measure on the golden set first; improve the suffix reader with the dual-script cross-check and the labeled data; run the 5-day trial with the relaxed rule (D24, risk R29); see open question 1 |
| R28 | The device databases point to image files that are still on the devices | Labels without images | Copy the images (document 12); for the 250 rows inside the footage window, cut the images from the video by time stamp |
| R26 | The `wb` value is typed by hand on each device | A wrong value labels a device wrongly in records | It is informational only (it does not change matching); show it in the dashboard from the heartbeat so a wrong value is visible |

### Note on the shared Ultralytics key

An Ultralytics API key was pasted into the project chat. It is **not stored** in these documents or anywhere in the repository, and the design does not use it. Treat it as exposed and regenerate it if the account matters. A free Ultralytics account does not grant a commercial licence for the AGPL code or weights.

## Resolved questions

| Question | Answer |
|---|---|
| Orin Nano | 8 GB, standard module |
| Regions after Oman | All Gulf countries, for example Dubai |
| Existing footage | Google Cloud Storage, bucket and layout inspected (document 12) |
| Camera at the gates | Hikvision DS-2CD2626G2T-IZS, RTSP |
| Detector licence | Permissively licensed detector |
| Access rule | Backend verifies, then hand-over to the hardware controller, which must answer HTTP 200 |
| Backend down | The barrier stays closed; no cache |
| 500 ms scope | Edge work only; the backend call has its own timeout |
| Backend contract | Read from the backend source (document 13) |
| Barrier wiring | ADAM Modbus relay pulse; no arm feedback; no interlock |
| Docker | Every app and service in Docker (document 14) |
| Controller at the gates | The existing controller is the actuator at each of the 11 gates, as a different container and process |
| Who verifies | Only the edge, before hand-over; the controller does not verify |
| Backend `wb` value | Entered by hand and saved on each edge device |
| Match rules | Agreed: full number opens; all digits only with a high-confidence read; 3 or 4 digits go to review |
| Device databases | Can be exported from the weighbridge Jetsons |
| JetPack | Jetson Linux R36.5.2 (JetPack 6.2 family) |
| Controller and edge runtime | On the same Jetson, as two containers |
| Traffic light and safety interlock | A separate existing system; later; out of scope for the first release |
| Production backend | Address and token now in `.creds/` |
| Footage key | Existing key, read-only use |
| Weighbridge databases | Received in `.data/` (document 12) |
| Letters at the gates | A **5-day trial** with the model running continuously; many holds, or digits-only opening, are acceptable during it (D24; my reading of the relaxed rule is to be confirmed) |
| Controller changes | Deferred for now (D25) |
| Repeated request id | The backend returns the first answer |
| `wb` and gate mapping | `wb` is entered by hand on each device for documentation; the backend does not need a gate mapping |
| Images | Reach the central server through the cloud bucket and the central API |

## Open questions

Most of the earlier questions are answered in document 00 with my reasoning. What remains:

1. **Approve or change my answers** in document 00, especially the trial rule, the targets and the images folder.
2. **Images:** please have the weighbridge devices upload their saved images to `images/sohar/<device>/<date>/` in the bucket, keeping the file names (or tell me another route). Is the `anpr-detections` audit database on those devices?
3. **`candidateCount`:** can the backend return how many vehicles matched? It removes the "same digits, different vehicle" risk (document 00).
4. **Legal:** the retention period and any notice needed for plate data, before go-live.

**Parked by the client:** the hardware controller changes (D25), traffic light and safety interlock (D23), gates, the dashboard, and other countries. They are not open questions; they return when the client decides.

## Next step

Review document 00. After approval, write the implementation plan for **phases 0 and 1** (foundations with Docker for the apps that exist now, then ground truth and the baseline measurement), because the true letter accuracy decides how much of the accuracy work is model work and how much is label work.
