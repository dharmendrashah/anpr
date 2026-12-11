# 25. One Check tab, and simpler Training and Releases: plan

Status: plan only, nothing built. Written Fri 11 Dec. Revision 3 (after the first eight reviews, and the owner's note on training data and order).

## 0. Decisions for the owner (each has a default; say "go" to take them all)

| # | Question | Default | Why |
|---|---|---|---|
| D1 | When is each part built? | P0 and P1 (plain words, the reason a model is blocked) before Mon 14. P2 (Releases) before the Mon 21 press. P3 to P5 (the merge) start after the Tue 15 baseline. | `/review` was rebuilt this week and the R5 baseline is not taken. A merge first means the baseline measures a page that no longer exists. The Releases changes do not touch `/review`. |
| D2 | Name and address | "Check", at `/check`. Old addresses redirect. | People "check" pictures today. |
| D3 | Two lists or one? | Two lists behind one switch ("From the gate" / "Training pictures") and one popup. One joined list is P6, only if people still ask. | 218 captures and about 3,900 images have different filters and sizes. One popup removes the confusion. |
| D4 | Rear or side: must a person draw a box? | No. A box is kept when one is drawn, and the box tool stays. | A forced box slows every check. `/review` R4 (counting human `rear_side` boxes, 0 now) stays as it is. |
| D5 | Training page | Two groups up front: "Train a better model" and "Get and prepare pictures". Epochs and other settings sit under "Advanced". | An AI person finds them; others do not need them. |
| D6 | Who presses a release to a gate? | You, as now. The page names the gate, the models and the version it replaces, then asks for the press. | Nothing goes to a gate without your yes. |
| D7 | Gate side: pre-fill the plate with the device read (as today), or start empty with the read as a chip (as `/review` does)? | Keep today's pre-fill on the gate side. Pictures side stays empty with a chip. Blind checks are empty on both sides. | Pre-fill is the fast path for "the read is right". Empty avoids anchoring. We have no measurement of the trade, so we do not change a flow people use all day. Ask again after the baseline. |
| D8 | Order of the lists | Newest first by capture time on both sides, in every view. A Sort control on both sides: Newest first (default), Oldest first; the gate side also keeps Least sure first and Random. | "Descending as possible" read as: the newest data first. Say if you meant the most useful first (see 12.2). |
| D9 | How captures feed training and tests | Use what exists (section 12): checked captures train; golden and exam stay fixed and are topped up from new checks by the existing sample routes; nothing is tuned on golden. The new part is showing which checks matter most. | Keeps the rules you set: no tuning on the golden set, no promotion without the gates. |

## 1. What confuses people today (checked in the code and live data, 11 Dec)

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

  A picture saved on `/review` that came from a gate leaves the capture "needs a look" on `/captures`.
  That is the bug people feel as "which one do I use".
- Live: 218 captures, all with a picture; 59 of 60 sampled already have an image record.
- Training (`pages/Training.tsx`, 336 lines): a raw dropdown of five job kinds, "epochs", JSON results, a
  Promote button that shows the reason only after the click ("Not promoted: ..."), a Task list of two tasks.
- Releases (`pages/Releases.tsx`, 275 lines): a draft form, a table with Release, Withdraw and Discard, and
  "How each release did". It shows "Pilot on X" but cannot create a pilot. `Fleet.tsx` already shows each
  gate's release and a "Behind" badge. No page guides the path from a trained model to a gate.

## 2. The idea

The unit of work is the picture. A gate capture is a picture that also carries a "The gate said" panel.
One popup, one key map, one set of rules in one function, two ways to find a picture.

## 3. The Check tab

### 3.1 List (the page)

- Nav: "Work" keeps Overview, Gates, Software, Cameras and gets "Check" in place of Captures. "Models"
  loses Review and keeps Training and Releases.
- Switch at the top: **From the gate** | **Training pictures**. Each side keeps its own filters, tables,
  counts, pace stats and "Start reviewing". Tables, not cards.
- A line of counts above both ("12 gate captures need a look, 113 pictures need a plate"). Each count is a
  link that sets the side and the view.
- Names stay different where the filters differ, with one line of help under each view:

| Gate side (`view`) | Pictures side (`queue`) | Note |
|---|---|---|
| Needs a look (`needs-look`) | To review (`proposed`) | different filters; do not share a label |
| All (`all`) | n/a | |
| Checked (`checked`) | Reviewed (`reviewed`) | |
| Corrected (`wrong`: not right, not front, unreadable) | n/a | |
| Blind recheck (`audit`: a random accepted read, typed blind) | AI audit (`audit`: a sample of AI auto-accepted images) | two different checks |
| n/a | No proposals (`new`), Plate missing (`needs_plate`), Auto-accepted, Rejected (`unusable`) | |
| n/a | Test pictures (golden) | |

### 3.1b Order

Every list shows the newest capture first by default: `captured_at` descending on the gate side
(already so: `sort=newest`, with `oldest`, `least-sure`, `random`) and on the pictures side. The pictures
side orders each queue by its own key today (`image_query._QUEUES`, each queue with a `newest_first`
flag); P3 sets every queue to capture time descending unless a queue has a stated reason (the blind AI
audit stays in a fixed random order so the sample is not chosen by time), and adds an optional `sort`
(`newest`, `oldest`) to `GET /api/images`. Pagination is stable: ties break by id. Tests: each queue's
order, the sort param, ties.

### 3.2 Address

`/check?side=gate|pictures&<that side's own params>&open=<id>`. `side` is required; a missing or unknown
`side` means `gate`. Each side keeps its native params, unchanged:
- gate: `gate`, `camera`, `view`, `decision`, `backend`, `hours`, `from`, `to`, `version`, `release`,
  `reason`, `exam`, `near`, `sort`, `seed`, `twins`, `q`, `page` (starts at 0), `open` = event id;
- pictures: `queue`, `device`, `rear`, `q`, `page` (starts at 1), `open` = image id.

Switching the side drops the other side's params. No lookup guesses the side from `open`.

### 3.3 The popup (`CheckDialog`)

Left: the picture with boxes and the existing editor (`EditableBox`, `lib/editableBox.ts`). Right:

1. **What is in the picture?** Front | Not a front. Not a front then asks Rear | Side | No vehicle
   (`not_front_kind` = `rear`, `side`, `no_vehicle`). Front asks "close enough to read?".
2. **Plate.** Pre-fill rule per D7. "Cannot be read" is a checkbox, as now.
3. **The gate said** (only when the picture has a capture): device read, confidence, backend answer,
   release, software and camera version, plate width, step timings, the Gemini suggestion and "Ask Gemini"
   (live on the gate side today; stays, and is hidden in blind and exam). A link to the video.
4. **Buttons:** Save, Skip, Back, Undo this check (gate side), Send back (pictures side), Reject (pictures
   side), the golden toggle and "remove doubtful boxes" (pictures side). The gate side keeps its "Check this
   capture" toggle for captures that are already checked.

Key map (one table; two keys move):

| Key | Does | Change |
|---|---|---|
| Enter | Save | none |
| y / n | Front / not a front | none (gate flow) |
| c / f | Close enough / too far | none (gate flow) |
| r / s / v | After "not a front": Rear / Side / No vehicle | none (gate flow) |
| k | Skip | pictures side: was `s` |
| b | Back | none |
| u | Reject (pictures side) | none |
| 1 to 9 | Pick the box class to draw | none |
| Delete | Remove the selected box | none |
| e | Open the full editor (plate-only layout) | none |

`r` no longer converts a box to `rear_side` on the pictures side: pick Not a front, then Rear, and the
box tool draws or keeps the rear box (D4). `s` is Side only after "not a front"; Skip is `k` everywhere.

Rules carried over unchanged:
- **Exam pictures** are read-only (no plate field, no editor).
- **Blind recheck and AI audit:** the device read, the backend answer and Gemini are hidden; the plate
  starts empty and is typed by hand; the popup does not advance by itself after a save.
- A back of a vehicle never goes to plate detection, OCR or the backend. The popup labels; it runs nothing.
- Only the vehicle nearest the camera counts: one front box, as now.
- Navigation: the gate side follows the server order of the list; the pictures side follows a frozen queue
  snapshot, as each does today.

### 3.4 What each answer writes

| Answer | Image | Capture (when there is one) |
|---|---|---|
| Front, plate typed | `reviewed`, `truck_front` box and plate box as drawn, `plate_text` | outcome right or corrected |
| Front, unreadable | `reviewed`, boxes, `plate_unreadable` | outcome unreadable |
| Not a front, kind rear, side or no_vehicle | `reviewed`, `background=True`, `not_front_kind`, any drawn `rear_side` box kept, `golden=False` | outcome not_front, same kind |
| Reject (pictures side) | `unusable`, `golden=False`, `exam=False` | outcome not_front, kind empty |

## 4. One set of rules, two doors (hub)

There is no single route. Two routes stay, because a capture's image may not exist yet (the image route
returns 404 until one is made) and because bulk and old clients use the event route. What is single is the rule:

