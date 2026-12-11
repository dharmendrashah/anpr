# 25. One Check tab, and simpler Training and Releases: plan

Status: plan only, nothing built. Written Fri 11 Dec. Revision 6 (after four rounds of eight reviews, and the
owner's note on training data and order).

## 0. Decisions for the owner (each has a default; say "go" to take them all)

| # | Question | Default | Why |
|---|---|---|---|
| D1 | When is each part built? | Before Mon 14: P0 (plain words) and P1a (the exam guard, a bug fix). Before Mon 21: P1b (promotion reason, sample `since`) and P2 (Releases), 27 hours, built first, Mon 14 to Thu 17. After the Tue 15 baseline: P3 to P5 (the merge), 38 hours. Total 74 hours. At 8 productive hours a day of assistant sessions that is about 9 working days, so the merge lands Thu 24 Dec at the latest, and Fri 18 is not possible. If hours run short, P5 and P2 slip first and P6 is dropped. | `/review` was rebuilt this week and its R5 baseline is not taken. A merge first would measure a page that no longer exists. About 74 hours is more than doc 22 left spare, so the order is the cut line. |
| D2 | Name and address | "Check", at `/check`. Old addresses redirect. | People "check" pictures today. |
| D3 | Two lists or one? | Two lists behind one switch ("From the gate" / "Training pictures") and one popup. A joined list is P6, only if people still ask. | 218 captures and about 3,900 images have different filters and sizes. One popup removes the confusion. |
| D4 | Rear or side: must a person draw a box? | No. On the pictures side a drawn `rear_side` box is kept and the box tool stays. The gate side stores no boxes for a not-front, as today. | A forced box slows every check. `/review` R4 (counting human `rear_side` boxes, 0 now) stays as it is. |
| D5 | Training page | Two groups up front: "Train a better model" and "Get and prepare pictures". Epochs and other settings sit under "Advanced". | An AI person finds them; others do not need them. |
| D6 | Who presses a release to a gate? | You, as now. The page names the gate, the models and the version it replaces, then asks for the press. | Nothing goes to a gate without your yes. |
| D7 | Plate field and pre-answers | Gate side keeps today's pre-fill with the device read. Pictures side starts empty with the read as a chip. Blind views (Blind recheck, AI audit) start empty and pre-answer nothing on both sides. Exam pictures are read-only and have no form. | Pre-fill is the fast path when the read is right. Empty avoids anchoring. No measurement of the trade exists, so no daily flow changes. Ask again after the baseline. |
| D8 | Order of the lists | Two kinds of "newest": **Newest picture** is the time the picture was taken (`taken_at`: stored capture time, else the time in the file name; pictures with neither go last). **Newest decision** is when it was checked. Each view's default is in 3.1b: newest picture wherever no reason says otherwise. The gate side keeps its four orders (newest, oldest, least sure, random); the pictures side gets Newest picture, Oldest picture and "This view's order". The control is disabled in the two sample views. | You asked to see the data in descending order. Least sure first and the blind samples are on purpose, so they stay unless you say otherwise. |
| D9 | How captures feed training and tests | Use what exists (section 12). Checked captures train. Golden and exam grow from new checks by the existing sample routes, run by a person after the Mon 14 gate measurement day (`.docs/00-current-scope-and-decisions.md`). Nothing is tuned on golden. A top-up has a cost: detector candidates scored on the old golden set must be retrained, so top-ups are rare and batched. No top-up while a `plate_ocr` champion exists, until `train_ocr` re-measures its champion (section 12). Top-ups take only pictures checked after the newest training run started (a `since` parameter, P1b). | Keeps your rules: no tuning on golden, no promotion without the gates. |
| D10 | Reject on a picture that came from a gate | Not offered. The person picks Not a front (rear, side, no vehicle) or Cannot be read, which also closes the capture. Reject stays for pictures with no capture. A list row knows only `event_id`, so it hides Reject for any row that has one; the hub (the event exists, else 409) is the final judge. | A reject cannot be a capture answer. A blurry front is closed as "cannot be read", and that is not counted as a gate mistake (section 6). |

## 1. What confuses people today (checked in code; live figures are from 11 Dec and could not be shown to the reviewers)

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
- Exam pictures are not protected today. The two review routes overwrite their labels; Reject, `_undo_review` and
  `_reopen` clear the exam flag. Only `PUT .../golden` already refuses (golden on an exam picture), and
  `PUT .../exam` is the deliberate way out. This is a bug now, independent of the merge (P1a).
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
  loses Review and keeps Training and Releases. `isActive` lists the routes: `/check` and `/captures/*`
  (analytics, video) light "Check"; `/watch/*` keeps its current highlight. Change `isActive`, `titleFor` and
  `routes.test.tsx`.
- Switch at the top: **From the gate** | **Training pictures**. Each side keeps its own filters, tables
  and counts. The pictures side keeps pace stats and "Start reviewing"; the gate side has neither today and is not
  given them. The gate bulk bar ("Read is right", "Not a front") stays on the gate side and goes through
  `review_rules` and the exam guard. The gate list's tally line stays (checked today, the not-front pool, set aside
  for the exam); its "Waiting" figure is replaced by the section 6 count. Tables, not cards.
