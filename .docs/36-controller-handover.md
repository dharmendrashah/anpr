# Hardware controller handover (edge 1.11.0, retries and per-pass record in 1.12.0, early in 1.13.0, backend record in 1.14.0, unconfirmed reads in 1.16.0)

Owner request, 14 Dec. After the backend confirms a plate, the gate hands the vehicle to the hardware controller (barrier and platform).

## Flow on the gate
front found -> plate found -> digits read -> backend asked -> backend confirms -> controller.

- The gate hands over whenever the backend returns a vehicle record (status found), whatever the match type: `ALL_DIGITS`, `FIRST_4_DIGITS`, `LAST_4_DIGITS`, `FIRST_3_DIGITS`, `LAST_3_DIGITS`. Owner request, 18 Dec: the controller always gets what the backend returns, nothing is held. `vehicleNumber` is the plate the camera read; the controller compares it and the record (`backendId`, `backendVehicleNumber`) with the kiosk's. Nothing found, no answer or no backend: not sent. A back or side of a vehicle never reaches the plate step, so it never reaches the controller.
- Risk, decision D19 in doc 13: a 3 or 4 digit match can be a different vehicle with the same digits. The owner asked for it knowingly; the controller side is the check.
- Early hand-over (below) still waits for the exact rule (`confirms_digits`: `ALL_DIGITS`, matched value equal to our digits). A partial match is handed over when the pass closes (the final vote), because the controller keeps the first record it gets for a vehicle and a later frame may match better.
- Training: a pass the backend matched only in part is NOT a training example and does not count as Passed by backend (exact). It shows in Needs a look with the reason "Backend matched only part" (`backend_partial`). A person fixes the plate there; only then it can train. The pass record still says `sent`.
- The call: `POST <address>/api/v1/vehicles`, header `Authorization: Bearer <token>`, body `{"vehicleNumber": "<digits>", "side": "LEFT|RIGHT"}`.
- It runs on its own thread (`apps/edge/src/anpr_edge/handover.py`). A busy controller never slows a camera, the hub report or the next pass.
- 202: accepted, done, not sent again. 409, 503 and controller not reached: the same plate and side is sent again every 2 s for as long as the vehicle is still detected at the gate (its pass is open). There is no time limit: one controller cycle can be longer than any fixed wait, and a truck can arrive behind another. It stops on a 202, or when the vehicle is no longer detected (always tried once first). 400 and 401 are not retried (the controller says the request or token must change first); the status says what to fix. Only the newest waiting vehicle is kept (a newer confirmed vehicle replaces it). Resending is safe (the controller returns the same cycle for the active vehicle).
- A pass is closed when the truck has left (2 s gap) or after 10 s in view, so a truck that stays longer is still "at the gate" and keeps being sent.

## Early hand-over (1.13.0)
Owner request, 14 Dec: hand over as soon as the backend confirms, not when the pass closes.
- On a gate with the controller on, once two frames of an open pass read the same digits the gate asks the backend at once (`GateRunner._ask_early`). If the backend confirms (the rule above), the plate goes to the controller then, while the vehicle is still there.
- At most 2 early backend calls per pass. An error answer is asked again, an answer is reused. When the pass closes, a read already asked is not asked again; a different final read is asked as before.
- Each early call has its own id (`<event id>-1`, `-2`) so the backend does not take it for a repeat. The pass's event keeps its plain id and the same id is used for the controller record.
- Once a plate was handed over for a pass, no second plate is sent for that pass, even if the final vote differs. The event then shows the final read while the controller got the earlier one. Rare; if it happens the pass list shows both.
- A gate with no controller behaves as before: one backend call when the pass closes.
- Not verified: backend load from the extra calls (about one more per pass), and the real time saved. Tests use fakes.

