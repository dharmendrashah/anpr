# 29. Check page: one picture, one question, saved (plan v5)

Status: plan v5. Reviewer scores by round (design, comprehension, structural, zoom-out, readiness):
round 1 7, 5, 6.5, 5, not ready; round 2 6.5, 6, 7.5, 6.5, partly; round 3 7, 7, 7, 7.5, not ready;
round 4 7.5, 7.5, 7.5, 7.5, web half ready. v5 answers round 4. Web change only: no hub change.

"Release" means a build that ships (R1 to R4). "Review round" means a reviewer pass.

## 0. Glossary (read first)

| Word | Meaning |
|---|---|
| Gate | One camera and device at a weighbridge lane. A "gate capture" is one vehicle pass it sent, with its picture. |
| Check | A person looking at a gate capture and saving answers (front or not, close or far, plate). |
| New captures | Gate captures nobody has checked yet: `/check?side=gate&view=needs-look`. |
| Close enough | The vehicle is near enough to the gate that its plate could be read. A dirty or hidden plate is still close enough. Stored as `near_enough` true. Too far is `near_enough` false. |
| Plate can't be read | Nothing typed because the plate is dirty, hidden or blurred. Stored as `plate_unreadable`. It is separate from close enough: 36 stored checks say close enough and cannot be read. |
| Front exam | A frozen set of pictures the new vehicle front finder is judged on. Needs 160 close fronts. |
| Frozen | Exam pictures (cannot be changed) and reference pictures (the "golden" set, changing one changes the test). The runner does not show frozen pictures. |
| Skipped | A picture the person passed with the S key. Skipped is not frozen. |
| Double-check | A capture shown with the gate's answer hidden (the "audit" view). Reached only by `item=`, never from a queue. |
| AI suggestion | Gemini proposes plate text on the hub. A hint only, never filled in. |
| Gate read | The digits the device itself read. |
| Queue "missing" | Checked fronts with no close-enough answer, one question each (R2). |
| Queue "new" | New captures, five answers each (R3). |
| Old page | `apps/web/src/pages/Check.tsx` and what it opens today. |
| `api.reviewCapture` / `api.review` | Save a check on a gate capture / save the review of a stored picture (`apps/web/src/api/client.ts`). |

Owner words: "Front, close enough", "Front, too far", "Back of the vehicle", "Side of the vehicle",
"No vehicle". "Rear" is never shown.

## 1. Why, and what the data says

The labels are the model's food. The front exam needs 160 close fronts and can fill 128 today (12 Dec),
so 32 more "close enough: yes" answers are needed. There are 198 yes answers, and only 128 count because
the exam takes one picture per truck and day, and only fronts the chosen finder keeps. The owner said
the checking was done and the count did not move.

What happened (database, 12 Dec, the 32 checks made between 12:50 and 14:06 UTC): 27 were "not a
front" (no close answer by design), 2 corrected with close enough yes, 3 close enough no. The page saved
them. They did not move the count because the owner worked the "new captures" list, mostly back and
side, while the fronts with no answer sat behind a filter nothing points to. Bulk "Right" also saves a
front with no close answer (`_bulk_decision`, `apps/hub/src/anpr_hub/edge_api.py`).

Read from the database on 12 Dec 14:40 UTC (will move):

| Gate fronts checked (with a stored picture) | 443 |
|---|---|
| close enough yes (162 with a plate, 36 cannot be read) | 198 |
| close enough no (21 with a plate, 92 cannot be read) | 113 |
| no answer yet (50 with a plate, 82 cannot be read) | 132 |
| of those: exam 0, reference pictures 21 | |
| New captures nobody has checked | about 216, plus about 100 per day |

So queue "missing" holds about 111 pictures. At the 64% yes rate that is about 70 answers, more than the
32 needed. The count on the page is always read from the list call. (The 111 is from all time; the queue
reads `hours=720`, 30 days, which covers all of it today.)

Mistake avoided: an earlier draft renamed close enough to "plate readable". That would have put the 36
close-but-unreadable fronts into "too far". The words stay about distance.

Why no hub change: a save refreshes the picture's checked time, and the older exam pickers treat a
picture checked after the last training as unseen. The front exam picker (`choose_front_exam`,
`packages/anpr-core/src/anpr_core/splits.py`) has no such test, so re-saving old fronts cannot leak
them into it. Side effect: about 100 re-saved fronts count as "waiting checked pictures" and may start
one automatic front-finder training run. That run cannot promote anything (`truck_front` auto-promote is
off) and costs little.