- A counts line above both ("12 gate captures need a look, 113 pictures need a plate, 9 of 30 gate checks since
  the last training run were corrected or not a front"). Each count is a link that sets the side and the view; the last is plain text.
- Names stay different where the filters differ, with one line of help under each view. One word for the fixed
  scoring pictures: "Golden" (the button, the toggle, the view and the glossary); the exam is a separate set,
  called "Exam".

| Gate side (`view`) | Pictures side (`queue`) | Note |
|---|---|---|
| Needs a look (`needs-look`: has a look reason) | To review (`proposed`) | different filters; do not share a label |
| All (`all`) | n/a | |
| Checked (`checked`) | Reviewed (`reviewed`) | |
| Corrected (`wrong`: not right, not front, unreadable) | n/a | wider than the counts line, which leaves out "cannot be read" (section 6); the help line says so |
| Blind recheck (`audit`; renamed from "Audit": the first accepted read per plate per Oman day, typed blind) | AI audit (`audit`: a sample of AI auto-accepted images, `audit_pending`) | two different checks |
| n/a | No proposals, Plate missing (`needs_plate`), Auto-accepted, Rejected (`unusable`), Golden (`golden`) | |
| n/a | the "Rear or side box" filter (`rear`) | kept; it finds human `rear_side` boxes |

### 3.1b Order

`taken_at` already exists in `anpr_core.exam` and is public; the pictures side reuses it. The sort key puts pictures with no
time last in both directions, then by id ascending (an explicit key, not a flipped sort). A test covers it.

| View | Default order | Why |
|---|---|---|
| Gate: all, needs a look, checked, corrected | newest picture (as today) | |
| Gate: Blind recheck | random with a fixed seed (the button sets `sort=random&seed=audit`) | the sample must not be picked by time |
| Pictures: To review (`proposed`) | most unsure first (`review_priority`) | doc 24 decision 7: triage order |
| Pictures: Plate missing | golden first, then newest picture | doc 24 decision 7; the golden plates are the exam the reader is marked on |
| Pictures: Reviewed, Rejected | newest decision (`reviewed_at`; already descending) | people look for what they just did |
| Pictures: AI audit | by id (as today) | the sample is already fixed by `audit_pending`; time must not change which are shown |
| Pictures: Golden, Auto-accepted, No proposals | newest picture (was by id) | no reason to keep id order |

New: `sort` (`newest`, `oldest`; picture time) on `GET /api/images` and in `ImageQuery` (which is
`extra="forbid"`), passed through the neighbours call so the popup's Next follows the same order, and in the page
address. Without `sort` (or with "This view's order") the view's own order applies; an explicit sort replaces it,
including golden first in Plate missing. The gate side keeps its four `SORTS` values and Blind recheck keeps
`sort=random&seed=audit`. The control is disabled in Blind recheck and AI audit. Gate Checked and Corrected sort by
picture time, as today.
Hub work; it sits in P3. Tests: each view's order, `sort`, pictures with no time, neighbours under each order, "This view's order".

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
   - **A picture "has a capture"** when its `ImageView.event_id` is set. The popup then reads the event with
     `GET /api/edge/events/<id>?neighbours=0` (new: it skips the list scan `_select`, so it is light and cannot
     return 422). 404 means a dangling id and the picture counts as no capture (a test). Any other failure shows an
     error and blocks Save; it never falls back to an image-only save, which would leave the capture unreviewed.
     With `deps.edge` absent the hub cannot check: Reject is allowed and the save is image only (a test).
   - Gate side: nothing is pre-answered (as today: a rear passed as a front would train wrongly). "Close
     enough" is required for a front.
   - Pictures side with a capture (new): the question is asked and required (Front or Not a front; close enough for
     a front). It is pre-answered from the stored `not_front_kind`, `background` and `near_enough` when a person
     already checked the image: status `reviewed`, or `proposed` with any of `plate_text`, `near_enough`,
     `not_front_kind` set (a Send back that kept its answers; a gate-side Undo resets them, so it pre-answers
     nothing, a test); else from human-drawn boxes; AI-proposed boxes and the blind views pre-answer nothing.
     The form starts from the device's boxes (`event.detections`) unless a person already drew boxes.
   - Pictures side with no capture: no question is asked. Save derives it from the boxes, as today: one
     `truck_front` box is a front; a lone `rear_side` box is a not-front with kind `None`; anything else is the
     existing 422. So To-review pictures need no extra key. "Close enough" is asked only with a capture, because the exam picks fronts only from pictures with an event and
     `near_enough=True`. The hub does not enforce it; the `near=unanswered` filter finds the rest.
   - Focus (pictures side): whenever a question is asked and unanswered (a picture with a capture), focus starts on
     the page, so y/n/c/f work. It moves to the plate field after `c` or `f`, or after `r`, `s` or `v`, only when a
     plate is needed. With no capture, focus starts in the plate field as today. Today `ReviewEditor` ignores keys
     while an input has focus and autofocuses the plate field. A P4 test per case.
   - Plate-only layout (pictures side, `e` leaves it): a picture with a capture and an unanswered question opens in
     the full layout, so the keys work.
2. **Plate.** Per D7. "Cannot be read" is a checkbox, as now.
3. **The gate said** (only when the picture has a capture; the pictures side fetches the event): device read,
   confidence, backend answer, release, software and camera version, plate width, step timings, the capture's
   Gemini suggestion and an "Ask Gemini" button. On the gate side Gemini is asked when the check opens, as today;
   on the pictures side it is a button only (cost, and it avoids anchoring). Hidden in blind views and for exam
   pictures. The video link is hidden when blind, as today. The gate side keeps its "Check this capture" toggle
   exactly as today.
4. **Buttons:** Save, Previous, Next, Undo this check (gate side), Send back (pictures side), Reject
   (pictures side, only when the picture has no capture, D10), the golden toggle and "remove doubtful boxes"
   (pictures side). On an exam picture the editor, Undo, Send back, Reject and the golden toggle are hidden; the
   hub refuses them too (section 4). `EventView` also gains `golden`, for the golden warning (section 4).
5. **Other carried-over details:** drafts, pace stats and step timings.

Key map, by side. "Gate today" and "Pictures today" are the keys that exist now; "New" marks what each side gains:

| Key | Does | Gate today | Pictures today | New |
|---|---|---|---|---|
| Enter | Save | yes | yes | |
| y / n | Front / not a front | yes | no | pictures (only with a capture) |
| c / f | Close enough / too far | yes | no | pictures (only with a capture) |
| r / s / v | After "not a front": Rear / Side / No vehicle | yes | no (`r` converts a box to `rear_side`, `s` skips) | pictures, only with a capture; `r` convert is removed |
| k | Next, without saving (same as →) | no | `s` | both (`s` moves to `k`) |
| b | Back to the last picture you saved (a history of this session, up to 30) | no | yes | gate |
| ← / → | Previous / Next in the list | yes | no | pictures |
| u | Reject | no | yes | none; hidden when the picture has a capture |
| 1 to 9 | Pick the box class to draw | no | yes | gate side, only the digits for the plate and truck-front classes |
| Delete, Backspace | Remove the selected box | yes | yes | |
| Tab | Fill the plate with the device-read chip | no | yes | none |
| e | Leave the plate-only layout | no | yes | none (pictures side only) |

The gate editor draws only the plate and truck-front boxes and stores none for a not-front (D4), so no rear-box
tool is added there. A one-line key legend sits in the popup.

Rules carried over, and what is new:
- **Exam pictures are read-only on both sides.** Pictures side: already so. Gate side: new. `EventView` gains
  `exam` and `image_id`, taken from the cached record list (one read per page, not per row).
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
| Front, cannot be read | `reviewed`, boxes, `plate_unreadable`, no `plate_text` | outcome unreadable |
| Not a front: rear, side or no_vehicle | `reviewed`, `not_front_kind`, `background=True` (from the kind, or from a lone `rear_side` box with no kind, as today), plate and unreadable cleared, `golden=False`, drawn `rear_side` boxes kept (pictures side only), no `near_enough` | outcome not_front, same kind |
| Reject (pictures side, no capture) | `unusable`, `golden=False` | none |

How the outcome is judged: right when the typed plate's digits equal the device's digits (the device reads digits only, so added
letters are not a correction) and the boxes are within 0.01 of the frame of the device's boxes (`event.detections`),
else corrected. For a picture with a capture the pictures-side form starts from the
device's boxes unless a person already drew boxes, so an untouched right read saves as `right` from either side
(a contract test).

## 4. One set of rules, two doors (hub)

There is no single route. Two routes stay, because a capture's image may not exist yet (the image route returns
404 until one is made) and old clients use the event route. What is single is the rule.

