# 20. Captures analytics: plan (revision 17)

Status: approved, in build. All five phases built. The page is at `/captures/analytics`. Not yet looked at on a real phone or with live data by a person.

Built differently from the text below, on purpose: `buckets` are never split (a split gives `groups`, ranked totals over the range, each with a `filter` map the page uses to open the list); each bucket has an `end` day and no `group`; a week or month cut short by the range starts or ends on the range's day and is marked partial; the 90-day limit is gone, and the grain is day up to 90 days between first and last, week up to 730, then month. A split table by day and group is parked.

The verification status already keeps `rejected` and `error` apart. Only the list's `BACKEND_GROUPS` merges them, and phase 1 fixes that.

## Decisions from the owner

- Days use Oman time, UTC+4, for all gates. One constant, `Asia/Muscat`, shown on the page.
- The range goes up to lifetime.
- Confirmed means `verification = verified` only.
- Detected means `decision = read` only.

## Numbers

Four counts, all over the same filter. They add up, so confirmed can never exceed detected.

| Name on the page | Rule |
| --- | --- |
| Vehicles seen | `decision` is read, held or no_plate. Muted context number. |
| Plates read (detected) | `decision = read` |
| Confirmed by backend | `decision = read` and `verification = verified` |
| Read, not confirmed | the rest of read, split below |

Split of "read, not confirmed", counted inside `decision = read` only:

- Unknown plate (`not_found`). Label: "Backend does not know it". The list link lets a person check by hand whether it was a misread or a plate the backend never had. The page does not claim which.
- Rejected (`rejected`). The backend answered and refused the request.
- Backend error or no answer (`error`). Timeout, network, server fault, bad login. The table header note names bad login, so a config fault is visible. It gets its own column only if the backend owner asks.
- Not asked (`skipped`) and no backend result (`verification` missing). They are one segment, one table column ("Not asked") and one link (`backend=unasked`), in the stack, the table and the totals.

Held and no_plate are counted by decision, in the "Vehicles seen" number and one muted row of the stack ("Seen, not read"). They are not backend outcomes.

Rules:
- A percentage always sits next to its count ("412 of 530 read were confirmed").
- Under 20 plates read, the rate is greyed and says "too few reads". The count stays.
- Twins are excluded by default, using the list's own twin rule (same gate and digits within 120 s), computed over the selected range. A switch includes them.
- One always-visible line under the two big numbers: "Confirmed means the backend knew the plate."
- Backend plate numbers are never used as truth.

## Who uses it, and the judges

Trainer: is confirmed rising after a release, which camera or settings version is weak, is Night better than Day.
Ground team: did today's trucks get read, is the backend answering, does each camera still send captures.

Four judges, plus a design, a structural and a code readiness reviewer for the plan itself. One checklist per phase, not a report per judge.

1. **Asha, trainer.** Can she get from a weak bar to the captures behind it, and see reads out of vehicles seen?
2. **Ravi, supervisor, phone, two minutes.** Is today and yesterday the first thing he sees, with last capture time per camera?
3. **Meera, backend owner.** Are "does not know", "rejected" and "no answer" three separate things?
4. **Sceptic.** Do the numbers equal the list for the same filter, today included?

A phase passes when each judge has nothing left that blocks them. Ratings of this plan so far are at the bottom.

## Where it lives

`/captures/analytics`, a page with its own component (`CaptureAnalytics`), reached by a link in the Captures header and back to the list by a link. On the gate page the Captures tab shows a link "See analytics for this gate" that opens `/captures/analytics?gate=<id>`. So a per-gate view exists. The route is placed before `/captures/:eventId` so it is not swallowed. Every filter is in the URL.

