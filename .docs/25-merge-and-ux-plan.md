# 25. One Check tab, and simpler Training and Releases: plan

Status: plan only, nothing built. Written Fri 11 Dec. Revision 4 (after two rounds of eight reviews, and the
owner's note on training data and order).

## 0. Decisions for the owner (each has a default; say "go" to take them all)

| # | Question | Default | Why |
|---|---|---|---|
| D1 | When is each part built? | Before Mon 14: P0 (plain words) and P1a (the exam guard, a bug fix). Before Mon 21: P1b (promotion reason) and P2 (Releases). After the Tue 15 baseline: P3 to P5 (the merge). If hours run short, P5 and P2 slip first; P6 is dropped. This assistant builds it in sessions; no one else is needed. | `/review` was rebuilt this week and its R5 baseline is not taken. A merge first would measure a page that no longer exists. About 66 hours is more than doc 22 left spare, so the order is the cut line. |
| D2 | Name and address | "Check", at `/check`. Old addresses redirect. | People "check" pictures today. |
| D3 | Two lists or one? | Two lists behind one switch ("From the gate" / "Training pictures") and one popup. A joined list is P6, only if people still ask. | 218 captures and about 3,900 images have different filters and sizes. One popup removes the confusion. |
| D4 | Rear or side: must a person draw a box? | No. On the pictures side a drawn `rear_side` box is kept and the box tool stays. The gate side stores no boxes for a not-front, as today. | A forced box slows every check. `/review` R4 (counting human `rear_side` boxes, 0 now) stays as it is. |
| D5 | Training page | Two groups up front: "Train a better model" and "Get and prepare pictures". Epochs and other settings sit under "Advanced". | An AI person finds them; others do not need them. |
| D6 | Who presses a release to a gate? | You, as now. The page names the gate, the models and the version it replaces, then asks for the press. | Nothing goes to a gate without your yes. |
| D7 | Plate field | Gate side keeps today's pre-fill with the device read. Pictures side starts empty with the read as a chip. Blind checks start empty on both sides. | Pre-fill is the fast path when the read is right. Empty avoids anchoring. No measurement of the trade exists, so no daily flow changes. Ask again after the baseline. |
| D8 | Order of the lists | "Newest first" means the time the picture was taken (`taken_at`: the stored capture time, else the time in the file name; pictures with neither go last). Both sides default to it except the views listed in 3.1b, which keep an order that has a reason. A Sort control on both sides can force Newest or Oldest in any view. | You asked to see the data in descending order. Triage order (least sure first) and the blind sample are on purpose, so they stay unless you say otherwise. |
| D9 | How captures feed training and tests | Use what exists (section 12). Checked captures train. Golden and exam grow from new checks by the existing sample routes, run by a person; after a golden top-up the champion is scored again before any promotion. Nothing is tuned on golden. | Keeps your rules: no tuning on golden, no promotion without the gates. |
| D10 | Reject on a picture that came from a gate | Not offered. The person picks Not a front, No vehicle or Unreadable, which also closes the capture. Reject stays for pictures with no capture. | A reject cannot be a capture answer without counting a blurry front as a gate mistake. |

## 1. What confuses people today (checked in code; live figures are from 11 Dec and I could not show them to the reviewers)

- `/captures` is one gate event: the picture, what the device read, the backend answer. `/review` is one
  training image: boxes, plate, golden and exam flags. A saved capture decision also becomes a training
  image (`record.status = REVIEWED`, `image_id` on the event), so the same picture is in both tabs.
- Both save a plate and a "front or not" decision, through two hub routes with different rules:

| | `PUT /api/edge/events/<id>/review` | `PUT /api/images/<id>/review` |
|---|---|---|
| Says | front yes/no, near enough, not-front kind (`rear`, `side`, `no_vehicle`) | Accept (boxes), Reject (`unusable`) |
| Not-front | stores no boxes, `background=True` | needs a `rear_side` box, or Reject; keeps the box, `background=True` |
| Writes | the image, and the capture's `CaptureReview` (outcome right, corrected, unreadable, not_front) | the image only |
| Stale-edit guard | none | `expected_reviewed_at` |
| Exam picture | no guard | no guard (the page hides the editor) |
| Undo | `DELETE .../review` resets plate, background, near, kind, golden, exam, boxes and the capture | `PUT /api/images/<id>/reopen` ("Send back") clears boxes, golden, exam; keeps plate, background, near, kind |

  A picture saved on `/review` that came from a gate leaves its capture without a review on `/captures`
  (it shows in All, and in Needs a look when it has a look reason). That is the bug people feel as "which
  one do I use".
- Four write paths clear or change `exam` today: the two review routes, `_undo_review` and `_reopen`. None refuses
  an exam picture, so the fixed exam set can shrink silently. That is a bug now, independent of the merge (P1a).
- Live (11 Dec): 218 captures, all with a picture; 59 of 60 sampled already have an image record; 201 golden, 25 exam.
- Training (`pages/Training.tsx`, 336 lines): a raw dropdown of five job kinds, "epochs", JSON results, a
  Promote button that shows the reason only after the click ("Not promoted: ..."), a Task list of two tasks.
- Releases (`pages/Releases.tsx`, 275 lines): a draft form, a table with Release, Withdraw and a way to drop a
  draft, and "How each release did". It already shows "Pilot on X", "Running on the gates", Draft, Replaced and
  Withdrawn, but cannot create a pilot. `Fleet.tsx` already shows each gate's release and a "Behind" badge. No page
  guides the path from a trained model to a gate.

## 2. The idea

The unit of work is the picture. A gate capture is a picture that also carries a "The gate said" panel.
One popup, one key map, one set of rules in one module, two ways to find a picture.

## 3. The Check tab

### 3.1 List (the page)

- Nav: "Work" keeps Overview, Gates, Software, Cameras and gets "Check" in place of Captures. "Models"
  loses Review and keeps Training and Releases. "Check" stays highlighted on `/check` and on the unchanged
  `/captures/analytics` and `/captures/:id/video` (change `isActive`, `titleFor` and `routes.test.tsx`).
- Switch at the top: **From the gate** | **Training pictures**. Each side keeps its own filters, tables,
  counts, pace stats and "Start reviewing". Tables, not cards.
- A counts line above both ("12 gate captures need a look, 113 pictures need a plate"). Each count is a
  link that sets the side and the view.
- Names stay different where the filters differ, with one line of help under each view:

| Gate side (`view`) | Pictures side (`queue`) | Note |
|---|---|---|
| Needs a look (`needs-look`: has a look reason) | To review (`proposed`) | different filters; do not share a label |
| All (`all`) | n/a | |
| Checked (`checked`) | Reviewed (`reviewed`) | |
| Corrected (`wrong`: not right, not front, unreadable) | n/a | |
| Blind recheck (`audit`; renamed from "Audit": the first accepted read per plate per Oman day, typed blind) | AI audit (`audit`: a sample of AI auto-accepted images) | two different checks |
| n/a | No proposals, Plate missing (`needs_plate`), Auto-accepted, Rejected (`unusable`), Test pictures (`golden`) | |
| n/a | the "Rear or side box" filter (`rear`) | kept; it finds human `rear_side` boxes |

### 3.1b Order

`taken_at` already exists in `anpr_core.exam`. Pictures with neither a stored time nor a file-name time sort
last, then by id (a test covers it). Pagination is stable.

| View | Default order | Why |
|---|---|---|
| Gate: all, needs a look, checked, corrected | newest first (as today) | |
| Gate: Blind recheck | random with a fixed seed (the button sets `sort=random&seed=audit`) | the sample must not be picked by time |
| Pictures: To review (`proposed`) | most unsure first (`review_priority`) | doc 24 decision 7: triage order |
| Pictures: Plate missing | golden first, then newest | doc 24 decision 7; the golden plates are the exam the reader is marked on |
| Pictures: Reviewed, Rejected | newest decision first (`reviewed_at`; already descending) | people look for what they just did |
| Pictures: AI audit | a fixed hash order | the sample must not be picked by time |
| Pictures: Test pictures, Auto-accepted, No proposals | newest picture first (was by id) | no reason to keep id order |

New: `sort` (`newest`, `oldest`) on `GET /api/images` and in `ImageQuery` (which is `extra="forbid"`), passed through
the neighbours call so the popup's Next follows the same order, and in the page address. Without `sort` the
view's own order applies. This is hub work and sits in P3. Tests: each view's order, `sort`, pictures with no time,
neighbours under each order.

### 3.2 Address

`/check?side=gate|pictures&<that side's own params>&open=<id>`. `side` is optional; a missing or unknown
value means `gate`. Redirects and in-app links always set it. Each side keeps its native params, unchanged:
- gate: `gate`, `camera`, `view`, `decision`, `backend`, `hours`, `from`, `to`, `version`, `release`,
  `reason`, `exam`, `near`, `sort`, `seed`, `twins`, `q`, `page` (starts at 0), `open` = event id;
- pictures: `queue`, `device`, `rear`, `sort` (new), `q`, `page` (starts at 1), `open` = image id.

Switching the side drops the other side's params. No lookup guesses the side from `open`.

### 3.3 The popup (`CheckDialog`, with one form, `CheckForm`)

Left: the picture with boxes, in `BoxEditor`. Right:

1. **What is in the picture?** Front | Not a front. Not a front then asks Rear | Side | No vehicle
   (`not_front_kind` = `rear`, `side`, `no_vehicle`). Front asks "close enough to read?".
   - Gate side: nothing is pre-answered (as today: a rear passed as a front would train wrongly). "Close
     enough" is required for a front.
   - Pictures side (new): pre-answered from the boxes (a `truck_front` box means Front; only a `rear_side` box
     means Not a front, Rear). "Close enough" is asked and required only when the picture has a capture
     (`event_id`), because the exam picks fronts only from pictures with `event_id` and `near_enough=True`.
     Pictures with no capture are not asked.
2. **Plate.** Per D7. "Cannot be read" is a checkbox, as now.
3. **The gate said** (only when the picture has a capture; the pictures side fetches
   `GET /api/edge/events/<event_id>`): device read, confidence, backend answer, release, software and camera
   version, plate width, step timings, the capture's Gemini suggestion and "Ask Gemini" (it is the capture's
   own call, so it shows from either side; hidden when blind or exam). The video link is hidden when blind, as
   today. The gate side keeps its "Check this capture" toggle for captures already checked.
