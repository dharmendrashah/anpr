# Drawing vs reality (13 Dec)

Compares `.docs/anpr-model-design.drawio` (4 Dec, 7 pages) with what is built and running.
Document 00 takes priority over the drawing where they differ.

Status: **Same** = built as drawn. **Changed** = a decision, with who made it. **Not built** = still a gap.

| # | Drawing says | Reality | Status |
|---|---|---|---|
| 1 | Front-facing vehicles only. Rear never reaches the plate reader | The edge drops rear and side passes. No plate detection, OCR or backend call for them | Same |
| 2 | Vehicle detector, ByteTrack, orientation classifier, plate detector | Front finder (also marks rear/side as "not a front"), plate finder, a pass tracker in `passes.py`. No separate orientation model, no ByteTrack | Changed |
| 3 | One 3-class detector on the edge for speed | Two separate finders | Changed |
| 4 | CRNN/SVTR reader, region templates, synthetic plates | Small digit reader trained on real typed plates. Letters are a trial model, not on the gates. No synthetic data | Changed |
| 5 | Multi-frame voting, best-frame choice | Best frame by confidence x sharpness. Voting in `passes.py` | Same |
| 6 | Low-confidence reads are held back | Edge 1.10.0 asks the backend about every read with digits. The backend decides (owner, 13 Dec) | Changed |
| 7 | Hand-over to the hardware controller, HTTP 200 | No hand-over client in the edge. Doc 00 lists it in the job but parks barrier work | Not built |
| 8 | C++/DeepStream/TensorRT, 500 ms budget, 450 ms deadline | Python with Ultralytics weights. NVDEC decoder is used. Whole-loop time on a gate never measured | Not built |
| 9 | Edge sampling: hard always, 5% confident, 1% random, rear audit | Not built. The hub triages what arrives | Not built |
| 10 | Store-and-forward queue, checksum-safe model swap | Spool and sender on the edge. Agent updater with its own rollback (rollback not tested live) | Same |
| 11 | Humans label hard samples | People check boxes and type plates in the hub (Review, Check) | Same |
| 12 | Auto-labels checked by a teacher model, 2+ frames, format, backend; 1 to 2% human audit | Backend confirmation is the check. Gemini only proposes text, hub-side. No human audit of the confirmed pool | Changed, audit not built |
| 13 | Auto-labeled share is capped | Confirmed passes at most 8 per plate; weak device reads at most half a batch | Same |
| 14 | Golden set is never trained on | Golden pictures stay out, but pictures of the same truck may train (owner, 13 Dec). Digit reader also has a never-trained live set | Changed |
| 15 | Train on a schedule or at N corrections, warm start from champion | Auto-start at 100 checked pictures, 24 h cooldown. Warm start from the chosen model. Jobs of different models run in parallel | Same |
| 16 | Gate A: beats champion on golden, no class regression, p95 latency ok | Golden gain (+0.005 finders, +0.01 digits), no class worse (0.02 / 0.03), front exam for the front finder, live set for the digit reader. No latency check | Changed |
| 17 | Passing models promote automatically | Only the plate finder may choose itself (gain +0.01). Digit reader and front finder need a person. A person always releases | Changed (stricter) |
| 18 | Shadow replay, canary 24 to 48 h, staged 3 then 11 gates | A release goes to one gate first, by hand, then judged on the backend pass share. Doc 00 parks shadow and canary | Changed |
| 19 | Per-gate manifest pointer, auto-rollback on metrics | Gates take an edge release. No remote config. No metric-driven rollback | Not built |
| 20 | Per-gate thresholds calibrated from review results | Not built. Gate thresholds are per-device config | Not built |
| 21 | Accuracy measured on golden, per gate and region | Golden exact for the digit reader; backend pass share per release as the live benchmark. No human-checked baseline yet | Changed |
| 22 | Targets: digits 97%, full plate 99.5% on accepted reads | Digit reader golden exact 0.85 to 0.90. Letters not read. R0 baseline and R5 pass test wait for a named person | Not built |

## What matters most

1. The golden score is partly memory now (row 14). Judge a release by the backend pass share per gate and period.
2. Confirmed captures are mostly easy examples (row 12). The digit reader needs typed blurred, night and 5-digit plates.
3. The gate loop speed is unmeasured (row 8).
4. No human audit of confirmed training data (row 12). Add one before leaning on it more.
