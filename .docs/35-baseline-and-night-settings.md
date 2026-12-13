# Baseline pass share and night camera settings (13 Dec)

Read-only counts from the hub database. Nothing was changed on a gate or a camera.
Events exist from 9 Dec 08:49 UTC to 13 Dec 09:04 UTC: 1138 passes.

## 1. Baseline: backend pass share

Pass = the backend found the vehicle for exactly our digits (`backend_confirms_digits`).
The share is passes divided by passes that have digits. "Asked" = we sent the read to the backend.

| Gate | Passes | With digits | Asked | Passed | Pass share of digits | Held |
|---|---|---|---|---|---|---|
| wb1-left | 310 | 265 | 205 | 176 | 66% | 60 |
| wb1-right | 385 | 278 | 153 | 122 | 44% | 125 |
| wb02-left | 191 | 140 | 95 | 85 | 61% | 45 |
| WB02 right | 252 | 160 | 114 | 105 | 66% | 46 |
| All | 1138 | 843 | 567 | 488 | 58% | 276 |

By edge software version (all gates together, so camera settings and time of day are mixed in):

| Edge | Passes with digits | Asked | Passed | Pass share |
|---|---|---|---|---|
| 1.0.1 | 146 | 71 | 49 | 34% |
| 1.3.0 | 108 | 62 | 56 | 52% |
| 1.5.0 | 241 | 179 | 156 | 65% |
| 1.7.0 | 134 | 86 | 74 | 55% |
| 1.9.0 | 100 | 82 | 73 | 73% |
| 1.10.0 | 12 | 12 | 12 | 100% (12 passes only) |

Read this with care:
- 1.9.0 ignores passes under 5 frames and fronts under 5% area, so those passes are no longer events. Its
  share is not like for like with older versions.
- 1.10.0 asks every read, so "asked" rises by design. The number to watch is Passed, not Asked.
- 1.10.0 has 12 passes, all in daylight on 13 Dec. It says nothing yet.
- The share by day for the same gate moves a lot (wb1-right 12% to 78%), because the camera settings changed
  the same days. Compare a gate with itself over at least two days.
- Missed trucks (no pass at all) are not in these counts. A "not found" can be an unregistered truck.

Which gate runs 1.10.0 (device list, 13 Dec 09:06 UTC): `gate-wb1-left`, `gate-wb1-right` and
`gate-wb2-left` are all on 1.10.0. Only `gate-wb2-right` is on 1.5.0. First 1.10.0 pass (Oman time):
wb1-left 10:54, wb1-right 11:07, wb02-left 12:30. The plan was one gate first. Three gates now have it,
so there is no 1.9.0 gate left to compare against except by time.

## 2. Night camera settings

The four cameras use the same settings family, but the version numbers differ per camera, so they are
matched by their values:

| Family | Settings | On |
|---|---|---|
| A | As found: automatic exposure, shutter 100, gain 0 | 9 to 10 Dec |
| B | Manual, shutter 500, gain 25 | 10 Dec |
| C | Manual, shutter 1000, gain 10 | 10 Dec afternoon |
| D | C plus gain limit 60 and slowest shutter 100 | 10 Dec 17:35 UTC to 12 Dec 18:25 UTC |
| E | D plus day/night mode fixed to "day" | since 12 Dec 18:25 UTC (not on wb02-left) |

Night = 17:00 to 07:00 Oman time. All gates pooled:

| Family | Night passes | Plate sharpness (median) | Share below 2 | Plate width (px) | Digits read | Pass share of digits |
|---|---|---|---|---|---|---|
| A | 121 | 0.46 | 95% | not kept | 66% | 19% |
| B | 64 | 0.63 | 82% | 122 | 70% | 33% |
| C | 24 | 0.76 | 83% | 152 | 75% | 50% |
| D | 269 | 1.17 | 91% | 141 | 63% | 46% |
| E | 66 | 1.55 | 81% | 155 | 97% | 69% |

By day the same families barely differ (sharpness 2.2 to 2.4, pass share 69% to 75%), so the change is a night effect.

By gate, night, D then E:

| Gate | D sharpness | E sharpness | D pass share | E pass share | E passes |
|---|---|---|---|---|---|
| wb1-left | 1.56 | 1.58 | 63% | 45% | 11 |
| wb1-right | 1.10 | 1.66 | 37% | 78% | 32 |
| WB02 right | 0.90 | 1.14 | 46% | 67% | 23 |
| wb02-left | 0.95 | not on E | 35% | n/a | 0 |

What this says:
- Each step made the night plate sharper: 0.46, 0.63, 0.76, 1.17, 1.55. Night is still blurred (about 80% of
  plates under sharpness 2), but the trend is steady and it is the camera, not a model.
- E is the best so far at night, but it rests on one night (12 to 13 Dec), 66 passes, and wb1-left did not gain.
- The pass share is also moved by the edge version (held reads, ask rules), so sharpness and plate width are the clean measures.
- I do not know what "day/night fixed to day" does to the picture on these Uniview cameras. The result is measured, not explained.

Not done: changing any camera. A next test is to put wb02-left on E (it has D), wait three nights,
and compare it with wb1-right. The hub's camera page does this in one save.