4. **Buttons:** Save, Next, Previous, Undo this check (gate side), Send back (pictures side), Reject (pictures
   side, only when the picture has no capture, D10), the golden toggle and "remove doubtful boxes"
   (pictures side).
5. **Other carried-over details:** drafts, pace stats and step timings, "plate-only layout" (`e`).

Key map, by side. "Gate today" and "Pictures today" are the keys that exist now; "New" marks what each side gains:

| Key | Does | Gate today | Pictures today | New |
|---|---|---|---|---|
| Enter | Save | yes | yes | |
| y / n | Front / not a front | yes | no | pictures |
| c / f | Close enough / too far | yes | no | pictures (only with a capture) |
| r / s / v | After "not a front": Rear / Side / No vehicle | yes | no (`r` converts a box to `rear_side`, `s` skips) | pictures; `r` convert is removed |
| k | Skip | no | `s` | both (`s` moves to `k`) |
| b | Back | no | yes | gate |
| ← / → | Previous / Next | yes | no | pictures |
| u | Reject | no | yes | none; hidden when the picture has a capture |
| 1 to 9 | Pick the box class to draw | no | yes | gate side, plate and front only |
| Delete, Backspace | Remove the selected box | yes | yes | |
| Tab | Fill the plate with the device-read chip | no | yes | none |
| e | Plate-only layout | no | yes | gate |

