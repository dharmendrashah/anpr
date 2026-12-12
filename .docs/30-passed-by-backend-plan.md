# 30. Check page: "Passed by backend" (plan v2)

Status: plan v2 after six EGM reviews (design 6.5, comprehension 6.5, structural 7, zoom-out 5.5,
readiness 6, codebase-details 7). All six are folded in. Nothing is built.

## 0. The request (owner, 12 Dec)

"In the page /check I need a page called passed by backend where we will show what are the captures
passed by the backend, complete end to end, with performance for each and total models."

Owner rule (12 Dec): stop adding hub functionality unless it blocks or improves model quality. This page
is an explicit owner request, so it is in scope. It is the one exception and is recorded as such in
`.docs/overnight-status.md`. It changes no gate, no training and no release.

## 1. Words (one meaning each)

| Word | Meaning |
|---|---|
| Capture | One pass of one truck at one gate camera, as the gate reported it. |
| Passed by backend | The backend answered "found": it knows a vehicle for the plate the gate read. Code: backend group `FOUND` (verification status `verified`). This is the filter `backend=found` the capture list already has. |
| Exact match | Passed, and the backend matched all digits the gate read. Code: `backend_confirms_digits(event)`. The capture list uses the same rule to leave a capture out of "needs a look". The "Confirmed by the backend" label in the All list is a different rule (it needs a picture record with the backend's digits and no person's check), and the analytics page's "Confirmed" counts any verified capture, partial ones too (411, not 398) and hides twin cameras. This page says which rule it uses in its legend. |
| Partial match | Passed (verified) but not an exact match. In the live data this is the backend matching only the first 3 or last 3 digits (`FIRST_3_DIGITS`, `LAST_3_DIGITS`, which the backend sends; the code names only `ALL_DIGITS`). Defined as verified and not exact, so any other match type lands here too. Shown with its match type, counted apart. |
| End to end | The capture went through the whole chain: vehicle front finder, plate finder, digit reader, backend check. Not a filter. A capture with a timing missing is still listed and shows a dash; the dash is left out of the step's numbers. |
| Typical time | Median: half the captures were faster. Nearest rank, one function for the whole page. The Stats page uses the upper middle value for an even count, so the two can differ by one rank; accepted. |
| Slow case | 95th percentile: 95 of every 100 captures finished in this time or less. Not an average. |
| Backend agreed | Exact matches divided by captures where the backend gave an answer (found, not found, refused). Captures with no answer or an error are left out and shown as their own count, because those are not the model's doing. Read it as a way to compare releases on the same gate, not as accuracy. |
| Twin cameras | One truck seen by both cameras of a gate counts as two captures, as in the capture list. One line on the page says so. |

Release and model: a gate runs a release (1.3.0), a release bundles three models. The table groups by
model and names it from the model list ("Plate finder v7"). The "v" number comes from `api.models()` (`ModelView.version`, made by `version_numbers`). A model it does not
know (a pinned device, an id that is a file hash) shows "Plate finder (older)", never an id.

## 2. What the data holds (read from the hub, 12 Dec 23:50, 30 days = 7 days, nothing older)

- 411 captures where the backend answered "found". 398 are exact matches, 13 are partial matches
  (7 first 3 digits, 6 last 3).
- All 411 have `timings` and `models`.
- Median and slow case in ms over the 411: front finder 91 / 125, plate finder 64 / 109, digit reader
  78 / 136, backend 851 / 1743, whole pass 1072 / 2043. The backend is about 80% of the time; the three
  models together are about 230 ms.
- Two plate finders appear on those 411 found captures (not only the 398 exact): release 1.2.0 (294) and
  1.3.0 (117). One front finder, one digit reader. The split among the 398 exact matches is not read yet.
  The page names models, not releases; a release is a bundle of three models.
- 185 of the 411 were checked by a person: 158 right, 19 unreadable, 5 not a front, 3 corrected.
- `total_ms` is the gate's processing time for the best frame (`latency_ms`) plus `backend_ms`, not the sum of
  the four step timings. The processing time also covers the plate crop and sharpness, so `total_ms` is a few
  ms above the four steps added up (705 against 702 in one capture). It leaves out the seconds a vehicle waits
  in view. The page shows `total_ms` as "Whole pass" and never adds the steps itself.