- `packages/anpr-core/src/anpr_core/review_rules.py` (next to `front_rules.py`): pure functions for the
  checks (one front, rear on front, empty boxes allowed only with a not-front kind), the fields each answer
  sets (table 3.4) and the capture outcome (`_outcome` moves here). Both routes call them, and a contract test
  gives each of the four answers and checks both routes write the same image fields.
- **Gate side** keeps `PUT /api/edge/events/<id>/review` (creates the image through `_image_for`). New: an
  exam picture returns 409; a not-front keeps any `rear_side` box sent. It gets no new stale guard (out of scope).
- **Pictures side** keeps `PUT /api/images/<id>/review` with its `expected_reviewed_at` guard. New: optional
  `near_enough` and `not_front_kind`; an empty box list is allowed when `not_front_kind` is set; an exam
  picture returns 409; when `record.event_id` names an event that exists, the same call writes the event's
  `CaptureReview` (image first, then event; a retry repeats both and heals a half write).
- Images saved before `event_id` was traced have none. Run `image_trace.backfill` once before P4 (it
  matches by picture address). Images it cannot match stay unlinked and save to the image only.
- **Send back** (pictures side) keeps today's meaning (boxes, golden and exam cleared; plate and background
  kept, as `.docs/24` says) and also clears the event's review, so the capture returns to "needs a look".
  **Undo this check** (gate side) keeps today's full reset. They stay two operations with two names.