The gate editor draws only the plate and truck-front boxes and stores none for a not-front (D4), so no rear-box
tool is added there. A one-line key legend sits in the popup.

Rules carried over, and what is new:
- **Exam pictures are read-only on both sides** (no plate field, no editor). Pictures side: already so. Gate side:
  new; `EventView` gains `exam` and `image_id` (hub-computed from the image record and `image_id_for`).
- **Blind recheck and AI audit:** the device read, the backend answer and Gemini are hidden and the plate is typed
  by hand. Each side keeps its own advance behaviour after a save (the gate side moves on, as today).
- A back of a vehicle never goes to plate detection, OCR or the backend. The popup labels; it runs nothing.
- Only the vehicle nearest the camera counts: one front box, as now.
- Navigation: the gate side follows the server order of the list; the pictures side follows a frozen queue
  snapshot, as each does today.
- A picture whose file has not arrived (no `image_url`) shows no Check button; the hub also returns 409 on a save.

### 3.4 What each answer writes

| Answer | Image | Capture (when there is one) |
|---|---|---|
| Front, plate typed | `reviewed`, boxes as drawn, `plate_text`, `not_front_kind=None`, `background=False` | outcome right or corrected |
| Front, unreadable | `reviewed`, boxes, `plate_unreadable`, no `plate_text` | outcome unreadable |
| Not a front: rear, side or no_vehicle | `reviewed`, `not_front_kind`, `background=True` (from the kind, not the boxes), plate and unreadable cleared, `golden=False`, drawn `rear_side` boxes kept (pictures side only), no `near_enough` | outcome not_front, same kind |
| Reject (pictures side, no capture) | `unusable`, `golden=False` | none |