## 3. What the owner sees

A new button on `/check` next to All, From the gate and Older pictures: **Passed by backend**,
address `/check?side=passed`. Filters live in the address; a capture popup opens by `?open=<id>`.

### 3.1 Headline and legend

"398 exact matches and 13 partial matches in the last 7 days. Typical whole pass 1.1 s, of which the
backend check is 0.9 s." One line: "Passed means the backend found a vehicle for the plate the gate read.
Twin cameras count twice. Bold = one of the slowest 1 in 20." "As of 23:50" under the summary.

### 3.2 Models table (summary, all captures in the period)

Rows: one per model (front finder, plate finder, digit reader), then **Backend check** (time only, "not a
model"), then **Whole pass** (time only). Columns:

| Column | Meaning |
|---|---|
| Model | "Plate finder v7". |
| Plates read | Captures where this model was used and the gate read a plate (decision `read`), backend answered. |
| Exact matches | Of those, the backend matched all digits. |
| Backend agreed | Exact matches / plates read, with both numbers visible ("398 of 1,200"). |
| Typical time | Median of its step, shown with `formatMs` ("91 ms", "1.07 s"). |
| Slow case | 95th percentile, same format. |

Under the table: partial matches (a link to From the gate with `backend=found`), no backend answer, errors.
One line from the checked captures: "A person checked 185 of the exact matches; 5 were marked not a front."
That is the only number here that speaks to the front finder.

### 3.3 Captures table (one row per passed capture, tables not cards)

Columns: When, Gate, Plate, Matched on (all digits / first 3 / last 3), Vehicle front, Number plate,
Plate reading, Backend check, Whole pass. Step names are the ones the capture popup already uses (`vehicleSteps`), times are shown with `formatMs`.
A time in bold when it is above the slow case of that step over the whole period (the same for every model,
read from the summary; with no summary there is no bold and the list still works). A dash for a missing
timing. Order: newest first (no slowest sort: not needed yet).

Click a row: the capture popup opens over the list. Previous and Next, arrow keys and the position walk the
rows on screen, like `CheckAll` (rows frozen while the popup is open, stop at the page edge, `PAGE_SIZE` rows
per page, 25). Small screens: the step columns hide, the table scrolls sideways, checked at 360 px.

Filters: Gate, Time (default 7 days, written as the other gate list does), Plate search. No exam, audit or
needs-a-look views: a passed capture is not in them.

## 4. Where the numbers come from (all captures, not the page)

Two reads, same filter parser, same window (`EVENT_CAP` is in `analytics_api.py`, and the 422 on overflow is the same as the list's):

1. List: the existing `GET /api/edge/check?source=gate&backend=found&hours=168&...`. No new filter, no new
   sort. Check in P1 that `backend=found` works with `source=gate` and that the popup's query parser
   (`parseCaptureQuery`) keeps it, so the popup does not preload neighbours from the wrong list.
2. Summary: new `GET /api/edge/passed?device=&q=&hours=&from=&to=` (admin, like the other edge reads).
   The gate filter is `device`, as in the list. `hours` defaults to 168 here as in the list: the list gets that from `DEFAULT_GATE_HOURS` in `check_api.py`, while `list_spec` alone defaults to 24 h, so the handler injects the same default. The web also sends `hours=168` explicitly to both calls. The
   summary ignores `backend`, `sort`, `limit`, `offset`. Bad hours or dates and too many events answer 422
   with the same message as the list.

The hub reads the events once (`events.list_between`), runs `apply_filters` once without the backend filter,
and tallies in core. The denominator and the passes come from the same set. The summary is not on the
30 second timer: it loads on open and when a filter changes. Only the list refreshes. The totals can differ
by a capture on a live page; the page says "as of" and accepts that.

Code placement:

| Where | What |
|---|---|
| `packages/anpr-core/src/anpr_core/passed.py` | `percentile(values: Sequence[int], percent: int) -> int \| None` (integer nearest rank, `rank = -(-percent * n // 100)`, None on empty, ValueError outside 1 to 100); `is_partial(event)`; `STEP_OF_TASK = {"truck_front": "vehicle_ms", "plate": "plate_ms", "plate_digits": "ocr_ms"}` (other tasks such as the `plate_ocr` trial, and a missing task, are skipped); `summarise(events) -> PassedSummary`. Models: `StepTimes(n, median_ms, p95_ms)`, `ModelRow(task, model_id, reads, exact, times)`, `PassedSummary(total_events, answered, exact, partial, no_answer, models, steps, backend, whole, checked, checked_not_front)`. Reuses `backend_confirms_digits`, no second copy of the rule. |
| `apps/hub/src/anpr_hub/passed_api.py` | `PassedService(edge).routes()`, one handler, 422 mapping of `TooManyEvents`. Registered in `Hub.__init__` next to `CheckService`. |
| `apps/hub/src/anpr_hub/edge_api.py` | One public method on `EdgeService` that returns the filtered set without the sort (`select_events` is rewritten to call it). |
| `tools/export_schema.py` | `PassedSummary` in `CONTRACT`; regenerate `schema.json` and `types.gen.ts`. |
| `apps/web/src/lib/passed.ts` | `PASSED_DEFAULTS` (`gate, q, hours, from, to, page, open`, same key names as `CAPTURE_DEFAULTS`), query builders, labels, bold rule. |
| `apps/web/src/pages/CheckPassed.tsx`, `PassedSummary.tsx` | The page and the summary table (split like `CheckAll`). |
| `apps/web/src/lib/check.ts`, `pages/Check.tsx` | `"passed"` in `SIDES`, `parseSide`, `SIDE_LABEL`, render the page. Other users of `Side` (`checkQueue`, `checkFlows`) and the button-count assertions in `Check.test.tsx` / `routes.test.tsx` are checked. |
| `apps/web/src/api/client.ts`, `test-utils.tsx`, `reviewFixtures.ts` | `edgePassed(query)`, `fakeApi.edgePassed`, `fakeApi.models`, a `passedSummary()` fixture, a passed `checkItem` with a verified/ALL_DIGITS verification and four timings. |

## 5. Why this is on the model path

It shows, on live data and without a database query, how long each model takes and how often the backend
agrees with each plate finder release. It shows the front finder through the one number a person has
checked (not a front among exact matches). Hub redeploy only. No gate or edge change, no tag.

## 6. Build steps (each: tests in the same commit, `./scripts/check.sh`, push redeploys the hub)

| Step | What | Tests |
|---|---|---|
| P1 | Core `passed.py`; check the `backend=found` list and popup query (read-only). | `percentile`: 1, 2, 20, 21, 100 values, duplicates, even n, empty, bad percent. `summarise`: exact vs partial, `FULL_VEHICLE_NUMBER` verified but neither exact nor partial counted as its own number, a missing timing skipped, `timings=None`, extra task ignored, empty `models`, a pass is always inside reads (rate never above 100%), `n=0`. |
| P2 | Hub route, `EdgeService` method, wiring, contract regenerated. | Shape; 422 for bad filters and over the cap; empty period; called with no `hours`, the summary and `edge/check?backend=found` agree on the total (exact + partial); `backend` param ignored; `Hub` wiring. File `apps/hub/tests/test_passed_api.py`. |
| P3 | Web page, side button, client, fixtures. | Tables and headline; model names are "v" names, unknown model shows "(older)"; dash for a missing time; bold rule and the no-summary fallback; filters in the address; popup by URL; Previous/Next across rows; empty state; summary failure leaves the list; `expectPlainWords`. |
| P4 | Status note and, if a bug shows, a lesson (next is L80). | |

## 7. Decisions made, and what could differ

| Decision | Alternative |
|---|---|
| Passed = backend found; exact and partial counted apart. | Exact only. Rejected: it needs a new filter; the list already has `backend=found`. |
| "End to end" = went through the whole chain, shown, not filtered. | Hand-over to the weighbridge controller. The hub only knows the backend step. |
| Performance = time plus "Backend agreed" plus one checked-by-people line. | Accuracy against people's checks only: 185 of 411, small. |
| No slowest sort, no `passed` filter, no per-gate split in the first build. | Add a Gate column in the summary if release and gate are mixed (the 1.3.0 release went to one gate first). |
| Twins count twice. | `hide_twins`. Not built. |

## 8. Not verified

Percentiles on a live gate beyond the 411 above; the split of exact matches by release; the page on the live
hub; the hub read time near the 200 000 event cap (about 1 000 events today); that `backend=found` and the
popup parser agree (checked in P1).