## 2. Release plan

Commitment: R1 and R2. R3 starts when the close-front count is still under 160 after R2 has run for one
day. R4 starts after R3 has been used for a day without a save bug.

| Release | What | Unblocks |
|---|---|---|
| R1 | Old page: link "Fronts with no close-or-far answer: N", marker on rows, bulk "Right" renamed. | The owner can answer the 111 today with the old popup. |
| R2 | Runner, queue "missing", at `/check/run`. | One tap per backlog picture, with a counter. |
| R3 | Runner, queue "new". | The daily flow. |
| R4 | `/check` with no parameters opens the runner. | The default. |

Each release: tests in the same commit, `./scripts/check.sh` green, phone-width check, push, then the
status file.

## 3. Screens

### Queue "missing" (R2)

```
Check · about 111 missing · yes answered now: 9 · skipped 2 · frozen 21        [Lists and tools]
 +---------------------------------+  Is the vehicle close enough for its plate to be read?
 | picture, front box drawn        |  [1 Yes, close enough]  [2 No, too far]
 | (plate crop beside it, large)   |  [3 Not a front, or the boxes are wrong]  [Skip (S)]
 +---------------------------------+  A dirty or hidden plate still counts as close enough.
```
- 1 and 2 save only `near_enough`. Boxes, plate text and `plate_unreadable` stay as saved.
- 3 opens the old editor in the same tab (`/check?side=gate&open=<id>`) with a "Back to the queue"
  link; the item is skipped.
- Frozen pictures are not shown and are counted ("frozen 21").
- After a save the bar shows "Saved: close enough. Undo".
- The row's saved picture is loaded with `api.image(review.image_id)` while the next two are preloaded;
  a row with no `review.image_id` is skipped.

### Queue "new" (R3)

```
Check · about 216 new · 12 checked now                      [Lists and tools] [Queue: new | missing]
 +---------------------------------+  What is this?
 | picture, boxes in a loud colour |  [1 Front, close enough] [2 Front, too far]
 | plate crop, large               |  [3 Back of the vehicle] [4 Side] [5 No vehicle]
 +---------------------------------+  [Skip (S)]  A dirty or hidden plate still counts as close.
```
Two columns, 48 px targets, on a phone. The queue switch shows only when both queues have work.
- 3, 4, 5: save as not a front with that kind.
- 2: needs exactly one front box. Saves `near_enough=false`, `plate_unreadable=true`, no text (a plate
  too far away to read is nothing to type).
- 1: next step "Type the plate": crop above the field, field focused (not on touch screens), Save,
  "Can't read it" (saves `near_enough=true`, `plate_unreadable=true`; the hub accepts it and 36 stored
  checks look like that), "Use 56880 (gate read)" and "Use 56880 (AI suggestion)" (never filled in,
  hidden in double-check). "Ask the AI" is a button (it costs money). Esc or "Change answer" returns.
- Missing or double front box: one sentence beside the picture and a "Delete box" button; answers wait.
  A missing plate box does not block.
- A reopened checked capture (`item=`) shows its earlier answer.

### Save, advance, undo

1. Tap: buttons disable and say "Saving...".
2. Success: bar "Saved: <answer>. Undo", large, at thumb height; the next picture is already loaded.
3. Failure: stay on this picture, keep the answer, show the hub's own message (exam lock, picture not
   arrived, changed elsewhere, invalid old state) and "Try again". A retry is safe (both saves
   overwrite). "Changed elsewhere" and an old invalid saved state (422) skip automatically with the
   reason shown once.
4. Undo (key Z, one step) puts the check back as it was before this save. Queue "missing": saves the
   earlier body with `near_enough` empty, using the `reviewed_at` from the last save as
   `expected_reviewed_at`. Queue "new": deletes the check if there was none, otherwise saves the earlier
   body. A failed undo shows an error and keeps the answer.
5. Skip (S): next; kept in memory only (a reload brings skipped items back; the header shows how many).
6. Nothing waiting: "All done. Nothing is waiting here."

Paging: queue "missing" uses `api.check({source:"gate", near:"unanswered", hours:720, limit:50})`
(`hours` is a number); queue "new" uses `{source:"gate", view:"needs-look", limit:50}`. A refill fetches
from offset 0, drops done, skipped and frozen items, and moves to the next offset only when a whole page
is dropped. "Waiting" is the list `total` minus done items, shown as "about". Order: newest first.