An exam picture is refused before any of these (section 4).

## 4. One set of rules, two doors (hub)

There is no single route. Two routes stay, because a capture's image may not exist yet (the image route returns
404 until one is made) and old clients use the event route. What is single is the rule.

- **New `packages/anpr-core/src/anpr_core/review_rules.py`** (next to `front_rules.py`): a small neutral
  `ReviewAnswer` (so the module does not import hub bodies; both bodies convert to it), `check(answer)` (one front;
  not-front forbids a front box and `near_enough`; front forbids `not_front_kind`; plate required unless
  unreadable or not-front), `fields(answer)` (table 3.4), `outcome(...)` (`_outcome` moves here from
  `edge_api.py`), and `refuse_if_exam(record)`. A contract test gives each answer to both routes and checks the
  image fields match (except kept `rear_side` boxes, which only the pictures side sends).
- **Gate side** keeps `PUT /api/edge/events/<id>/review` (creates the image through `_image_for`). New: exam 409.
  No new stale guard (out of scope). Write order: image, then event.
- **Pictures side** keeps `PUT /api/images/<id>/review` and its `expected_reviewed_at` guard. New: optional
  `near_enough` and `not_front_kind`. `ReviewBody._plate_text_or_unreadable` (`api.py` ~112) and the "an accepted
  image needs a front box" 422 (~433) change: an empty box list is allowed when a kind is set; a plate is not
  required then; `background` comes from the kind. An omitted `near_enough` or kind clears an old value on a
  re-save. Exam 409. When `record.event_id` names an event that exists, the same call writes the event's
  `CaptureReview`. **Write order here: event first, image last**, because the guard makes the image the write that
  can fail on retry: a retry after a half write repeats the event write (harmless) and then the image write passes
  its guard. The `Hub` needs `EdgeService` for this; `deps.edge` is optional, so when it is absent the call saves the
  image only (a test).
- **Backfill.** Images saved before `event_id` was traced have none. Before P4, run
  `uv run python tools/backfill_image_fields.py` (dry run by default), read the count, then `--apply`, run by the
  assistant with the owner's yes. Images it cannot match stay unlinked and save to the image only.