Query params, reusing the list's names: `gate` (the device id, as the list's `device`; the link on the gate page shows that one device), `camera`, `backend` (`found`, `not_found`, `rejected`, `error`, `unasked`; `unasked` is skipped plus no result; it narrows the numbers like any filter, and "Vehicles seen" then equals plates read), `version` (`none` means unknown), `release`, `range`, `from`, `to`, `split`, `twins`. `twins=show` includes twins (the list's `dedupe` is off); default hides them. There is no `decision` param, because "detected" is fixed. `analytics_spec` answers 422 for `problem`, `skipped` and `none`.

`range`: `7d` (default), `30d`, `90d`, `all`, or `from` and `to` as Oman dates.

## Page layout

Mobile order is the page order. Filters sit behind a "Filters (n)" button on a phone.

1. **Today and yesterday strip.** Always Oman today and yesterday. Its counts obey every filter except the range (gate, camera, version, release, backend, twins). Its camera list obeys only gate and camera. It shows confirmed out of read ("412 of 530 read were confirmed"), vehicles seen, and per camera the gate's online state and the time since the last capture ("last capture 3 h ago", or "no captures in 7 days"). The page makes no judgement about quiet. The camera read covers the last 7 days plus today and is separate from the range. A gate is online by the existing `is_online` rule.
2. **Filters.** Range, gate, camera, settings version, release, backend outcome, include twins, Clear.
3. **Two big numbers** for the range: plates read, confirmed by backend, with vehicles seen beside them in muted text. Each links to the matching list (see "Click-through"). `7d`, `30d` and `90d` mean the last N complete days, plus today shown as a partial bar. There is no change-against-before figure in this build.
4. **Daily chart, one stacked bar per day.** Until phase 4 adds week and month grouping, the "All" range button is hidden. Order, colour and pattern are defined only in "Palette and controls". Above the stack sits the muted "seen, not read" outline. The total of the solid part is plates read. The newest bar is labelled directly ("412 of 530 read were confirmed"). Series have labels next to the chart, not a legend to decode, and differ by pattern as well as colour. Today's bar has a "so far" label.
5. **Split by.** "Split by: nothing, gate, camera, settings version, release". On every screen: a ranked list of horizontal stacked bars, one row per group ("wb1-left, 412 of 530 read were confirmed"), top 8 with "Show all". One view to build, one scale.
6. **Table.** The same numbers as rows: day, group, vehicles seen, read, confirmed, rate, unknown, rejected, no answer, not asked. It is the accessible view of the chart. It sits below the chart on desktop and behind "Show as table" on a phone. One column per backend outcome plus vehicles seen and plates read, so the columns of a row sum to plates read, and a test checks it. Every row links to the list. Sortable.

Backend outcome as a split (`split=backend`) is dropped: it is already the stack.

## Click-through

Web typing: `EventQuery` gains `from`, `to`, `version`, `release`, and `decision` widens to `read | held | no_plate | not_read`. `toEventQuery` takes parsed values, so its `as` cast goes. `CAPTURE_DEFAULTS` gains `from`, `to`, `version` and `release`, parsed by the existing `useQueryState` and `oneOf` helpers into the typed query. `backendShort` stops mapping both `rejected` and `error` to "No answer" and gets separate labels. The Result and Backend dropdowns get entries for `not_read`, `rejected`, `error` and `unasked`. `unasked` gets its own label, "Not asked or no result", since `BACKEND_LABEL.skipped` is already "Not asked". The `hours` window control copes with `from` and `to` being set.

Every bar, number and row opens `/captures` with the same filters plus `from`, `to` (Oman dates), `view=all` (the web default is `needs-look`) and `backend` for the segment clicked. The list gains `from`, `to`, `version`, `release`, and `rejected` and `error` as separate values of its backend filter (`problem` stays), `backend=unasked` (skipped plus no result), and `decision=not_read` (held plus no_plate). Every link for a backend segment also sends `decision=read`, so a count on the list equals the bar. "Seen, not read" links with `decision=not_read`. `from` and `to` override `hours`. The list keeps its 90-day window in phase 1. Phase 2 widens it to the 10-year span together with the event cap, so the list never reads without a limit. `lib/captures.ts` and its tests change with each step.

## Long ranges

One bar per day for up to 90 complete days plus today. For longer ranges the chart groups by week (over 90 days up to 2 years) and by month (beyond). The table follows the same grouping. There is no daily toggle. A phone scrolls the chart sideways with a fixed bar width and a pinned axis.

Hourly view is out of this build. If it is wanted later it needs its own aggregation. The on-demand design below has no stored key to rebuild.

## Time rules

- A day is an Oman calendar day. `captured_at` is bucketed in Python after parsing, since the stored string can carry a non-Z offset.
- The latest day is partial and labelled "so far". Its rate is shown, not compared.
- Days with no events show an empty slot.
- Clock warning: dropped from this build. `received_at` minus `captured_at` is normal for an offline queue, and the hub already rejects events more than 10 minutes in the future.

## API

One route, admin auth: `GET /api/edge/analytics`.

Query: `range`, `from`, `to`, `gate`, `camera`, `backend`, `version`, `release`, `twins`, `split`. Invalid values return 422, in the style of `_since`: `from` after `to`, unknown `range` or `split`, a `backend` of `problem`, `skipped` or `none`, a date span over 10 years, an event count over the cap. Oman time is `timezone(timedelta(hours=4))`, with no tz database dependency.

Response, a pydantic model exported by the existing generator:

```
{ zone: "Asia/Muscat", grain: "day|week|month", from, to,
  totals: { seen, read, confirmed, not_found, rejected, error, unasked, held, no_plate },
  buckets: [ { start, partial, group, seen, read, confirmed, not_found,
               rejected, error, unasked, held, no_plate } ],
  groups: [ { key, label, ...Counts } ],  // ranked by read
  today: { today: {...counts}, yesterday: {...counts}, now },
  cameras: [ { camera_id, gate, online, last_capture_at } ],
  strip_unavailable: false }
```

`Counts` is one shared pydantic model (`seen, read, confirmed, not_found, rejected, error, unasked, held, no_plate`) used by `totals`, `today`, `buckets` and `groups`. `group` is empty when `split=none`. Formats: `from`, `to` and bucket `start` are Oman dates (`YYYY-MM-DD`); `now` and `last_capture_at` are ISO UTC. Group keys: gate and camera use `device_id/camera_id` and the label "gate / camera"; version uses `camera key + version` with label "wb1-left v3"; release uses the release string; a missing version or release has key `none` and the label "Unknown". Click-through for a camera group sends both `gate` and `camera`. Weeks start on Monday, and a partial first or last week is marked partial. `range` wins over `from` and `to` when both are sent. `7d` is 8 bars: 7 complete days and today. `today` and `cameras` use their own read, `list_between(7 days ago 00:00 Oman, tomorrow 00:00 Oman)` with twin padding, so events up to 10 minutes ahead count as the list counts them, independent of the range. The strip's counts use only today and yesterday of it. The camera list comes from the devices' configured cameras (`camera_status` and `video` keys, as `GateDetail` does), so a camera with no events still appears. A camera with no capture in the 7 days has no history, so it is shown with "no captures in 7 days" and shows no verdict. Bucket counts come from daily data computed before any week or month grouping. Empty days are filled on the server. `gate` is the device id in the API and in the URL. Bookmarks break only if a device is re-issued, which already breaks its other pages.

## How it is built (on demand first)

The route queries events over the range and folds them in one pass. No new storage. This keeps one source of truth, so the chart equals the list, today included.

**Windows.** Every window is `[start, end)` in UTC, built from Oman dates:
- `hours=N` gives `start = now - N h`, `end = None` (open), as today, so events up to 10 minutes ahead still show.
- `from` and `to` are inclusive Oman dates. `start = from 00:00 Oman`, `end = (to + 1 day) 00:00 Oman`. `from` alone means `to = today`. `to` alone is a 422.
- `range=7d` is the 7 complete days before today, plus today as a partial day. `30d` and `90d` follow the same pattern. `all` has no `start`.
- Analytics spans stop at 10 years. The list stops at 90 days in phase 1 and at 10 years from phase 2. A larger value is a 422, never an overflow.

**Shared filter.** `apply_filters(events, spec)` is a pure function in `anpr_core/capture_filter.py`, which also holds `FilterSpec`, `_twins` and `_seconds_between`.
- `FilterSpec` is a frozen dataclass: `start: datetime | None`, `end: datetime | None`, `device: str | None`, `camera: str | None`, `decision: EdgeDecision | NotRead | None`, `backend: BackendGroup | None`, `version: int | NoVersion | None`, `release: str | NoRelease | None` (`NoRelease` means `release_version` is empty), `view: View`, `q: str`, `hide_twins: bool`.
- It returns `Filtered(events, counts, twins)`: the list before the `view` step, the `EventCounts` the list needs, and the twin map the list uses for `twin_of` and `_get_event`. `EventCounts` moves from `anpr_hub.edge_api` to `anpr_core`, and the hub and `tools/export_schema.py` import it from there. `NotRead`, `NoVersion`, `NoRelease`, `BackendGroup` and `View` are enums or literals in `anpr_core`. The classifier returns only `found`, `not_found`, `rejected`, `error`, `skipped` or `none` (`none` is no verification, as today). The filter expands `problem` to rejected plus error and `unasked` to skipped plus none. `View` keeps the list's existing values, which already include `all`. Two hub functions turn query strings into a `FilterSpec` and raise 422 for bad values: `list_spec(query)`, and `analytics_spec(query)`, which wraps it. It forces `decision=read` when `backend` is set, maps `twins=show` to `hide_twins=False` (default `True`), fixes `view` to `all`, and ignores `q` and `decision`.
- Order: twins over the window padded by 120 s, then the cut to `[start, end)` at once (so an event 60 s before `start` is never counted), then `hide_twins`, `device`, `camera`, `decision`, `backend` (no implied decision here, because today `backend=skipped` returns held events and the old-query parity test must pass. The analytics `_spec` sets `decision=read` itself whenever `backend` is set, so `unasked` there cannot include held events), `version`, `release`, `q`, then the counts, then `view`. A test covers the event 60 s before `start`.
- The list gains `from`, `to`, `version`, `release`, and the backend values `rejected`, `error`, `unasked` (`problem` stays). `from` and `to` override `hours`.
- Parity with before: the 120 s padding changes twin flags for events just after `start`. The padding does not make twin status fully window-independent: an event just inside the pad can be a first when its own earlier first lies outside it, so a one-day list and the matching analytics day can differ for a few events at midnight. This is accepted and noted on the page help. This is deliberate and has its own test. Analytics pads the same way, so the list and analytics agree.

**Twin rule, written once.** An event is a twin when an earlier non-twin event (a "first") with the same `gate` and non-empty `digits` exists within 120 s on a different `(device_id, camera_id)`. This is what `_twins` does today, so the index holds firsts only, keyed by `(gate, digits)`. Test: A on camera 1 at 0 s, B on camera 2 at 100 s, C on camera 1 at 200 s gives B a twin and C not. Ordering is by parsed time, not the raw string (a deliberate change, tested with non-Z offsets).

Twin polarity: the list shows twins by default (`dedupe=1`, sent for `twins=hide`). Analytics hides them by default (`twins=show` includes them). Every click-through sends `twins=hide` unless analytics has `twins=show`. A Sceptic test covers both.

**Repository.** `list_between(start, end)` (a `limit` argument is added in phase 2) is added to the `EdgeEventRepository` protocol in `ports.py`, `MemoryEdgeEventRepository` and `FirestoreEdgeEventRepository`.
- Both pad the bounds by one day as strings in the stored format, so a non-Z offset cannot fall outside, and both then re-bucket by parsed time. They behave the same, and a shared test runs on both.
- Firestore needs a chained `where` on the `_Query` protocol, and the fake in `anpr-gcp/tests/fakes.py` supports `<` and `<=` (phase 1, with a fake test).
- `limit` on `_Documents.stream` raises `TooManyEvents`. The new `anpr_core/errors.py` holds it. This is phase 2 work. Phase 1 has `list_between(start, end)` with no limit and no `errors.py`. In phase 2 the analytics route and the list route both turn `TooManyEvents` into a 422.

**Cap.** Phase 1 does not add a cap to the list, which works up to 90 days today with none. The list uses the same constant from phase 2, and `_get_event` also turns `TooManyEvents` into a 422 because it goes through `_select`. `_stats` keeps its own 90-day `MAX_HOURS` and is not widened, with a test. Analytics has a cap of 200,000 events per read (provisional until the phase 2 measurement, which also checks memory and whether the Firestore stream timeout of 60 s needs raising), counted on the raw read before gate and camera filters. Only a narrower range clears it. The 7-day read for the strip and cameras can hit it too. In that case the route still answers, with `today` and `cameras` empty and a flag `strip_unavailable`, and the page says so.

**Other rules.**
- Analytics has no auto-refresh (the list polls every 30 s). It refreshes on a filter change and with a Refresh button.
- `split` is a dict from dimension name to a key function. The route depends on a small `EventReader` interface.
- The aggregation is a pure function, `anpr_core.analytics.summarise(events, spec)`.
- Phase 2 measures one real lifetime query (count, time, read cost, function memory and timeout) in `.docs/overnight-status.md`. If it is too slow or costly, a stored daily cache gets its own plan.
- The twin index keeps, per `(gate, digits)`, only firsts within the last 120 s, dropping older ones as events are swept in time order. Pruning compares the oldest retained first with the current event through `_seconds_between`, so there are about N calls when pruned and about N²/2 when not. Each event compares against a bounded set. The scaling test counts calls of `_seconds_between` (in `anpr_core`, where `_twins` moves) through a counting wrapper, on one gate with the same digits, alternating two cameras, events 200 s apart (so every event is a first and none is a twin, and an unpruned index would compare against all earlier firsts). The count at 20,000 events must stay under 15 times the count at 2,000. It uses no clock and not 200,000 events.

## Look and wording

- Tables and plain bars. No cards with icons, no gradients, no donuts, no gauges.
- One accent for confirmed, one neutral for the rest of read, warm tones for problems. Same colours as the hub.
- Tabular figures, right aligned.
- Words: "Plates read", "Confirmed by backend", "Vehicles seen", "Backend does not know it", "Backend refused it", "Backend error or no answer", "Not asked", "Seen, not read". Short, no em dashes, no marketing words.
- Empty state: "No captures in these days. Check that the gate is online." with a link to the gate. Error state: says what failed, with Retry.
- Loading: filters and axes first, bars fill in. No page-wide spinner.

## Palette and controls

The stock `--chart-1` to `--chart-5` tokens are greys and fail 3:1 on the page, so they are not used. Phase 3 adds dedicated tokens in both `:root` and `.dark` of `index.css`: `--cap-confirmed`, `--cap-unknown`, `--cap-refused`, `--cap-error`, `--cap-unasked`, `--cap-unread`. Each is at least 3:1 against `--background`, including "light solid". Neighbouring segments also differ by pattern, which a rendering test checks. Order bottom to top, each with its pattern so colour is never the only cue:

| Segment | Token | Pattern |
| --- | --- | --- |
| Confirmed | `--cap-confirmed` (the accent) | solid |
| Backend does not know it | `--cap-unknown` | diagonal lines |
| Backend refused it | `--cap-refused` | dots |
| Backend error or no answer | `--cap-error` | cross-hatch |
| Not asked, no result | `--cap-unasked` | light solid |
| Seen, not read | `--cap-unread` | outline only |

The tokens are written as hex in `index.css` for `:root` and `.dark`, and `--background` is converted from its oklch value by a small function in the test. A unit test imports `index.css?raw` (falling back to `readFileSync` if Vitest's `css: false` returns an empty string), asserts that all 12 tokens (6 per theme) were found so it cannot pass on nothing, and checks 3:1 contrast for each `--cap-*` token in both themes. jsdom is not involved, and there is no second colour table in TypeScript. Segment names are written beside the chart, not in a legend box.

Control budget, so a phone is not cluttered:
- Always visible: range (a segmented control: 7d, 30d, 90d, All) and "Filters (n)".
- Inside Filters: gate, camera, version, release, backend outcome, include twins, custom dates, Clear.
- "Split by" is one select under the chart.
- The table is below the chart on desktop and behind "Show as table" on a phone. There is no daily toggle; the table uses the same grouping as the chart.
- No tab strip on a phone: "Analytics" is a link in the Captures page header.

## Charts and accessibility

No chart library is installed (checked in `package.json` before building). Hand-written SVG, about 150 lines.
- The chart is one tab stop. Arrow keys move between bars. A text readout under the chart shows the focused bar.
- The SVG has `role="img"` and a summary. The table is the full accessible version.
- Pattern as well as colour. Tap targets 44 px wide on a phone, wider than the bar.
- Reduced motion: bars do not animate.

## Phases

Each phase ships with tests and shows its result. The judges' checklist runs after each.

1. **Plumbing, no analytics yet.** Shared `apply_filters` with the indexed twin rule, `list_between`, list `from`/`to`/`version`/`release`, separate `rejected` and `error` backend groups, and the web query layer. The only visible change is the new list filters and the separate rejected and error values. Tests: the list gives the same results as before for old queries, except the deliberate twin-padding case; twins at a range edge; non-Z offsets; Oman midnight; the scaling test; the three-event twin test; the list's counts unchanged by the extraction; both repositories pass one shared `list_between` test; the fake's `<` and `<=` operators.
   Shows: the list filtered to one Oman day, version and release by URL.
2. **Aggregation and route.** `summarise`, the `today` block, the `cameras` list with `last_capture_at`, `strip_unavailable`, the schema, the 422 cases, the cap with `limit`, `TooManyEvents` and `errors.py`, the list route's 422 for `TooManyEvents`, the list's `hours` and span limit widened to 10 years (a test for each), TS types. Day grain only. The route accepts `split` and returns an empty `groups` list until phase 4, so the schema does not change later. The models are added to `CONTRACT` in `tools/export_schema.py`, `schema.json` is regenerated, and `edgeAnalytics` is added to `client.ts`. Tests: counts equal the list for the same filter, today included; partial day; empty range; each backend status and a missing one; confirmed never above read; held and no_plate excluded from the backend split.
   Shows: one real day checked against the list, and the lifetime measurement recorded.
3. **Page: strip, range, filters in URL, two numbers, daily stacked chart, click-through, table.** Palette and controls as fixed above. Until phase 4 the route answers 422 for a span of more than 90 complete days (today excluded), the custom date picker allows `to - from` of at most 90 days (90 complete days plus today), `range=90d` returns 200, 91 complete days returns 422 (a test covers both), and the "All" button is hidden. The lifetime measurement in phase 2 runs from a script, not the route. The strip numbers link to the list for that day and the filters in force.
   Shows: Ravi's today view, Asha's first question, Meera's three outcomes.
4. **Split by and week and month grouping.** Phase 4 also lifts the 90-day limit below and updates the phase 2 `range=all` route test. For `range=all` the response `from` carries the first event day, and click-through links send it.
   Shows: camera against camera, version against version, release against release, and the lifetime view.
5. **Polish.** Phone layout, a11y pass, empty and error states, docs, lessons.

Parked until asked: computed notes, a quiet-camera verdict, a change-against-previous-period figure, CSV download, hourly view, review outcome as a dimension (needs `review.outcome` in the aggregation), clock-skew warning, stored rollup.

## Risks

- A rising confirmed rate can come from the backend list growing. The always-visible line says what confirmed means.
- Events from before the settings-version rollout have no version. They show as "unknown", not hidden.
- Lifetime reads may be slow. Phase 2 measures before anything is added.

## Ratings by round (out of 10)

| Judge | R1 | R2 | R3 | R4 | R5 | R6 | R7 | R8 | R9 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Design | 7 | 8 | 8 | 9 | 9 | 9 | 9 | 9 | 9 |
| Structural | 6 | 7 | 8 | 8 | 8 | 8 | 8 | 8 | 9 |
| Asha (trainer) | 6 | 8 | 8 | 9 | 9 | 8 | 9 | 9 | 9 |
| Ravi (supervisor) | 5 | 8 | 8 | 7 | 9 | 9 | 9 | 9 | 9 |
| Meera (backend) | 6 | 8 | 8 | 9 | 9 | 9 | 9 | 9 | 9 |
| Sceptic | 6 | 7 | 8 | 7 | 8 | 8 | 8 | 9 | 9 |
| Code readiness reviewer | 5 | 7 | 7 | 7 | 7 | 8 | 8 | 8 | 8 |

Revision 15 cut the Notes block, the quiet-camera verdict and the change-against-before figure. They are parked. R9 persona scores assume the stale text was removed, which revision 16 did.

## Using the page

- Open Captures, then Analytics, or a gate's Captures tab, then "See analytics for this gate".
- Pick days (7, 30, 90, all time, or two dates). Over 90 days the bars become weeks, over two years months.
- "Plates read" is every capture where a plate was read. "Confirmed by backend" is the part of it the backend knew. The rate shows from 20 reads.
- Every number, bar and row opens the capture list for exactly those captures. The list shows the first camera of a truck only, as the chart does.
- "Split by" breaks the range down by gate, camera, camera settings version or model release, so Night and Day versions can be compared.
- A read of more than 200,000 captures is refused with "choose fewer days": pick one gate or fewer days.
