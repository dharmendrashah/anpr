# 37. Reading by plate colour (14 Dec)

Colour is estimated from the plate crop (median hue of the bright part of the plate). There is no colour field on events or images; this is a rough analysis, not a stored tag.

## Backend pass share by colour (1109 passes with digits and a picture, 8 to 14 Dec)

| Colour | Passes | Passed by backend | Day | Night |
|---|---|---|---|---|
| Red | 583 | 72% | 79% | 62% |
| White or grey | 392 | 56% | 72% | 36% |
| Blue or other | 57 | 67% | 75% | 38% |
| Yellow | 44 | 64% | 71% | 55% |
| Green (public transport) | 33 | 12% | 8% | 15% |

By digit count: 4 digits 68%, 3 digits 35%, 5 digits 17%.

## What the pictures show

- "White or grey at night" is mostly red plates washed out by the light or smeared by motion, not white plates. The 36% is the night problem, not a colour problem.
- Green plates are sharp, large and easy for a person. The reader still gets them wrong (digit swaps such as 2443 read as 72443, 56300 read as 56880). Even on its own training pictures it reads only 10 of 26 green plates exactly.
- Green plates have 5 digits and a different font. Only 26 of 540 training plates are green, and the training draws plates uniformly, so the reader rarely practises them.
- Frames of one pass often disagree on green and washed-out plates, so the vote is split (confidence 0.50) and the pass is held or not asked.

## On the typed test sets (reader as chosen now)

Red 89%, white 89% (val and golden together, 280 plates). White is not worse than red when the picture is sharp. Green: 0 of 4. Too few green plates in the tests to trust any number.

## Training data by colour (digit reader)

Train 540: red 305, white 163, yellow 31, green 26, other 15. Val 111: green 1. Golden 193: green 3. Live 60: green 0.

## Not verified

- Colour is a rough estimate. Some "white" plates are washed-out red.
- The backend may not know some plates (green plates may be vehicles it has no record of), so part of the green gap may not be reading errors. Frames disagreeing on the digits says at least part of it is.

## What was changed (14 Dec, owner said go for steps 1 and 3)

Step 1, practise the weak plates (`apps/ml/src/anpr_ml/torch_digits.py`, `plate_groups.py`, `torch_ocr.py`):
- Training no longer picks typed plates evenly. Each plate has a kind (colour group plus digit count) and rarer kinds get more turns: weight = count to the power of minus 0.5, with a floor of 10 so a single plate is not shown over and over. `DigitTrainParams.balance` (default 0.5; 0 is the old even picking). On the current 540 typed plates green goes from about 5% of turns to about 11%.
- Recolouring: about a third of training pictures get their colour channels swapped (a red plate with white digits becomes a green plate with white digits) and about one in twelve are turned light-on-dark. It ramps up with the blur practice. `DigitTrainParams.recolour` (default on).

Step 3, check each kind at release (`anpr_core/ocr.py`):
- Both readers are scored by plate colour on the golden and live plates together (`OcrMetrics.by_group`). The release rule refuses a reader that is worse than the chosen one by more than 10 points on a colour that both readers saw at least 10 plates of.
- Today this rule can only check red (160 plates) and white (71). Green has 3, yellow 11 (borderline), other 8. Green will be checked once people have typed more green plates (step 2).

Not verified: nothing is trained yet with the new settings, so there is no result. The colour groups are an estimate from the picture. A green gain cannot be measured until there are more typed green plates in the test sets.