- **Exam guard, on all five write routes** (event review, image review, `DELETE .../review`, `PUT .../reopen`,
  `PUT .../golden`): an exam picture returns 409 with a reason. P1a ships it first, with a regression test and a
  lessons entry. Reject needs no separate case: it is the image review route.
- **Golden.** Send back and Undo still clear `golden`, deliberately: that is how a wrong golden picture is
  removed. The popup asks "this picture is in the golden set; clearing it changes the set" before it does. The
  golden set id then changes, so the champion is scored again before the next promotion (section 12).
- **Send back** (pictures side) keeps its meaning (boxes, golden cleared; plate, background, near, kind kept, as
  `.docs/24` says) and also clears the event's review. The capture then has no review: it shows in Needs a look
  when it has a look reason, else in All. The image is `proposed` with its kept answers pre-filled in the form.
  **Undo this check** (gate side) keeps today's full reset. Two operations, two names. P4 tests the capture with
  and without a look reason.
- Saving twice rewrites `reviewed_at`, as today. No idempotence claim is made.

## 5. Old addresses and callers

| Old | New |
|---|---|
| `/captures?...` | `/check?side=gate&...` (params unchanged) |
| `/captures/:eventId` (exists today as `?open=` via `CaptureLink`) | `/check?side=gate&open=:eventId` |
| `/review?queue=...&open=...` | `/check?side=pictures&queue=...&open=...` (page stays 1-based) |
| `/captures/:eventId/video`, `/watch/...`, `/captures/analytics` | unchanged; linked from the popup and the page; "Check" stays highlighted |
| `GateDetail` (route `/gates/:gateId/:tab?`, embeds `CaptureList` with `fixedDevice`) | unchanged component; its links use `/check?side=gate&gate=...` |
| `Overview` `onGoToReview` | `/check?side=pictures&queue=needs_plate` |
| Fleet "Open the queue" | `/check?side=gate&view=needs-look` |
| `analyticsLink` and the analytics back-links | `/check?side=gate&...` |

A redirect test per row. Redirects stay for at least one release. Docs that name the old tabs change in the same
commit.

## 6. Training, for a person with a tech or AI background

From the top of the page:

1. **A status line**, from `/api/models` and the tally: "Checks since the last training run: 47 (9 of the 30 gate
   checks were gate mistakes). In use now: front finder 0.918, plate finder 0.554, digit reader 71%." The model
   figures are examples; the page reads the live champions.
   - **Waiting** is images with status `reviewed`, not golden, not exam, whose `reviewed_at` is after the start
     of the last *succeeded* train or train_ocr job (a failed job trained on nothing, so it does not reset
     the count). It is counted from image records on both sides, not only the capture list or its 30-day window,
     so it replaces today's `training-tally.waiting`. A re-saved image counts again; a sent-back image does
     not (its status is no longer reviewed).
   - **Gate mistakes** is a new count: `CaptureReview` outcomes corrected, not_front or unreadable with
     `checked_at` after the same moment. Its denominator is the gate checks in that period, named in the line.
2. **Train a better model:** pick in plain words, "Find the truck front" (`truck_front`) or "Find the
   plate" (`plate`), see the time estimate (`lib/eta.ts`; time only), press Start. The plate reader (`train_ocr`,
   which trains `plate_ocr`, experimental, no champion) is under Advanced. The digit reader `plate_digits` is not
   a job: `tools/register_digit_readers.py` trains and registers it on a computer, so it shows as a read-only row
   with that note, and it is what the release strip needs.
3. **Get and prepare pictures:** three separate buttons, each one job: Get new pictures (`ingest`, asks for a
   folder), Pre-mark pictures (`prelabel`), Tidy labels (`tidy`: removes plate boxes that are not on a truck front,
   keeps the best plate per truck and rejects pictures with no front). Training jobs for different models run
   together; data jobs run alone, as the hub does now.
4. **Runs:** one sentence of outcome from the job result, with the raw JSON one click away. The result is a free
   dict today, so the sentence builder reads only keys the handlers write and falls back to the message.