- Saving twice rewrites `reviewed_at`, as today. No idempotence claim is made.
- A capture whose picture has not arrived opens read-only with the hub's 409 reason.

## 5. Old addresses and callers

| Old | New |
|---|---|
| `/captures?...` | `/check?side=gate&...` (params unchanged) |
| `/captures/:eventId` (exists today as `?open=` via `CaptureLink`) | `/check?side=gate&open=:eventId` |
| `/review?queue=...&open=...` | `/check?side=pictures&queue=...&open=...` |
| `/captures/:eventId/video`, `/watch/...`, `/captures/analytics` | unchanged; linked from the popup and the page |
| `GateDetail` (embeds `CaptureList` with `fixedDevice`) | unchanged component; its links use `/check` |
| `Overview` `onGoToReview`, Fleet "Open the queue", `analyticsLink` | point at `/check` |

A redirect test per row. Redirects stay for at least one release. Docs that name the old tabs change in the
same commit.

## 6. Training, for a person with a tech or AI background

From the top of the page:

1. **A status line:** "Gate captures and pictures checked since the last training run: 47. In use now:
   front finder 0.918, plate finder 0.554, digit reader 80%." Source: `/api/models`, and a changed
   `training-tally.waiting` that counts human-reviewed images (`reviewed_at` after the last train job), not
   only gate captures.
2. **Train a better model:** pick in plain words, "Find the truck front" (`truck_front`) or "Find the
   plate" (`plate`), see the time estimate (`lib/eta.ts`; time only, no cost), press Start. The plate
   reader (`train_ocr`, task `plate_ocr`, experimental, no champion) is under Advanced. The digit reader
   `plate_digits` is not a job: it is trained by a tool on the Mac, so it shows as a read-only model row
   with that note.
