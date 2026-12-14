# Hardware controller handover (edge 1.11.0)

Owner request, 14 Dec. After the backend confirms a plate, the gate hands the vehicle to the hardware controller (barrier and platform).

## Flow on the gate
front found -> plate found -> digits read -> backend asked -> backend confirms -> controller.

- "Backend confirms" is the same rule as Passed by backend: status found, match type `ALL_DIGITS`, matched value equal to our digits (`anpr_core.edge.confirms_digits`). A looser match (three digits) does NOT open the barrier. A back or side of a vehicle never reaches the plate step, so it never reaches the controller.
- The call: `POST <address>/api/v1/vehicles`, header `Authorization: Bearer <token>`, body `{"vehicleNumber": "<digits>", "side": "LEFT|RIGHT"}`.
- It runs on its own thread (`apps/edge/src/anpr_edge/handover.py`). A busy controller never slows a camera, the hub report or the next pass.
- 202: accepted, done, not sent again. 409 and 503: try again every 2 s, give up after 30 s. 400 and 401: not retried, the status says what to fix. Controller not reached: retried like 409. Only the newest waiting vehicle is kept. Resending the same plate and side is safe (the controller returns the same cycle).

## Where the setting lives
- On the hub, on the gate's device record: `controller` = address, token, side, on/off (`anpr_core.controller`). Set on the gate's Settings tab ("Hardware controller") or `PUT /api/edge/devices/<id>/controller`.
- The token is write-only: the dashboard and every list show address, side and on/off, never the token. Leaving the token empty on a later save keeps the saved one. The first save needs one.
- The gate pulls it with `GET /api/edge/controller` on every heartbeat (30 s). Off or never saved answers `{"controller": null}`. The gate keeps it in memory only, not on disk: after a gate restart while the hub is unreachable, no hand-over happens until the first successful pull.
- The token is stored on the hub in the gate's record in Firestore (the owner asked for host and token on the hub). It is not in Secret Manager.
- The gate reports the last outcome in its heartbeat (`handover_status`, shown on the Settings tab). The token never appears in it or in a log.

## Not built (on purpose)
- No per-pass record of the hand-over on the event. Only the last outcome per gate.
- No LEFT/RIGHT per camera: one side per gate device.

## Not verified
- No call to a real controller yet. The controller answers 409 for every call today (S3 fault, `pad_occupied`). Tests use fakes.
- Time from backend answer to controller call on a Jetson.