5. **Models:** score by one helper (`modelScore` in `lib/releases.ts`, extended to keep the digits and letters
   split that `scoreOf` in `Training.tsx` shows for `plate_ocr`; then `scoreOf` goes), In use / Candidate /
   Retired, and for a candidate the reason it is blocked, shown before the click. For the front finder, also the
   exam verdict from the model's `front_exam` ("exam: passed, may be piloted").

Hub work: split `promote_if_better` in `registry.py` into a pure `check_promotion` that covers both branches
(detectors by `gate.decide`, readers by `ocr.decide_ocr`) plus "no champion" (a detector only; the first reader
needs only a large enough typed set) and "no golden metrics". It returns the existing `Decision` with every
failing reason as a code plus its numbers, and `lib/` maps codes to plain words with the unrounded figures
("scored 0.5370; needs 0.5590: today's 0.5536 plus 0.005, on the same 100+ golden pictures, no class more than
0.02 worse"). The reader sentence reads the values from `OcrRules`. `GET /api/models/<id>/promotion` returns 409
for a non-candidate, like promote. The promote route calls the same function, so the reason shown is the reason
used. Existing tests that assert the old reason strings move with the change.

## 7. Releases, and the path to a gate

Two tracks, drawn from the rules in `releases_api.py`, never typed in by hand. Both need a version higher than the
last (`_create`).

- **Pilot track** (the front finder only): the exam passes (`front_exam.passed`) > make a draft pinned to one gate
  > release > watch > withdraw the pilot, or go to fleet. A pilot may carry an unpromoted front finder; the plate
  finder and digit reader must be champions.
- **Fleet track:** promote > make a draft with no pin > release > watch. Every model must be a champion.
- **Pilot to fleet is two steps.** (1) The front finder must be promoted first, and promotion uses the golden gate
  (`check_promotion`), not the exam, so it can be blocked. The page shows the reason; if it stays blocked the pilot
  stays a pilot. (2) A fleet release does not reach the pilot gate while its pilot is released
  (`release_for` prefers the pinned one, and `up_to_date` follows it, so no "Behind" badge shows). The page says so,
  and the go-to-fleet action ends with "withdraw the pilot on gate X".

Page changes:
- The draft form gets "Pilot on one gate" (a device picked by name, saved as `pinned_to` at creation; it cannot
  be changed later) and lets the front finder be a candidate that passed the exam. The hub checks that `pinned_to`
  names a known device (new, with a test).
- "To all gates" makes a new draft with the next version, the same models and no pin. It is disabled, with the
  reason, until every model in it is a champion.
- Each release row names its status in words: Draft, On one gate, On all gates, Replaced (released and not current
  or pinned; derived, not a `ReleaseStatus`), Withdrawn, and the gates running it. This is a rename of what the page
  shows now, not new data. `Fleet.tsx` stays the per-gate view; no second table.
- The strip at the top shows which track the next step belongs to, from live data.
- **Watch:** per release today (`ReleaseAccuracy`) the page has events, checked and right; per device
  (`DeviceStats`) it has held, no read, checked and right. New hub work in P2: `corrected`, `not_front` and
  `unreadable` counts per release, and a per-release-per-device list. "Rears let through" is not planned: it needs a
  definition first.
- **Rollback:** Withdraw; the gate falls back on its next heartbeat (default `heartbeat_seconds` 30) plus the
  download. That is the default setting, not measured on a real gate with new weights.

## 8. Words (hover text and a short "What is this?" panel, `lib/glossary.ts`, new)

golden = "fixed test pictures the models never learn from, used to score a model"; exam = "pictures used to check the
front finder before it may go on one pilot gate"; mAP = "how well the boxes match the people's boxes, 0 to 1";
epoch = "one pass over all training pictures"; candidate = "trained, not yet the model in use (a front finder may
run on one pilot gate)"; champion = "the model in use today".

## 9. Files