3. **Get and prepare pictures:** three separate buttons, each one job: Get new pictures (`ingest`, asks
   for a folder), Pre-mark pictures (`prelabel`), Tidy labels (`tidy`: removes plate boxes that are not on a
   truck front and rejects pictures with no front). Training jobs run in different lanes together; data
   jobs run alone, as the hub does now.
4. **Runs:** one sentence of outcome from the job result, with the raw JSON one click away. The result is a
   free dict today, so the sentence builder reads only keys the handlers write and falls back to the message.
5. **Models:** score by one helper (`modelScore` in `lib/releases.ts`; the duplicate `scoreOf` in
   `Training.tsx` goes), In use / Candidate / Retired, and for a candidate the reason it is blocked, shown
   before the click. For the front finder, also the exam verdict ("exam: passed, may be piloted").

Hub work: split `promote_if_better` in `registry.py` into a pure `check_promotion` (detectors by `decide`,
readers by `decide_ocr`, plus "no champion" and "no metrics") that returns the existing `Decision` with all
failing reasons, and add `GET /api/models/<id>/promotion` (409 for a non-candidate, like promote). The
reason strings in `gate.py` and `ocr.py` get plain wording ("scored 0.537; needs at least 0.559: today's
0.554 plus 0.005, on the same 100+ golden pictures, with no class more than 0.02 worse"). The promote route
calls the same function, so the reason shown is the reason used.

## 7. Releases, and the path to a gate

Two tracks, drawn from the rules in `releases_api.py`, never typed in by hand:

- **Pilot track** (the front finder only): the exam passes (`front_exam.passed`) > make a draft pinned to
  one gate > release > watch > withdraw or go to fleet. A pilot may carry an unpromoted front finder; the plate
  finder and digit reader must be champions.
- **Fleet track:** promote > make a release > release > watch. Every model must be a champion, and the
  version must be higher than the last.

Page changes:
- The draft form gets "Pilot on one gate" (a device picked by name, saved as `pinned_to` at creation; it
  cannot be changed later) and lets the front finder be a candidate that passed the exam.
- "To all gates" is a new draft with the next version, the same models, and no pin. A pilot cannot be widened.
- Each release row names its status in words: Draft, On one gate, On all gates, Replaced, Withdrawn, and the
  gates running it (from the devices list). `Fleet.tsx` stays the per-gate view; no second table.
- The strip at the top shows which track the next step belongs to, from live data.
- **Watch:** "How each release did" gains a per-gate split (hub: `EdgeStats` rows per release and device,
  from the same events). Stop reasons use counts that exist today (held, no read, corrected, not-front). A
  "rears let through" count is not planned: it needs a new definition.
- **Rollback:** Withdraw; the gate falls back on its next heartbeat (default 30 s) plus the download. The
  time is the default setting and is not measured on a real gate with new weights.

## 8. Words (hover text and a short "What is this?" panel, `lib/glossary.ts`, new)

golden = "fixed test pictures the models never learn from, used to score a model"; exam = "pictures used to check
the front finder before it may go on a gate"; mAP = "how well the boxes match the people's boxes, 0 to 1";
epoch = "one pass over all training pictures"; candidate = "trained, not promoted; the front finder may run on
one pilot gate"; champion = "the model in use today".

## 9. Phases, hours and tests

| # | Phase | Hours | Tests | When |
|---|---|---|---|---|
| P0 | Plain labels, glossary, outcome sentences, one Advanced fold on Training and Releases | 6 | a test per sentence builder; render tests | before Mon 14 |
| P1 | `check_promotion`, `GET /api/models/<id>/promotion`, plain reason strings, tally by reviewed images and "gate mistakes" count, reason beside Promote | 10 | core test per rule (detector, reader, none); route 409; promote and check agree | before Mon 14 |
| P2 | Releases: two tracks, pilot draft form, "to all gates" draft, status words, per-gate stats | 12 | strip per data case; pilot needs a named gate; pinned draft is not fleet; no call without the press; stats per device | before Mon 21 |
| P3 | `/check` shell: nav, switch, address, redirects, newest-first order and `sort` on both sides, `CheckDialog` wrapping the two existing editors, gate panel | 13 | a redirect per row; address round trip; open by link; blind and exam hidden; order and ties per queue | after Tue 15 |
| P4 | `review_rules.py`, both routes on it, exam 409, image route writes the capture, backfill, send back clears the event, one popup form and key map | 16 | contract test per answer on both routes; exam 409 on both; missing image record on the gate side; send back returns a capture to needs-a-look; half-write retry; key map test | after P3 |
| P5 | Retire `CaptureCheck` and `ReviewDialog`; `CaptureView` becomes the gate panel; `CaptureList` and `Review` become the two tab bodies; optional bulk Send back and Reject bar (R6 of `.docs/24`); docs, lessons | 6 | old tests move, none deleted; coverage floor holds | after P4 |
| P6 | Optional: one joined list | 12 | only if asked | later |

Total P0 to P5: about 63 hours. Estimates come from the line counts of the files touched (Review 300 plus
editor 617, Captures 415 plus check 307, Training 336, Releases 275) and the R0 to R5 actuals. Each phase
is its own commit with green CI and tests in the same commit. Contract changes follow `tools/export_schema.py`,
`pnpm gen:types`, fixtures. Each bug found gets a regression test and a `.docs/lessons-learned.md` entry;
the exam-write hole in section 1 gets one first.

## 10. Does it work?

- Task test with two people (one tech, one AI background) who did not build it: check five gate captures and
  five training pictures; say why the new plate model was not promoted; find which gate runs release X; make a
  pilot draft. Pass bar: no wrong tab, no question about a word, all four in 15 minutes, and a save no slower
  than the R5 baseline per picture (or, if the baseline is dropped, than the median of the first run).
- Not verified until run: the save time of the changed routes on the live hub, a real phone, the pilot flow
  on a real gate.

## 11. Risks

- The page checkers use all day changes. Mitigation: D1 order, redirects, the old components stay until P5, and a
  revert is one commit.
- Two records change in one save. Mitigation: image first then event, a retry repeats both, `backfill` repairs.
- Exam pictures can be overwritten from the gate side today. Mitigation: the 409 on both routes, first, with a test.
- Old images without `event_id` stay unlinked after backfill. They save to the image only.
- The two lists have up to 10 s of cache lag between them (doc 24). A saved capture may show on the other
  side a moment late.
- Keys change for pictures-side checkers (`s` to `k`, `r`). A one-line key legend sits in the popup.
- Out of scope: the Gemini suggestion on the pictures side (R7, parked), Jetson, a new training lane, a stale
  guard on the gate side.

## 12. Captures as training and test data

12.1 What happens today (checked in code): a saved capture decision adopts the picture as a reviewed image
(`image_id` on the event). `assign_splits` then uses it: one vehicle's pictures all fall on one side
(train or validation), golden and exam pictures and their vehicles are excluded from training, and untrusted
pictures are excluded. Golden (201 live) scores the plate finder and digit reader; the exam (25 live) scores
the front finder before a pilot. The gate's real accuracy comes from the checks themselves (right,
corrected, not front, unreadable) per release in `/api/edge/stats`.

12.2 What the plan adds, small:
- **Show the checks that teach most.** A gate read that was wrong (corrected, not front, unreadable) is
  worth more than one that was right. The front-door line and the Training status line say "of the 47
  new checks, 9 were gate mistakes", from counts that exist (`wrong` view).
- **Count every new check**, from `/check` on either side, not only gate captures (P1 changes
  `training-tally.waiting` to human-reviewed images since the last train job).
- **Grow the tests from real traffic**, with the routes that exist: golden top-up (`POST /api/golden/sample`)
  and exam v2 (`POST /api/exam/sample`, `fronts=160`, already on the schedule). Both take human-reviewed
  pictures only and keep a vehicle's group out of training. Run by a person; never automatic.
- **Train** with the existing jobs (`train`, lanes in parallel). **Test** with the gates already in the hub:
  golden and exam scores, then a pilot on one gate, then the per-release right and corrected share.
- **Rules that do not change:** no tuning against the golden set; no promotion without the gates; the
  owner presses each gate; a model that is not better is not promoted (all four retrains on 11 Dec were
  blocked this way).
- Not in scope: a new automatic retrain loop, a rolling "fresh test" set (YAGNI until the golden top-up
  shows it is needed).