- **`packages/anpr-core/src/anpr_core/review_rules.py`** is created in P1a with `refuse_if_exam(record)` and grows in
  P4. Final content: a small neutral `ReviewAnswer` (the module does not import hub bodies; both bodies convert to
  it), `check(answer)` (one front; a rear or side box never lies on a front, `rear_on_front`; at most 12 boxes; not-front
  forbids a front box, a plate and `near_enough`; front forbids `not_front_kind`; plate required unless unreadable or
  not-front). `validate_capture_review(record, answer)` adds the picture checks (the file has arrived, the image
  exists) and is step 1 on both routes, `fields(answer)` (table 3.4) and `outcome(...)`
  (`_outcome` moves here from `edge_api.py`). A contract test gives each answer to both routes and checks the
  image fields match (except kept `rear_side` boxes, which only the pictures side sends).
- **`_apply_review` is split** in `edge_api.py` into `write_image(...)` and `write_capture_review(record, ...)` (the
  event half, in `EdgeService`; the pictures route loads the record and passes it in, and `trace_event` stays in the
  image half). The gate route calls both, image then event, as today. The pictures route calls only
  `write_capture_review` before its own image save. The two orders differ on purpose: on the gate side the image
  is the record that may not exist yet; on the pictures side the image exists and the capture is the half that
  can lag. Both writes take one `now`, so `checked_at` and `reviewed_at` agree.