| File | Change |
|---|---|
| `packages/anpr-core/src/anpr_core/review_rules.py` | create |
| `anpr_core/registry.py`, `gate.py`, `ocr.py`, `image_query.py`, `edge.py` (stats types) | modify |
| `apps/hub/src/anpr_hub/api.py`, `edge_api.py`, `releases_api.py` | modify |
| `tools/export_schema.py`, `apps/web/src/api/types.gen.ts` | modify, regenerate |
| `apps/web/src/components/CheckDialog.tsx`, `CheckForm.tsx`, `GateSaid.tsx` | create |
| `apps/web/src/components/CaptureCheck.tsx`, `ReviewDialog.tsx`, `ReviewEditor.tsx` | delete (P5; behaviour moves to `CheckForm`) |
| `apps/web/src/components/CapturePicture.tsx`, `BoxEditor`, `ReviewTable.tsx` | keep |
| `apps/web/src/pages/CaptureView.tsx` | modify: the gate panel `GateSaid` replaces most of it |
| `apps/web/src/pages/CaptureList.tsx`, `Review.tsx` | modify: become the two tab bodies; `Check.tsx` (create) holds the switch |
| `apps/web/src/pages/Training.tsx`, `Releases.tsx`, `routes.tsx`, `lib/releases.ts`, `lib/captures.ts`, `lib/review.ts` | modify |
| `apps/web/src/lib/glossary.ts` | create |
| `ReviewPopup.test.tsx` and the other old tests | move to the new components; none deleted |
| `.docs/overnight-status.md`, `.docs/lessons-learned.md`, docs that name `/captures` and `/review` | modify |

## 10. Phases, hours and tests

| # | Phase | Hours | Tests | When |
|---|---|---|---|---|
| P0 | Plain labels, glossary, outcome sentences, one Advanced fold on Training and Releases | 6 | a test per sentence builder; render tests | before Mon 14 |
| P1a | Exam guard on five routes (`review_rules.refuse_if_exam`, hub only) | 3 | 409 per route; the exam flag survives; lessons entry | before Mon 14 |
| P1b | `check_promotion` (detector and reader), `GET /api/models/<id>/promotion`, plain reasons, tally and gate-mistakes count, reason beside Promote | 11 | a rule per case (detector, reader, none, no metrics); route 409; promote and check agree; tally counts a re-save and not a sent-back image; a failed job does not reset it | before Mon 21 |
| P2 | Releases: two tracks, pilot draft form, "to all gates" with its disabled reason, status words, `pinned_to` check, per-release and per-device counts | 14 | strip per data case; pilot needs a named gate; unknown gate 409; pinned draft is not fleet; widening disabled for a candidate; stats per device | before Mon 21 |
| P3 | `/check` shell: nav and highlight, switch, address, redirects, order and `sort` through `ImageQuery` and neighbours, `CheckDialog` wrapping the existing editors, `GateSaid`, `EventView.exam` and `image_id` | 14 | a redirect per row; address round trip; open by link; blind and exam hidden; order per view; pictures with no time; neighbours under each order | after Tue 15 |
| P4 | `review_rules.py` for both routes, validators, image route writes the capture, backfill, Send back clears the event, `CheckForm` and key map, D10 | 14 | contract test per answer on both routes; missing image record on the gate side; `deps.edge` absent; half-write retry; Send back with and without a look reason; golden warning; key map per side | after P3 |
| P5 | Delete the three old components; tab bodies; optional bulk Send back and Reject bar (R6 of doc 24: it applies to pictures with no capture only); docs, lessons | 6 | old tests move; coverage floor holds | after P4 |
| P6 | Optional: one joined list | 12 | only if asked | dropped if hours run short |

Total P0 to P5: about 68 hours. The basis is the size of the files touched (Review 300 plus editor 617, Captures
415 plus check 307, Training 336, Releases 275) and the R0 to R5 actuals. Each phase is its own commit with green CI
and tests in the same commit. Contract changes follow `tools/export_schema.py`, `pnpm gen:types`, fixtures. Each bug
found gets a regression test and a `.docs/lessons-learned.md` entry.

