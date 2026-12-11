# 25. One Check tab, and simpler Training and Releases: plan

Status: plan only, nothing built. Written Fri 11 Dec. Revision 1.

## 0. Decisions for the owner (each has a default; say "go" to take them all)

| # | Question | Default | Why |
|---|---|---|---|
| D1 | When do we build the merge? | After the Mon 14 measurement. Only the plain-words work (P0) and the Training and Releases work (P1, P2) go before. | `/review` was rebuilt this week and the R5 baseline has not been taken. A merge before the baseline means measuring a page that no longer exists. |
| D2 | Name and address of the merged tab | "Check", at `/check`. Old addresses keep working as redirects. | One short verb. People "check" pictures today. |
| D3 | Two lists or one? | Two lists behind one switch ("From the gate" / "Training pictures") and ONE popup. A single joined list is a later step (P6), only if people still ask. | The two lists have different sizes (218 captures, about 3,900 images) and filters. One popup is what removes the confusion. YAGNI on the join. |
| D4 | Must a person draw a box when they say "rear or side"? | No. Same as the gate flow today. | A forced box slows every check. The cost: still no human `rear_side` boxes (0 now). Revisit after the baseline. |
| D5 | Does `/training` keep the five job kinds? | Two plain actions up front ("Train a better model", "Get and prepare pictures"). The five kinds stay under "Advanced". | A person with an AI background still finds them; a person without does not need them. |
| D6 | Who presses a release to a gate? | You, as now. The page only names the gate and what changes, then asks "Put it on this gate". | Rule from the plan: nothing goes to a gate without the owner's yes. |

## 1. What confuses people today (checked in the code and live data)

- `/captures` is one gate event: the picture, what the device read, the backend answer. `/review` is one
  training image: boxes, plate, golden and exam flags. A saved capture decision also becomes a training
  image (`record.status = REVIEWED`, `image_id` kept on the event), so the same picture is in both tabs.
- Both save a plate and a "front or not" decision, through two hub routes with different rules:

| | `PUT /api/edge/events/<id>/review` | `PUT /api/images/<id>/review` |
|---|---|---|
| Says | front yes/no, near enough, not-front kind (rear, side, none) | Accept (boxes), Reject (`unusable`) |
| Not-front | no boxes, `background=True` | needs a `rear_side` box, or Reject |
| Writes | the image, and the capture's `CaptureReview` (outcome right, corrected, unreadable, not front) | the image only |
| Stale-edit guard | none | `expected_reviewed_at` |

  A person who saves a picture on `/review` that came from a gate leaves the capture "needs a look" on
  `/captures`. That is the bug the user feels as "which one do I use".
- Live: 218 captures, all with a picture; 59 of 60 sampled already have an image record.
- Training (`pages/Training.tsx`, 336 lines): a raw dropdown of five job kinds, "epochs", JSON results,
  a Promote button that gives no reason when a model is blocked, and a Task list of only two tasks.
- Releases (`pages/Releases.tsx`, 275 lines): a form and a table. No view of which gate runs which
  release, no pilot step, no next step. The hub already supports a pilot (`ReleaseCreate.pinned_to`,
  one gate), so the page is behind the hub.

## 2. The idea

The unit of work is the picture. A gate capture is a picture that also carries a "The gate said" panel.
One popup, one set of keys, one save path. Two ways to find a picture, one switch.

## 3. The Check tab

### 3.1 List (the page)

- Nav: "Work" keeps Overview, Gates, Software, Cameras and gets "Check" in place of Captures. "Models" loses
  Review and keeps Training and Releases.