- **Order on the pictures side:** (1) validate (`validate_capture_review`), (2) the exam check, (3) the `expected_reviewed_at` guard, then
  (4) the event write, then (5) the image write. Every 409 and 422 happens before step 4, so a refused save
  touches nothing. Because the guard is checked before step 4 and the image is written last, a retry after a
  failed step 5 repeats the event write (harmless) and then passes the guard. Tests: a stale or invalid save leaves the capture
  untouched; a failure at step 5 followed by a retry succeeds; `deps.edge` absent saves the image only.
- **Pictures-side validators** (`ReviewBody._plate_text_or_unreadable`, `api.py` ~112, and the "an accepted image
  needs a front box" 422, ~433): optional `near_enough` and `not_front_kind`; an empty box list is allowed when a
  kind is set; a plate is not required, and stays forbidden on a rear or side body; `background` comes from the kind; a body with no kind and only a
  `rear_side` box is still a not-front with kind `None` (old clients and tests); an omitted `near_enough` or kind
  clears an old value on a re-save. `Reject` on a picture whose event exists returns 409 (D10); with `deps.edge` absent it is allowed.
- **Wiring:** `Hub` needs `EdgeService` (`HubDeps.edge` is optional), so `wiring.py` changes.
- **Backfill.** Images saved before `event_id` was traced have none. Before P4, run
  `uv run python tools/backfill_image_fields.py` (dry run by default), read the count, then `--apply`, run by the
  assistant with the owner's yes. It only fills `event_id` and related fields; it does not repair a capture whose
  image is still `proposed`. Images it cannot match stay unlinked and save to the image only.
- **Exam guard (P1a), on the four functions that change an exam picture:** `_apply_review` (the event route and
  bulk), `_review` (so Reject), `_undo_review` and `_reopen`. Each calls `review_rules.refuse_if_exam(record)`,
  which raises a core `ExamLocked` error (core cannot import `HttpError`); the hub maps it to 409, so bulk's
  existing handler reports the picture as skipped. After the P4 split the guard stays on the event half. A test per function and one for bulk. `PUT .../golden`
  already refuses and needs no change. **`PUT /api/images/<id>/exam` stays open on purpose** as the way out of the
  exam (a test that it still works); the 409 message names it.
- **Golden.** Any save that changes a golden picture's plate, boxes or kind, or clears its golden flag (a not-front
  save, Reject, Send back, Undo), asks first in the popup: "this picture is in the golden set; this changes the
  set". It changes the golden id of each task whose labels changed: a plate edit changes the plate reader's set only,
  a box or kind change the detector's (section 12). A P4 test per case.