## 11. Does it work?

- Task test with two people (one tech, one AI background) who did not build it, on the Mon 21 date or after:
  check five gate captures and five training pictures; say why the new plate model was not promoted; find which
  gate runs release X; make a pilot draft. Pass bar: zero wrong-tab turns; at most two glossary lookups each; all
  four in 15 minutes; and the median time per saved picture no more than 10% above the R5 baseline (or, if the
  baseline is dropped, above the median of the first run).
- Not verified until run: the save time of the changed routes on the live hub, a real phone, the pilot flow on a
  real gate.

## 12. Captures as training and test data

12.1 What happens today (checked in code): a saved capture decision adopts the picture as a reviewed image
(`image_id` on the event). `assign_splits` uses it: one vehicle's pictures fall on one side (train or
validation), golden and exam pictures and their vehicles are excluded from training, and untrusted pictures are
excluded. **Golden is the promotion gate for all three models** (`decide` for the two detectors, `decide_ocr` for
the readers) and needs the same golden set for candidate and champion. **The exam is an extra gate for the front
finder**, before it may run on one pilot gate. Golden has 201 and the exam 25 (live, 11 Dec). The gate's real
accuracy comes from the checks themselves (right, corrected, not front, unreadable) per release.

12.2 What the plan adds, small:
- **Show the checks that teach most.** A gate read that was wrong is worth more than one that was right. The
  counts line on `/check` and the Training status line say "9 of the 30 gate checks were gate mistakes", from the
  new count in section 6 (P1b), not from the `wrong` view, which counts by capture window.
- **Count every new check** from either side (section 6).
- **Grow the tests from real traffic**, by the routes that exist and a person running them, never automatically,
  after the Mon 14 measurement:
  - golden top-up (`POST /api/golden/sample`) takes reviewed pictures that are not background;
  - exam v2 (`POST /api/exam/sample`, `fronts=160`) takes only checked captures that have `event_id`, and fronts
    only with `near_enough=True`. That is why the backfill and the "close enough" question on the pictures side
    matter.
  - **A golden top-up changes the golden set.** The gate refuses a candidate measured on a different set than the
    champion, so after a top-up the champion is scored again on the new set before the next promotion (one GPU
    run). Old candidate scores go stale. The status line shows the golden set id.
- **Train** with the existing jobs. **Test** with the gates in the hub: golden and exam scores, then a pilot on one
  gate, then the per-release right and corrected share.
- **Rules that do not change:** no tuning against the golden set; no promotion without the gates; the owner presses
  each gate; a model that is not better is not promoted (all four retrains on 11 Dec were blocked this way).
- Not in scope: a new automatic retrain loop, a rolling "fresh test" set (YAGNI until the golden top-up shows it
  is needed).

## 13. Risks

- The page checkers use all day changes. Mitigation: D1 order, redirects, the old components stay until P5, and a
  revert is one commit (the merge commits are separate from P0 to P2).
- Two records change in one save. Mitigation: the write orders in section 4, a retry heals a half write, `backfill`
  repairs links.
- Exam pictures can be changed from four paths today. Mitigation: P1a, first, with tests.
- Send back and Undo still clear golden. Mitigation: a warning in the popup, and a champion re-score.
- Old images without `event_id` stay unlinked after backfill. They save to the image only.
- The two lists have up to 10 s of cache lag between them (doc 24 decision 8). A saved capture may show on the
  other side a moment late.
- Keys change for pictures-side checkers (`s` to `k`, `r`). A one-line key legend sits in the popup.
- Pictures with no time sort last in newest-first views.
- A pilot stays on its gate after a fleet release until withdrawn. The page says so.
- Reject is no longer offered on gate-origin pictures (D10); a person who relied on it must pick a not-front kind.
- Out of scope: the Gemini suggestion on image proposals (R7, parked; the capture's own Gemini stays), Jetson, a
  new training lane, a stale guard on the gate side.
