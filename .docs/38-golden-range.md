# How wide is the golden set? (14 Dec)

Counted from the 1253 human-typed plates that are not in the exam. 192 are golden (129 different plate numbers). Colour is an estimate from the picture (code in `plate_groups.py`), not typed.

## What the golden set holds now (plates)

| Kind | In golden | Typed and free | Note |
|---|---|---|---|
| Red | 79 | 243 | 61% of golden |
| White or washed-out | 44 | 136 | |
| Green | 3 | 22 | cannot be scored |
| Other colour | 5 | 16 | mostly dark red |
| Yellow | 9 | 26 | |
| 3 digits | 7 | 26 | |
| 4 digits | 118 | 323 | 93% of golden |
| 5 digits | 4 | 40 | |
| 1 or 3 letters | 0 | 4 | very rare |
| Blurry | 5 | 23 | |
| Medium blur | 22 | 102 | |

## Proposal (not applied)

Add 29 plates, one picture each, chosen to fill the thin kinds: green 3 to 12, other 5 to 10, yellow 9 to 12, 3 digits 7 to 16, 5 digits 4 to 20, blurry 5 to 15, medium blur 22 to 32. The golden set goes from 192 to 221 pictures. Red falls from 61% to 56%. Picks are in the scratch folder (`gold_pick.json`, `gold_pick.png`).

## Costs and cautions

- Every picture of a plate number that goes golden leaves training. 66 training or validation pictures would leave. Green would keep only 12 typed pictures to train on.
- The golden version changes. Older scores stop matching. The next training run scores the chosen model again on the new set.
- Looking at the 29 pictures: the typed text of at least two looks wrong (65271 reads 65721 in the picture; 2513B shows two letters, Y B). Golden text must be certain. A second person must type every pick blind before it is added.
- The colour estimate is wrong for dark red plates (called "other") and washed-out red plates (called "white"), and some plates have a green top on a white body.

## Applied (14 Dec, owner's yes: more mixed types, no blurry)

Blurry plates were left out. 31 plates were picked from the typed, unblurred ones. Five were dropped after looking at the pictures, because the typed text did not match: `2513B` (picture shows Y B), `506JWA`, and `1248`, `129`, `2449` (typed without the letters the plate shows). 26 pictures were added through the hub (`PUT /api/images/{id}/golden`), none failed. The golden set holds 192 + 26 typed plates now (the hub's golden list shows 258 pictures in all).

Added by kind (colour is an estimate): green 11, white 7, other 5, red 5, yellow 3 (before dropping 5); 3 digits 9, 5 digits 16, 1 or 3 letters 3.

Cautions: the digit-only typing convention is unclear (plates with letters typed as digits only), so the 105 letterless golden pictures may hide missing letters; the golden version changed, so older scores no longer compare; 79 training pictures left training. A finder run `ba97a2b243b8` was running when the set changed and scores on the old set.