- **Send back** (pictures side) keeps its meaning (boxes, golden cleared; plate, background, near, kind kept, as
  `.docs/24` says) and also clears the event's review, event first, image last, with the same retry test. The capture then has no review: it shows in Needs a look
  when it has a look reason, else in All. The image is `proposed` with its kept answers pre-filled.
  **Undo this check** (gate side) keeps today's full reset. Two operations, two names.
- Saving twice rewrites `reviewed_at`, as today. No idempotence claim is made.

## 5. Old addresses and callers

| Old | New |
|---|---|
| `/captures?...` | `/check?side=gate&...` (params unchanged) |
| `/captures/:eventId` (exists today as `?open=` via `CaptureLink`) | `/check?side=gate&open=:eventId` |
| `/review?queue=...&open=...` | `/check?side=pictures&queue=...&open=...` (page stays 1-based) |
| `/captures/:eventId/video`, `/captures/analytics` | unchanged; linked from the popup and the page; "Check" stays highlighted |
| `/watch/...` | unchanged; keeps its current highlight |
| `GateDetail` (route `/gates/:gateId/:tab?`, embeds `CaptureList` with `fixedDevice`) | stays; the embedded list opens `CheckDialog` in place (as it opens the old dialog now); its links use `/check?side=gate&gate=...` |
| `Overview` `onGoToReview` | `/check?side=pictures&queue=needs_plate` |
| Fleet "Open the queue" | `/check?side=gate&view=needs-look` |
| `analyticsLink` and the analytics back-links | `/check?side=gate&...` |

A redirect test per row. Redirects stay for at least one release. Docs that name the old tabs change in the same
commit.

## 6. Training, for a person with a tech or AI background

From the top of the page:

1. **A status line**, from `/api/models` and the tally: "Up to 47 checks since the last training run (9 of the 30
   gate checks were wrong). In use now: front finder 0.918, plate finder 0.554, digit reader 71%." The model
   figures are examples; the page reads the live champions.
   - **Waiting** is images with status `reviewed`, not golden, not exam, whose `reviewed_at` is after the
     `started_at` of the newest succeeded `train` or `train_ocr` job (the export reads the data when the job starts;
     `created_at` is earlier, and a failed job trained on nothing, so neither resets the count). Either job type resets it; one line covers both. It is an upper bound, because pictures
     that touch the exam or are untrusted are not trained on. It is counted from image records on both sides, not
     the 30-day capture window, so it replaces today's `training-tally.waiting` (`TrainingTally` in `edge_api.py`
     and its consumer `CaptureList` move together; a P1b test). `added_today` stays as it is: gate checks only,
     labelled "gate checks today". A re-saved image counts again; a
     sent-back image does not.
   - **Wrong reads** is a new count of `CaptureReview` outcomes corrected or not_front, on events where the device
     had read digits, with `checked_at` after the same moment, out of all gate checks in that period. A rear the
     gate correctly held is not a wrong read. "Cannot be read" is not counted: a blurry front is not the gate's
     mistake. The Corrected tab is wider on purpose (3.1). It reads the events over the existing 30-day window, so if the last run is older
     than 30 days the line says "in the last 30 days".
