# Hardware controller handover (edge 1.11.0, retries and per-pass record in 1.12.0)

Owner request, 14 Dec. After the backend confirms a plate, the gate hands the vehicle to the hardware controller (barrier and platform).

## Flow on the gate
front found -> plate found -> digits read -> backend asked -> backend confirms -> controller.

- "Backend confirms" is the same rule as Passed by backend: status found, match type `ALL_DIGITS`, matched value equal to our digits (`anpr_core.edge.confirms_digits`). A looser match (three digits) does NOT open the barrier. A back or side of a vehicle never reaches the plate step, so it never reaches the controller.
- The call: `POST <address>/api/v1/vehicles`, header `Authorization: Bearer <token>`, body `{"vehicleNumber": "<digits>", "side": "LEFT|RIGHT"}`.
- It runs on its own thread (`apps/edge/src/anpr_edge/handover.py`). A busy controller never slows a camera, the hub report or the next pass.
- 202: accepted, done, not sent again. 409, 503 and controller not reached: the same plate and side is sent again every 2 s for as long as the vehicle is still detected at the gate (its pass is open). There is no time limit: one controller cycle can be longer than any fixed wait, and a truck can arrive behind another. It stops on a 202, or when the vehicle is no longer detected (always tried once first). 400 and 401 are not retried (the controller says the request or token must change first); the status says what to fix. Only the newest waiting vehicle is kept (a newer confirmed vehicle replaces it). Resending is safe (the controller returns the same cycle for the active vehicle).
- A pass is closed when the truck has left (2 s gap) or after 10 s in view, so a truck that stays longer is still "at the gate" and keeps being sent.

## Where the setting lives
- On the hub, on the gate's device record: `controller` = address, token, side, on/off (`anpr_core.controller`). Set on the gate's Settings tab ("Hardware controller") or `PUT /api/edge/devices/<id>/controller`.
- The token is write-only: the dashboard and every list show address, side and on/off, never the token. Leaving the token empty on a later save keeps the saved one. The first save needs one.
- The gate pulls it with `GET /api/edge/controller` on every heartbeat (30 s). Off or never saved answers `{"controller": null}`. The gate keeps it in memory only, not on disk: after a gate restart while the hub is unreachable, no hand-over happens until the first successful pull.
- The token is stored on the hub in the gate's record in Firestore (the owner asked for host and token on the hub). It is not in Secret Manager.
- The gate reports the last outcome in its heartbeat (`handover_status`, shown on the Settings tab). The token never appears in it or in a log.

## Per-pass record (1.12.0)
- Each pass carries `handover`: `sent`, `refused` (with a note such as "HTTP 409 for 47 s, then the vehicle left") or `not_sent` (with the reason: no plate read, backend not asked, did not find the plate, matched only part of the plate, gave no usable answer, replaced by a newer vehicle, controller switched off). Empty on a gate with no controller, and while the answer is pending.
- Not-sent reasons are on the pass when it is sent to the hub. The controller's answer comes later: the gate posts it to `POST /api/edge/events/<id>/handover` once the hub has the pass (retried every round for up to 10 minutes, memory only: lost if the gate restarts first). Shown in the Controller column of the Captures and Passed by backend lists and in "The gate said".

## Not built (on purpose)
- No LEFT/RIGHT per camera: one side per gate device.

## Not verified
- No call to a real controller yet. The controller answers 409 for every call today (S3 fault, `pad_occupied`). Tests use fakes.
- Time from backend answer to controller call on a Jetson.
