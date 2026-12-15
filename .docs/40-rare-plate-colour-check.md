# 40. The plate colour test, checked on every hub picture (16 Dec)

All 4,897 pictures of the hub were downloaded (`.data/hub-pictures/`, not committed) and the chosen
plate finder plus the hub's colour test (`apps/hub/src/anpr_hub/plate_kind.py`) were run on each,
then the crops were looked at by eye.

| Test said | Count | What they really are |
|---|---|---|
| red | 3,596 | not looked at one by one |
| no plate found | 857 | not looked at |
| green | 41 | all 41 are green plates (Dubai public transport, 9 different plates), some blurred |
| green with white body | 30 | 28 right; 2 are one red plate "3648YS" under a yellow band (fixed) |
| white | 152 | 51 were grey night pictures (kerb stones and plates, colour unknowable); about 60 red plates washed out by light; about 10 real white plates (D 23419, 30631, 98657, 94028, 49107); about 7 green-strip plates with weak colour; the rest blurred |
| other | 221 | mostly dark red plates, kerb stones, a few blurred green plates the test missed (about 3 of 48 looked at) |

Fixes made from this: a grey picture gives "other" (removes the 51 kerb and night hits) and a
yellow band is no longer taken for the green strip. The list label is "Unusual plate colour"
because most "white" are washed-out red plates, which are also worth typing (the reader does worse
on them).

After the fixes about 100 pictures of the 4,897 (2%) would be flagged: 41 green, 28 green strip,
about 100 white. Real white UAE-style plates stay at about 10 pictures of 4 plates: too few to train
on, so the weekly flow of typed gate plates is still the only way to get more.

Not checked: the finder misses on 857 pictures (some are rear views, which is right); the "other"
group was only looked at in a sample of 48.