- Switch at the top: **From the gate** (today's `/captures` list and views) | **Training pictures**
  (today's `/review` queues). Each side keeps its own filters, tables and counts. Tables, not cards.
- The front door is a line of counts above both: "12 gate captures need a look, 113 pictures need a plate".
  Each count is a link that sets the switch and the view.
- Words for the views (the same on both sides where they mean the same thing):

| Today (captures) | Today (review) | New label |
|---|---|---|
| Needs a look | To review | To check |
| Checked | Reviewed | Done |
| Corrected | n/a | The gate was wrong |
| Audit | AI audit | Blind check |
| n/a | Plate missing | Plate missing |
| n/a | Golden set | Test pictures (golden) |
| n/a | Rejected | Not usable |

### 3.2 Address

`/check?side=gate|pictures&view=...&device=...&q=...&page=...&open=<id>`. Every filter works from the
address, and `open=` opens the popup by link, as both pages do now. The popup id is an event id on the
gate side and an image id on the pictures side. `side` is set from `open` when `open` is a known image or
event id, so an old link lands on the right side.

### 3.3 The popup (one component, `CheckDialog`)

Left: the picture with boxes, zoom, and the box editor that already exists (`EditableBox`,
`lib/editableBox.ts`). Right, top to bottom:

1. **What is in the picture?** Front of a vehicle | Rear or side | No vehicle. Front asks "close enough
   to read?" (yes/no). Rear or side and No vehicle map to `not_front_kind` (rear, side, none).
2. **Plate.** Starts empty. The device read is a chip, not pre-filled, as on the new `/review`.
3. **The gate said** (only when the picture came from a gate capture): device read, confidence, backend
   answer, release and software version, a link to the video. Collapsed on small screens.
4. **Save**, **Skip**, **Back**, **Send back to the queue** (pictures only), **Reject** (pictures only).
   Keys stay as on `/review`: Enter save, s skip, b back, r rear, u unreadable.

Blind and exam rules, carried over unchanged:

- Blind check and exam pictures: the device read, the backend answer and any Gemini suggestion are hidden;
  the plate field is empty and typed by hand; no auto-advance after save on a blind check.
- Exam pictures stay read-only on the pictures side (as on `/review` today).
- A back of a vehicle never goes to plate detection, OCR or the backend. The popup only labels; it runs
  nothing.
- Only the vehicle nearest the camera counts: the popup refuses a second front box, as now.

### 3.4 What each answer writes (one table, the single source of truth)

| Answer | Image | Capture (when there is one) |
|---|---|---|
| Front, plate typed | `reviewed`, one `truck_front` box, `plate_text` | outcome right or corrected |
| Front, unreadable | `reviewed`, box, `plate_unreadable` | outcome unreadable |
| Rear or side | `reviewed`, `background=True`, no boxes, `not_front_kind`, `golden=False` | outcome not front |
| No vehicle | same as Rear or side with kind none | outcome not front |
| Reject (pictures only) | `unusable`, `golden=False`, `exam=False` | n/a |

The rules live in one function, `review_rules.py`, used by both routes. This is the same refactor as R6
in `.docs/24`, so doing the merge also takes R6 off the table as separate work.

## 4. One save path (hub)

- Extend `ReviewBody` on `PUT /api/images/<id>/review` with optional `near_enough` and `not_front_kind`, and
  allow an empty box list when `not_front_kind` is set. Keep `expected_reviewed_at`.
- When the image has `event_id` and the event exists, the same call also writes the event's
  `CaptureReview` (using `_outcome`). The popup always calls this route, for both sides.
- `PUT /api/edge/events/<id>/review` stays as a thin wrapper over the same function, for bulk right,
  bulk not-front and old clients. Both routes give the same result for the same answer (a contract test).
- Undo (`DELETE .../review` and `/reopen`) share one function and always reset both records.
- An event whose picture has not arrived (`image_uploaded` false) opens read-only with the reason, as
  the capture route says today (409).
- Idempotent: saving the same answer twice changes nothing and keeps `reviewed_at` for the stale guard.

## 5. Old addresses

| Old | New |
|---|---|
| `/captures` and its query | `/check?side=gate&...` (same params) |
| `/captures/:eventId` | `/check?side=gate&open=:eventId` |
| `/captures/:eventId/video`, `/watch/...`, `/captures/analytics` | unchanged; the popup and the Check page link to them |
| `/review?queue=...&open=...` | `/check?side=pictures&view=...&open=...` |

Redirects stay for at least one release and have a test per row. Bookmarks, Slack links and the docs
that name the old tabs get updated in the same commit.

## 6. Training, for a person with a tech or AI background

Today's page has to be read like code. Plan, from the top of the page:

1. **A status line**: "Pictures checked since the last training run: 47. Models today: front finder
   0.918, plate finder 0.554, digit reader 80%." Source: `/api/edge/training-tally`, `/api/models`.
2. **Two actions.**
   - "Train a better model": pick what it should learn in plain words (Find the truck front / Find the
     plate / Read the digits), see the cost and time estimate (`lib/eta.ts`), press Start. Epochs, image size
     and the rest sit in "Advanced".
   - "Get and prepare pictures": get new pictures from the store, pre-mark them with the current model,
     tidy duplicates. These are `ingest`, `prelabel`, `tidy`.
3. **Runs**, each with one sentence of outcome, not JSON: "Finished in 42 min. The new model is not better
   than today's (0.537 against 0.554). Nothing was changed." Raw JSON stays one click away.
4. **Models**: score in plain words (`modelScore`), "In use / Candidate / Retired", and for a candidate the
   reason it is blocked ("Needs 0.554 or better on the test pictures; this one scored 0.537"). Promote is
   disabled with that reason beside it, not after a click.

Hub work for the reason: split `promote_if_better` in `registry.py` into a pure `check_promotion` that
returns the `Decision` without changing anything, and add `GET /api/models/<id>/promotion`. The promote
route calls the same function, so the reason shown is the reason used.

## 7. Releases, and the path to a gate

A strip at the top shows where we are, from data, never typed in:

`Train` > `Beats today's model?` > `Make a release` > `Put on one gate` > `Watch` > `All gates`

Each step is plain text with one next action. Steps in order, with the evidence for each:

- *Beats today's model?* the promotion reason from section 6.
- *Make a release*: today's form, with plain words (version, notes, which models go in).
- *Put on one gate*: choose the gate by name; uses `pinned_to` (one gate). A confirm names the gate, the
  models and the version it replaces.
- *Watch*: "How each release did" table filtered to that release, per gate, with the reason to stop
  ("rears the gate let through", "held", "no read") in the same words as the Gates page.
- *All gates*: the existing Release action. Rollback is "Withdraw", with the stated time (one heartbeat plus
  the download).

Also: a **Gates and releases** table: gate, software version, release it runs, last heartbeat, pilot or fleet.
Statuses in words: Draft, On one gate, On all gates, Withdrawn.

## 8. Words (shown as hover and as a short "What is this?" panel)

golden = "fixed test pictures the models never learn from"; exam = "pictures used to check the front finder
before it may go on a gate"; mAP = "how well the boxes match the people's boxes, 0 to 1"; epoch = "one pass
over all training pictures"; candidate = "trained, not yet on a gate"; champion = "the model in use today".
One place for them: `lib/glossary.ts`, used by Check, Training and Releases.

## 9. Phases, hours and tests

| # | Phase | Hours | Tests | When |
|---|---|---|---|---|
| P0 | Plain labels, glossary, outcome sentences on Training and Releases; Advanced fold | 6 | a test per sentence builder in `lib/`; render tests | before Mon 14 |
| P1 | `check_promotion` + `GET /api/models/<id>/promotion`; reason beside Promote | 5 | core tests for each reason; route test; promote and check agree | before Mon 14 |
| P2 | Releases: next-step strip, gates and releases table, "Put on one gate" | 7 | strip state per data case; pilot confirm; no call without the confirm | after P1 |
| P3 | `/check` shell: nav, switch, redirects, `CheckDialog` wrapping both editors | 10 | redirect per row; address round trip; open by link; blind and exam still hidden | after Mon 14 |
| P4 | One save path in the hub + `review_rules.py` + one popup form | 14 | both routes same result; stale guard; undo resets both; capture and image agree for each row of 3.4 | after P3 |
| P5 | Retire `CaptureCheck`, `ReviewDialog`; bulk bar for the pictures side (R6); docs, lessons | 6 | old tests move, none deleted; coverage floor holds | after P4 |
| P6 | Optional: one joined list | 12 | only if asked | later |

Total P0 to P5: about 48 hours. Each phase is its own commit, green CI, tests in the same commit.
Contract changes follow the usual order: `tools/export_schema.py`, `pnpm gen:types`, fixtures.

## 10. Does it work? (not just "does it build")

- Task test with two people, one tech, one AI background, none of whom built it: "check five gate
  captures and five training pictures", "see why the new plate model was not promoted", "find which gate
  runs release X". Record the time and the wrong turns. Target: no wrong tab, and no question about words.
- The R5 baseline from `.docs/24` is taken first (D1), so the merge can be compared with it.
- Not verified until run: the save time of the unified route on the live hub, a real phone.

## 11. Risks

- The merge changes the page checkers use all day. Mitigation: D1 order, redirects, and the old routes
  stay on the hub.
- Two records change in one save. Mitigation: one function, a contract test, undo resets both.
- Bulk right and bulk not-front exist for captures only today; they stay on the gate side until P5.
- Out of scope: the Gemini plate suggestion (parked), Jetson, a new training lane.