2. **Train a better model:** pick in plain words, "Find the truck front" (`truck_front`) or "Find the
   plate" (`plate`), see the time estimate (`lib/eta.ts`; time only), press Start. The plate reader (`train_ocr`,
   which trains `plate_ocr`, experimental, no champion) is under Advanced. The digit reader `plate_digits` is not
   a job: `tools/register_digit_readers.py` registers readers trained in `experiments/ocr_finetune/` (the second
   one, about 80%, is a candidate), and its score is on a fixed 150-plate set (`digits-150`). Its row has no train
   button, but it shows the promotion reason and a Promote button for a candidate, with that note.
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
(detectors by `gate.decide` with `GateConfig`, readers by `ocr.decide_ocr` with `OcrGateConfig`) plus "no champion"
(a detector only; the first reader needs at least `min_images` typed plates, now 50, and `min_exact`, now 50%) and
"no golden metrics". `Decision` keeps its `reasons` strings (the train handler stores them in `gate.reasons`) and
gains `findings`: a tuple of a code plus its numbers. `lib/` maps codes to plain words with the unrounded figures
("scored 0.5370; needs 0.5586: today's 0.5536 plus 0.005, on the same 100+ golden pictures, no class more than
0.02 worse"). To avoid one call per candidate, `GET /api/models` embeds `promotion` for candidates only, computed
by the same function the promote route calls, so the reason shown is the reason used. Existing tests that assert
the old reason strings move with the change.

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
- The draft form gets "Pilot on one gate" (a device, a gate's one device, picked by name, saved as `pinned_to` at creation; it cannot
  be changed later) and lets the front finder be a candidate that passed the exam. The hub checks that `pinned_to`
  names a known device: `ReleaseService` gets a small device-ids source from `wiring.py`; when it is absent the
  pin is refused with 409 (a test).
- "To all gates" makes a new draft with the next version, the same models and no pin. It is disabled, with the
  reason, until every model in it is a champion.
- Each release row names its status in words, a rename of what the page shows now: Draft; **On one gate** = the
  newest released pilot for its device; **On all gates** = the current fleet release; **Replaced** = released, and
  neither the current fleet release nor the newest released pilot for any device (derived, not a `ReleaseStatus`);
  Withdrawn. It also lists the gates running it. `Fleet.tsx` stays the per-gate view; no second table.
- The strip at the top shows which track the next step belongs to, from live data.
- **Watch:** per release today (`ReleaseAccuracy`, in `edge_api.py`) the page has events, checked and right; per
  device (`DeviceStats`) it has held, no read, checked and right. New hub work in P2: `corrected`, `not_front` and
  `unreadable` counts per release, and a per-release-per-device list. "Rears let through" is not planned: it needs
  a definition first.
- **Rollback:** Withdraw; the gate falls back on its next heartbeat (`heartbeat_seconds`, default 30 in `EdgeConfig`)
  plus the download. That is the best case: the 1800 s `RETRY_AFTER_SECONDS` wait applies only to a version that
  failed to install. If the last release is withdrawn, the offer has no release (`OfferResponse.release` is
  `None`) and the gate stays on what it runs; the page says so. Not measured on a real gate with new weights.

## 8. Words (hover text and a short "What is this?" panel, `lib/glossary.ts`, new)

golden = "fixed test pictures the models never learn from, used to score a model"; exam = "pictures used to check the
front finder before it may go on one pilot gate"; mAP = "how well the boxes match the people's boxes, 0 to 1";
epoch = "one pass over all training pictures"; candidate = "trained, not yet the model in use (a front finder may
run on one pilot gate)"; champion = "the model in use today".

## 9. Files

| File | Change |
|---|---|
| `packages/anpr-core/src/anpr_core/review_rules.py` | create (P1a, grown in P4) |
| `anpr_core/registry.py`, `gate.py`, `ocr.py`, `image_query.py` | modify; `exam.py` modify (the `since` filter); `taken_at` is reused |
| `apps/hub/src/anpr_hub/api.py`, `edge_api.py` (also the stats types, `TrainingTally`, `EventView`), `releases_api.py`, `wiring.py` | modify |
| `tools/export_schema.py`, `apps/web/src/api/types.gen.ts`, `apps/web/src/api/client.ts` | modify, regenerate |
| `apps/web/src/components/CheckDialog.tsx`, `CheckForm.tsx`, `GateSaid.tsx`, `pages/Check.tsx` | create |
| `apps/web/src/components/CaptureCheck.tsx`, `ReviewDialog.tsx`, `ReviewEditor.tsx` | delete (P5; behaviour moves to `CheckForm`) |
| `apps/web/src/lib/captureReview.ts` | delete (P5; moves into `CheckForm`) |
| `apps/web/src/lib/rear.ts` and its test | rewrite (the `r` convert key goes) |
| `apps/web/src/components/CapturePicture.tsx`, `BoxEditor`, `ReviewTable.tsx` | keep |
| `apps/web/src/pages/CaptureView.tsx` | modify: `GateSaid` replaces most of it |
| `apps/web/src/pages/CaptureList.tsx`, `Review.tsx` | modify: become the two tab bodies |
| `apps/web/src/pages/Overview.tsx`, `Fleet.tsx`, `GateDetail.tsx`, `CaptureAnalytics.tsx`, `lib/analytics.ts` | modify (links) |
| `apps/web/src/pages/Training.tsx`, `Releases.tsx`, `lib/releases.ts`, `lib/captures.ts`, `lib/review.ts` | modify |
| `apps/web/src/routes.tsx`, `routes.test.tsx` | modify (nav, `isActive`, `titleFor`, redirects) |
| `apps/web/src/lib/glossary.ts` | create |
| `ReviewPopup.test.tsx` and the other old tests | moved or rewritten; none dropped without a replacement |
| `.docs/overnight-status.md`, `.docs/lessons-learned.md`, docs that name `/captures` and `/review` | modify |

## 10. Phases, hours and tests