## 3. Plate finder training data

116 pictures with a person-drawn plate box far bigger than the plate are marked `plate_box_loose` and left
out of plate finder training (owner's yes, 13 Dec). The front finder and the digit reader still use them.
Ids: measured with plate finder v7 on 13 Dec (box at least 1.25 times the finder's area, overlap under 75%).
Saving the picture again in review clears the mark.

## 4. Day against night, per gate (9 to 13 Dec, 1141 passes)

Day = 07:00 to 17:00 Oman time. "No plate" = no plate found. "Read" = the pass has digits. "Asked" = sent to the
backend (before 1.10.0 a held read was not asked). "Passed" = the backend found the vehicle for exactly our digits.

| Gate | Period | Passes | No plate | Read | Held | Asked | Passed | Passed of reads | Passed of all passes | Passed of asked | Plate sharpness |
|---|---|---|---|---|---|---|---|---|---|---|---|
| wb1-left | day | 179 | 13% | 87% | 11% | 137 | 120 | 77% | 67% | 88% | 2.32 |
| wb1-left | night | 131 | 17% | 83% | 31% | 68 | 56 | 51% | 43% | 82% | 1.33 |
| wb1-right | day | 162 | 35% | 65% | 22% | 71 | 57 | 54% | 35% | 80% | 2.0 |
| wb1-right | night | 224 | 23% | 77% | 40% | 83 | 66 | 38% | 29% | 80% | 0.90 |
| wb02-left | day | 137 | 21% | 79% | 17% | 85 | 75 | 69% | 55% | 88% | 1.95 |
| wb02-left | night | 55 | 40% | 60% | 40% | 11 | 11 | 33% | 20% | 100% | 0.74 |
| WB02 right | day | 119 | 17% | 83% | 11% | 86 | 77 | 78% | 65% | 90% | 2.4 |
| WB02 right | night | 134 | 54% | 46% | 25% | 28 | 28 | 46% | 21% | 100% | 0.88 |
| All gates | day | 597 | 21% | 79% | 15% | 379 | 329 | 70% | 55% | 87% | 2.24 |
| All gates | night | 544 | 31% | 69% | 34% | 190 | 161 | 43% | 30% | 85% | 1.02 |

What it says:
- When a read is asked, it is right about as often at night as by day (85% against 87%). The reader is not the main night problem.
- The night gap is in three steps before the backend: more passes with no plate (31% against 21%), more held reads (34% against 15%), and so fewer reads asked (about half against four fifths of reads). Held reads were not asked before 1.10.0.
- 1.10.0 asks every read, so the night "asked" and "passed" counts should rise. Not seen yet: its first passes were in daylight.
- Worst night gates: WB02 right (54% no plate, tiny fronts, still on edge 1.5.0) and wb1-right (40% held). Best: wb1-left.
- Digit reader on the older golden and validation sets (chosen reader v2), exact whole plate: golden day 88% (129 of 147),
  night 76% (35 of 46); validation day 94% (67 of 71), night 91% (29 of 32). Small night counts.
- Plate finder on golden (13 Dec, full frame): right box day 96.7%, night 97.0%. Front finder: day 99.3%, night 100%. The finders are not the night problem.

## 5. Night test started on one camera (13 Dec)

Why: a night frame (10 Dec 18:31) shows the headlights blooming over the plate. The plate is washed out, not dark.
Every step to a faster shutter made night plates sharper (500: 0.63, 1000: 0.76), so the next step is a faster shutter.

- `wb1-right` (hub version v5): same as v4 but shutter 2000 instead of 1000. Saved and read back from the camera.
- Schedule on `wb1-right`: v4 from sunrise plus 30 minutes, v5 from sunset minus 30 minutes (16:56 Oman today).
  By day the camera is back on v4 (read back: shutter 1000 at 13:20 Oman).
- The other three cameras are unchanged and act as the comparison. Best control: `wb1-left` (same family E).
- `wb02-left` was not changed. Its camera already reports day/night = day although its version does not set it,
  so the hub said "nothing changed". My earlier "E not on wb02-left" was therefore wrong: it is probably the same as E in practice.
- Judge after three nights (about 16 Dec): night plate sharpness, held share and passed share on `wb1-right`
  against `wb1-left` and `wb02-left`. Undo: pause the schedule, or reset to v4.
- Not verified: how the shutter 2000 night frames look. Check one night snapshot tonight.

## 6. All four cameras on the night test (13 Dec)

The owner copied v5 (shutter 2000) from `wb1-right` to the other three cameras at 14:17 Oman time, with no schedule.
They then ran shutter 2000 in daylight. I added the same schedule to each, so the day version comes back by day:

| Camera | Day version (sunrise + 30) | Night version (sunset - 30) |
|---|---|---|
| wb1-left | v5 | v6 |
| wb1-right | v4 | v5 |
| wb2-left | v3 | v4 |
| WB2-RIGHT | v4 | v5 |

Read back from the cameras at about 14:30 Oman: shutter 1000 on all four. Night versions apply from 16:56.
There is no unchanged camera left, so the comparison is each camera's own night against its earlier nights (family D and E above).
Undo: pause the schedule on a camera, or save the day version again.