## 4. What each answer saves

| Queue | Answer | Call | Body |
|---|---|---|---|
| missing | 1 Yes | `api.review(image_id, ...)` | saved boxes (`startingBoxes(image)`), saved plate or unreadable, `near_enough true`, `expected_reviewed_at` |
| missing | 2 No | same | same with `near_enough false` |
| missing | undo | same | the body saved before, `near_enough` empty |
| new | 1 then typed plate | `api.reviewCapture` | `toCaptureBody(front true, near true, boxes as shown, plate text)` |
| new | 1 then "Can't read it" | same | `near_enough true`, `plate_unreadable true` |
| new | 2 Too far | same | `near_enough false`, `plate_unreadable true`, boxes as shown |
| new | 3, 4, 5 | same | `front false`, `not_front_kind` rear, side, no_vehicle |

Contract tests: queue "new" bodies equal what the old page sends for the same answer, on pictures whose
boxes were not corrected (the old page sends the device's boxes). Queue "missing" keeps boxes and plate
exactly, and never sends a reference picture.

## 5. Code layout

| File | Job |
|---|---|
| `apps/web/src/lib/checkAnswer.ts` | Answers as a discriminated union, exhaustive functions to the bodies. Wraps `toCaptureBody`, `toImageBody` (`lib/captureReview.ts`). |
| `apps/web/src/lib/checkQueue.ts` | Pure reducer: current, done, skipped, frozen, undo, counts. |
| `apps/web/src/lib/checkLoader.ts` | Pages `api.check`, drops dropped items, through a small injected interface. |
| `apps/web/src/lib/checkRoute.ts` | `isRunnerRoute(params)` and the guard for `item`. A hand-written guard, like the rest of the web package (it has no zod and adding one is more than it removes). |
| `apps/web/src/lib/useCheckSession.ts` | Hook: queue, save, retry, undo, preload. (Hooks live in `lib/`, like `useCapture.ts`.) |
| `apps/web/src/lib/useCheckKeys.ts` | Keys; ignores keys while a field has focus except Enter and Esc. |
| `apps/web/src/components/CheckPanel.tsx` | Presentational: question, plate step, status. |
| `apps/web/src/components/PictureWithBoxes.tsx` | Picture, boxes, Delete box. Takes `usePictureSize` out of `CaptureCheck`. |
| `apps/web/src/pages/CheckRun.tsx` | Container: URL and wiring only. |

Old `CaptureCheck`, `ReviewEditor`, `ReviewDialog`, `CheckQuestions` stay.

URL contract (one place):

| URL | Opens |
|---|---|
| `/check/run?run=missing|new&item=gate:<id>` (R2, R3) | the runner, queue and capture; unknown id shows "This picture is not here" and moves on |
| `/check` with no parameters (R4) or only `run` and `item` | the runner |
| anything else on `/check` (`side`, `view`, `open`, `q`, ...) | the old page |
| `/check?side=all` | the old page, "All" tab |

A reload loads the item with `api.edgeEvent(id, {neighbours:"0"})`, then `api.image(review.image_id)` for
a checked one. The plate step is not in the URL: a reload returns to the question.

## 6. Cases

| # | Case | Queue | Release | Test |
|---|---|---|---|---|
| 1 | Link shows N, hides at 0, N call fails quietly | old page | R1 | `Check.test.tsx` |
| 2 | Marker on rows with no answer | old page | R1 | `CaptureList.test.tsx` |
| 3 | Bulk button renamed | old page | R1 | `CaptureList.test.tsx` |
| 4 | Yes, No (save only close or far, boxes and plate kept) | missing | R2 | `CheckRun.test.tsx` |
| 5 | Frozen picture not shown, counted | missing | R2 | `checkQueue.test.ts` |
| 6 | Not a front, or boxes wrong opens the editor | missing | R2 | `CheckRun.test.tsx` |
| 7 | No `image_id`, skipped | missing | R2 | `checkLoader.test.ts` |
| 8 | Changed elsewhere (409) and invalid old state (422) skip with a reason | missing | R2 | `CheckRun.test.tsx` |
| 9 | Save fails, retry | both | R2 | `CheckRun.test.tsx` |
| 10 | Undo restores; undo fails | both | R2 | `useCheckSession.test.ts` |
| 11 | Skip, paging, no repeat, "All done" | both | R2 | `checkQueue.test.ts`, `checkLoader.test.ts` |
| 12 | Keys and focus guard | both | R2 | `useCheckKeys.test.ts` |
| 13 | Reload with `item=`, unknown id | both | R2 | `checkRoute.test.ts`, `CheckRun.test.tsx` |
| 14 | Picture not arrived | both | R2 | `CheckRun.test.tsx` |
| 15 | Bodies per section 4 | new | R3 | `checkAnswer.test.ts` |
| 16 | Close enough, gate read used; typed plate; Can't read it | new | R3 | `CheckRun.test.tsx` |
| 17 | Back, side, no vehicle | new | R3 | same |
| 18 | Too far | new | R3 | same |
| 19 | No front box; two front boxes; Delete box | new | R3 | same |
| 20 | Rear box on a front (hub says so) | new | R3 | same |
| 21 | AI suggestion | new | R3 | same |
| 22 | Change answer and Esc | new | R3 | same |
| 23 | Exam picture reopened by `item=` | new | R3 | same |
| 24 | Double-check hides answers | new | R3 | same |
| 25 | Queue switch shows only with both queues | both | R3 | same |
| 26 | Old links open the old page; `side=all` | all | R4 | `checkRoute.test.ts`, `Check.test.tsx` |
| 27 | Phone width (360 px) | both | each | browser pass |

## 7. Build steps

1. R1, old page only. `CountsLine` (`apps/web/src/pages/Check.tsx`) shows "Fronts with no close-or-far
   answer: N" in the same refresh it already runs (`edgeEvents({view:"all", near:"unanswered",
   hours:720, limit:1}).total`), hidden at 0 and when the call fails, linking to
   `/check?side=gate&view=all&near=unanswered&hours=720`. N includes frozen pictures; say so in a title
   attribute. A "Close or far?" marker on rows with `review && outcome !== "not_front" && near_enough ===
   null`, placed outside the outcome badge. Bulk "Read is right" renamed "Read is right (does not set
   close or far)". Tests: `Check.test.tsx` (the link count of `querySelectorAll("a")` and the new call, a
   rejecting case), `CaptureList.test.tsx` (button text where it is asserted, the marker). L73 in
   `.docs/lessons-learned.md`.
2. `checkAnswer.ts` and contract tests.
3. `checkQueue.ts`, `checkLoader.ts` and tests.
4. `useCheckKeys.ts`, `useCheckSession.ts`, `PictureWithBoxes.tsx` and tests.
5. R2: `CheckPanel`, `CheckRun`, `/check/run`, queue "missing". Browser pass (stubbed API, desktop and
   360 px, screenshots), fix, then push.
6. R3: queue "new", the switch, the five answers, the plate step. Browser pass, push.
7. R4: `checkRoute.ts`; `/check` opens the runner with no parameters; update `Check.test`,
   `CheckAll.test`, `CaptureView.test`, `lib/check.test`, `routes.test`, `App.test`; `/check/run`
   redirects; the "All" tab writes `side=all`; a "Check one by one" link in the old page header.

## 8. Not doing

No hub change. No bulk close-or-far answer (bulk risks the exam). No pictures without a capture. No new
filters. No rewrite of the old components. No exam progress on the page (the hub has no such field): the
owner gets "32 more needed" in chat and in the status file. No size rule for "close enough" (it would
change what the label means); if answers drift, add two example pictures from the owner behind a "?".

## 9. How we know it is better

- Actions to save: queue "missing" 1; back, side, no vehicle, too far 1; close enough with the gate read
  right 3 (answer, Use, Enter).
- Close-enough "yes" answers added per day against the 32 still needed (12 Dec: 198 yes).
- Double-check agreement stays at or above today's.
- Someone who has not used the page checks 5 captures in under 3 minutes (owner test).
- Baseline: 32 checks in 76 minutes with the old page on 12 Dec.

## 10. Build notes

- R2 built 12 Dec: `/check/run`, queue "missing" only. The count link on the old page ("Fronts with no
  close-or-far answer: N") now opens the runner. The old filtered list is still at
  `/check?side=gate&view=all&near=unanswered&hours=720`.
- Not built: `item=` in the address. A reload resumes with the next waiting picture (answered ones have
  left the hub's list), so an address for one picture adds little. Revisit with R3 if a reopened
  checked capture is needed.
- The answer buttons say "Yes, close enough" and "No, too far" with the key number in front.