| # | Phase | Hours | Tests | When |
|---|---|---|---|---|
| P0 | Plain labels, glossary, outcome sentences, one Advanced fold on Training and Releases | 6 | a test per sentence builder; render tests | before Mon 14 |
| P1a | `review_rules.refuse_if_exam` and the guard on the four paths | 3 | 409 per path; bulk skips with a reason; `PUT .../exam` still works; lessons entry | before Mon 14 |
| P1b | `check_promotion` (detector and reader), `findings`, `promotion` in the models list, plain reasons, tally and wrong-reads count, reason beside Promote, `since` on the two sample routes | 13 | a rule per case (detector, reader, first reader, none, no metrics); promote and check agree; tally counts a re-save, not a sent-back image, a failed job does not reset it, and uses `started_at`; wrong reads leave out a held rear and "cannot be read"; `since` takes only later checks | before Mon 21 |
| P2 | Releases: two tracks, pilot draft form, "to all gates" with its disabled reason, status words, `pinned_to` check, per-release and per-device counts | 14 | strip per data case; pilot needs a named gate; unknown or unavailable gate list 409; pinned draft is not fleet; widening disabled for a candidate; stats per device | before Mon 21 |
| P3 | `/check` shell: nav and `isActive`, switch, address, redirects, order and `sort` through `ImageQuery` and neighbours, `CheckDialog` wrapping the existing editors, `GateSaid`, `EventView.exam`, `golden` and `image_id`, `?neighbours=0` | 14 | a redirect per row; address round trip; open by link; blind and exam hidden; order per view; pictures with no time; neighbours under each order; `?neighbours=0` skips the scan; `GateDetail` opens the dialog | after Tue 15 |
| P4 | `review_rules.py` for both routes, the `_apply_review` split, validators, image route writes the capture, backfill, Send back clears the event, `CheckForm`, focus and key map, D10, golden warning | 18 | contract test per answer on both routes; untouched right read is `right`; legacy rear-only body; missing image record; dangling `event_id`; stale 409 leaves the capture alone; step-5 failure and retry; Send back with and without a look reason; key map per side; Reject 409 with an event; golden warning per case; gate side read-only for exam; `b` history; starting boxes; focus and plate-only cases; event fetch failure blocks Save; `deps.edge` absent | after P3 |
| P5 | Delete the old components; tab bodies; optional bulk Send back and Reject bar (R6 of doc 24: pictures with no capture only); docs, lessons | 6 | old tests move; coverage floor holds | after P4 |
| P6 | Optional: one joined list | 12 | only if asked | dropped if hours run short |

Total P0 to P5: about 74 hours (P6 not counted). The basis is the size of the files touched (Review 300 plus editor
617, Captures 415 plus check 307, Training 336, Releases 275) and the R0 to R5 actuals. P4 is the largest and the
contingency is that P5 slips first. Each phase is its own commit with green CI and tests in the same commit.
Contract changes follow `tools/export_schema.py`, `pnpm gen:types`, fixtures. Each bug found gets a regression
test and a `.docs/lessons-learned.md` entry.

## 11. Does it work?

- Task test with two people (one tech, one AI background) who did not build it, run when P1b to P4 have shipped (not
  before; if P2 slips, the pilot step is dropped from the test): check five gate captures and five training pictures;
  say why the new plate model was not promoted; find which gate runs release X; make a pilot draft. Pass bar:
  zero wrong-tab turns; at most two glossary lookups each; all four in 15 minutes.
- Speed bar, per side, from `reviewTimer`'s pace stats with at least 50 saved pictures: the pictures side no more
  than 10% above the R5 baseline (or, if the baseline is dropped, above the median of the first run); the gate side
  no more than 10% above its own baseline, the median gap between `CaptureReview.checked_at` of consecutive checks
  in one session (gap under 5 minutes), at least 50 checks, taken by the assistant from the hub the day before P3
  starts (the gate side has no pace stats).
- Not verified until run: the save time of the changed routes on the live hub, a real phone, the pilot flow on a
  real gate.

## 12. Captures as training and test data

12.1 What happens today (checked in code): a saved capture decision adopts the picture as a reviewed image
(`image_id` on the event). `assign_splits` uses it: one vehicle's pictures fall on one side (train or
validation), golden and exam pictures and their vehicles are excluded from training, and untrusted pictures are
excluded. **Golden is the promotion gate** (`decide` for the two detectors on the hub golden set; `decide_ocr` for the
plate reader on its typed golden plates; the digit reader on its own `digits-150` set) and needs the same set for
candidate and champion. **The exam is an extra gate for the front
finder**, before it may run on one pilot gate. Golden has 201 and the exam 25 (live, 11 Dec). The gate's real
accuracy comes from the checks themselves (right, corrected, not front, unreadable) per release.