## Backend record fields (1.14.0)
Controller request, 16 Dec. The kiosk weighs whichever vehicle code the driver scans and does not say if it differs from the vehicle we sent. The controller compares two backend record ids: the one the gate matched (sent now) and the one the kiosk reports after weighing. Neither the backend nor the kiosk can do that comparison.
- The request gets two optional fields: `backendId` (`data.id` of the matched backend record, at most 100 characters) and `backendVehicleNumber` (`data.vehicle_no` of the same record, at most 30). `vehicleNumber` is unchanged: it is still the camera plate.
- Both or neither. Both come from the same record in the backend answer that confirmed the plate. If the answer has no `data`, a missing or empty field, or a value over the limit, both are left out (never cut, never null or empty). A numeric `id` is sent as text.
- The record is fixed when the vehicle is offered and every retry sends the same values (409, 503, not reached). A newer vehicle brings its own record; it never inherits the old one.
- The record lives in gate memory only. It is not stored on the pass, not sent to the hub and not in a list. The response handling is unchanged: 202, 409, 503, 400 and 401 mean what they did.
- Safe in either order: a controller that does not know the fields ignores them; a controller that gets none reports "no expected id".
- Not verified: against the real controller (it answered 409 for every call, S3 fault); the exact shape of the real backend `data` (`id` as text, `vehicle_no`) was taken from the request, not seen in a live answer here.

## Unconfirmed reads (1.16.0)
Controller request, 18 Dec. When the camera read a plate and the backend did not confirm it, no vehicle is handed over, so the controller's daily report could not tell this from a truck the camera never saw.
- The gate sends `POST <address>/api/v1/unconfirmed`, same bearer token, body `{"vehicleNumber": "<digits>", "side": "LEFT|RIGHT", "result": "not_found|error"}`. `not_found`: the backend answered and knows no such vehicle. `error`: no usable answer (timeout, error status, or refused). The controller answers 202 and only notes it.
- Sent when the pass closes and the handover reason is "did not find the plate" or "gave no usable answer", only on a gate with the controller on. Not sent for a plate that was never read, a backend that was not asked, or a found record.
- Told once, never retried: a failure is logged without the token and dropped. At most 50 wait; the newest win. It runs on the handover thread, before the waiting vehicle, and never changes the pass record or the status.
- Safe in either order: a controller older than 0.22.0 answers 404, which the gate ignores.
- Not verified: against the real controller 0.22.0.

## Where the setting lives
- On the hub, on the gate's device record: `controller` = address, token, side, on/off (`anpr_core.controller`). Set on the gate's Settings tab ("Hardware controller") or `PUT /api/edge/devices/<id>/controller`.
- The token is write-only: the dashboard and every list show address, side and on/off, never the token. Leaving the token empty on a later save keeps the saved one. The first save needs one.
- The gate pulls it with `GET /api/edge/controller` on every heartbeat (30 s). Off or never saved answers `{"controller": null}`. The gate keeps it in memory only, not on disk: after a gate restart while the hub is unreachable, no hand-over happens until the first successful pull.
- The token is stored on the hub in the gate's record in Firestore (the owner asked for host and token on the hub). It is not in Secret Manager.
- The gate reports the last outcome in its heartbeat (`handover_status`, shown on the Settings tab). The token never appears in it or in a log.

## Per-pass record (1.12.0)
- Each pass carries `handover`: `sent`, `refused` (with a note such as "HTTP 409 for 47 s, then the vehicle left") or `not_sent` (with the reason: no plate read, backend not asked, did not find the plate, gave no usable answer, replaced by a newer vehicle, controller switched off). Empty on a gate with no controller, and while the answer is pending.
- Not-sent reasons are on the pass when it is sent to the hub. The controller's answer comes later: the gate posts it to `POST /api/edge/events/<id>/handover` once the hub has the pass (retried every round for up to 10 minutes, memory only: lost if the gate restarts first). Shown in the Controller column of the Captures and Passed by backend lists and in "The gate said".

## Not built (on purpose)
- No LEFT/RIGHT per camera: one side per gate device.

## Not verified
- No call to a real controller yet. The controller answers 409 for every call today (S3 fault, `pad_occupied`). Tests use fakes.
- Time from backend answer to controller call on a Jetson.