12.2 What the plan adds, small:
- **Show the checks that teach most.** A gate read that was wrong is worth more than one that was right. The
  counts line on `/check` and the Training status line show the wrong-reads count from section 6 (P1b), not the
  `wrong` view, which counts by capture window.
- **Count every new check** from either side: `waiting` is image based on both sides (section 6).
- **Grow the tests from real traffic**, by the routes that exist and a person running them, never automatically,
  after the Mon 14 gate measurement:
  - golden top-up (`POST /api/golden/sample`, with `since`) takes reviewed pictures that are not background;
  - exam v2 (`POST /api/exam/sample`, `fronts=160`, with `since`) takes only checked captures that have `event_id`, and fronts
    only with `near_enough=True`. That is why the backfill and the "close enough" question on the pictures side
    matter.
  - **Bias.** A candidate is fine-tuned from the champion, so both may have seen a picture a top-up moves into a
    test set. For golden that flatters the champion as much as the candidate, so the gain is not inflated. For the
    exam, which scores the candidate alone, it flatters the candidate: the unsafe direction. So both sample routes
    take a `since` (P1b): only pictures checked after the newest training run started. Top-ups are rare and batched.
  - **A golden top-up changes the golden set**, and the gate refuses a candidate and champion measured on
    different sets. What happens next, in the code as it is: for detectors the next `train` job re-measures the
    champion on the new set, and candidates measured on the old set must be retrained; for `plate_ocr` there is no
    champion today, and `decide_ocr` then skips the same-set check, so a candidate can still be promoted on the old
    set (50 plates, 50% exact). Once a reader is champion the same-set rule applies, and `train_ocr` never
    re-measures its champion, so a top-up would block every reader candidate. So: no top-up while a `plate_ocr`
    champion exists, until `train_ocr` re-measures its champion (about 3 hours, taken then, not planned now);
    `plate_digits` is scored on the fixed `digits-150` set and is not affected. No new job is added now. The status
    line shows the golden set id as the models list reports it for each model's metrics (`golden_version`).
- **Train** with the existing jobs. **Test** with the gates in the hub: golden and exam scores, then a pilot on one
  gate, then the per-release right and corrected share.
- **Rules that do not change:** no tuning against the golden set; no promotion without the gates; the owner presses
  each gate; a model that is not better is not promoted (all four retrains on 11 Dec were blocked this way).
- Not in scope: a new automatic retrain loop, a rolling "fresh test" set (YAGNI until a top-up shows it is needed),
  storing metrics per golden version.

## 13. Risks

- The page checkers use all day changes. Mitigation: D1 order, redirects, the old components stay until P5, and a
  revert is P3 to P5, three commits (separate from P0 to P2).
- Two records change in one save. Mitigation: the order in section 4: every refusal comes before the first write,
  and a retry heals a failed image write.
- Exam pictures can be changed from four paths today. Mitigation: P1a, first, with tests. `PUT .../exam` is the
  only deliberate way out and stays open.
- Any save that changes golden changes the golden set. Mitigation: the warning in the popup, and the retrain rule
  in section 12.
- After a golden top-up, detector candidates scored on the old set cannot be promoted until retrained. A
  `plate_ocr` champion, once made, cannot be beaten until `train_ocr` re-measures it. Mitigation: rare, batched
  top-ups, and none while a reader champion exists.
- An exam top-up can include pictures a candidate's base weights saw. Mitigation: `since`.
- The event read for a pictures-side popup can fail. Mitigation: `?neighbours=0`, and Save is blocked, not downgraded.
- Old images without `event_id` stay unlinked after backfill. They save to the image only.
- The two lists have up to 10 s of cache lag between them (doc 24 decision 8). A saved capture may show on the
  other side a moment late.
- Keys change for pictures-side checkers (`s` to `k`, `r`, focus). A one-line key legend sits in the popup.
- Pictures with no time sort last in newest-picture views.
- A pilot stays on its gate after a fleet release until withdrawn. The page says so.
- Reject is no longer offered on gate-origin pictures (D10); a person who relied on it must pick a not-front kind
  or "cannot be read".
- The nav highlight depends on an explicit route list; `routes.test.tsx` covers it.
- Out of scope: the Gemini suggestion on image proposals (R7, parked; the capture's own Gemini stays), Jetson, a
  new training lane, a stale guard on the gate side.
