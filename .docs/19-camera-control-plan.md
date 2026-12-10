# Camera control from the hub: plan

Status: plan, nothing built yet. Replaces the `anpr-camera` command line as the main way to change camera settings. The command line stays as a support tool.

## Goal

Change the picture settings of each gate camera from the hub, see which settings every capture was taken with, and reuse a setting set on other cameras.

## Rules the user set

1. The camera password is never asked for. The gate already has it in the camera's RTSP address (`source`, `rtsp://user:password@host:554/...`). The camera control login is taken from there. The hub never sees it.
2. Reset to default.
3. Change individual values.
4. Every camera has settings versions. Every capture shows the version of the camera that took it.
5. A version can be applied to another camera ("wb02-left v2 onto wb01-left").
6. A save is applied at once. An error shows on the hub.

## Facts this plan rests on

- The hub cannot reach the cameras (172.19.22.x). Only the gate can. So the hub holds the wanted state and the gate carries it out.
- The gate talks to the hub every heartbeat (about a minute). That is too slow for "applies when I save", so there is a second, short poll (below).
- The camera takes the whole settings object back on a write; a part is refused. `camera_settings.py` already handles this, reads back after a write, and saves the old object.
- Tested on one real camera: exposure mode, shutter, gain, 2D/3D noise, sharpness, main-stream bitrate (read; the exposure write too). Not tested: IR level, the camera's own "reset image parameters", the clock.
- Two weighbridges, four cameras, all showing factory values today. Confirmed Uniview IPC2324LB-ADEZK-H (firmware DIPC-B1230.8.78.250923) on 172.19.22.16 and .17; .2 answered through the tunnel; .5 and .2 not yet checked from a gate. One Uniview driver is enough for now.
- Found 10 Dec from the camera's page and the probe: Exposure Mode is Custom (LAPI mode 1) with a shutter range 1/100000 to 1/30 and gain range 0 to 100, so the fixed shutter and gain are probably ignored; the hub now sets `shutter_slowest` (MaxShutter), `gain_max` (MaxGain) and `day_night` (DayNight.Mode: 0 automatic, 1 day, 2 night, 3 input boolean not set by the tool) from gate 1.5.0. Smart Illumination was Off and Defog On on wb2-left; the IR path is `/LAPI/V1.0/Channels/0/Image/LampCtrl` (to be probed, not written yet). WDR is greyed out in Custom mode.
- The camera is a 4 MP general bullet camera, not a plate camera: 2688x1520, manual shutter 1 s to 1/100000 s, 120 dB WDR, motorized 2.8 to 12 mm lens with auto-focus, smart IR to about 50 m, H.265, bitrate to 16 Mbps. Weak points: small 1/3" sensor (noise at night), fixed iris, no plate mode.
- The poor night pictures come from factory settings (automatic exposure, shutter 1/100, gain 0, center-weighted metering, bitrate 4352), not from the hardware. The settings below are what the hub must be able to change to fix that.

## Where the camera login comes from

- `config.json` camera `source` is an RTSP URL with `user:password@host`. The gate takes user, password and host from it. The control address is `http://<host>` (port 80).
- An optional `control_url` field per camera (no secret in it) for a camera whose web port differs. Not asked by the installer unless needed.
- Passwords with special characters: parse the URL with the standard library (it splits on the last `@`). Add a test with `lsjss@123`.
- A camera of kind `video` or `directory` (bench) has no control: the hub shows "no control for this source".
- The `anpr-camera` command: `--camera <camera id>` reads the login from `config.json`, so no password prompt. `--camera <ip>` keeps asking, only for a camera that is not in the config.
- The login is never logged, never in an error text, never in a heartbeat or report. A test checks the report text for the password.

## What a "version" is

- A version is a full, frozen set of the settings this tool manages, for one camera. Whole sets, not edits, so any version can be put back or copied exactly.
- Numbers go 1, 2, 3 per camera. The number is shown as `v3`. (The user wrote `v 0.0.2`; see the open questions.)
- **v0 is "as found"**: when a gate first meets a camera, it reads the camera and reports it. That is the baseline and the meaning of "reset to default" (see Reset).
- Each save creates the next version with a short note, who saved it, when, and "copied from wb02-left v2" if it was a copy.
- A version has a state: `pending`, `applied`, `failed`. A failed version stays in the history with its error, so nothing is lost.
- The camera's **active version** is the last `applied` one that the gate has confirmed on the camera.
- Editing starts from the active version. A save sends `base_version`; if another person saved in the meantime the hub answers 409 "this camera changed to v4 while you were editing" and shows the difference.

## The settings in scope

| Group | Setting | Notes |
|---|---|---|
| Exposure | mode (automatic / manual), shutter, gain | manual only with a shutter |
| Image | 2D noise, 3D noise, sharpness | 0 to 255 |
| Stream | main-stream bitrate | storage warning |
| Light | IR level (`LampCtrl`, manual level or smart), WDR on/off and level | needs a read-only probe on a real camera first |
| Metering | metering mode (center-weighted, spot, ...), exposure compensation | needs the probe |
| Lens | zoom and focus of the motorized lens | later release, see ANPR below |

Only whitelisted settings can be sent. No reboot, firmware, network, user or time changes.

## ANPR: what the settings are for

The aim is a plate that reads at night and by day. The hub does not tune itself; it makes the right tries easy and measures them.

### What matters, in order
1. **Plate width in pixels** where the truck stops. About 130 px or more reads; under about 100 px no setting rescues it, and the fix is zoom or mounting. The hub shows this per camera (see Plate size below), so the first question is answered with data.
2. **Night exposure:** manual exposure, short shutter (1/250 to 1/500), gain capped, so headlights do not bloom and the plate is not smeared.
3. **Noise vs detail:** 3D noise about 80, 2D about 100, sharpness left near default, so the small sensor's noise does not eat the characters.
4. **Bitrate:** main stream 6144 to 8192 Kbps. The gate must read the main stream (2688x1520); the sub stream is 720x576 and useless for plates. Higher bitrate roughly doubles recording storage in the backend bucket; the editor warns about it.
5. **IR and WDR:** IR level capped so a near plate does not white out; WDR as the probe shows it behaves. These come after the probe.

### Presets (starting points, saved as normal versions)
- Presets are **templates in the editor**, not a separate feature. Choosing one fills the form; the user still reviews and saves, and the save is a normal version with a note ("from preset Night plate").
- **Day plate:** automatic exposure, shutter limit short if the camera offers a maximum, noise at default, bitrate 6144.
- **Night plate:** manual exposure, shutter 1/250, gain 40, 2D noise 100, 3D noise 80, bitrate 8192 (IR and WDR added after the probe).
- Preset values live in one place in `anpr-core` with tests for the ranges. They are first guesses; the hub is how we correct them.
- With the schedule: Day plate from sunrise plus 30, Night plate from sunset minus 30. This is the suggested first schedule, offered as one button on an empty schedule, never applied without a save.

### Plate size (so the choice is not a guess)
- The gate already detects the plate box. The hub shows, per camera and per settings version, the median plate width in pixels of captures where a plate was found, in the Performance tab and the camera page header: "Plate width: 142 px (median, 31 captures)".
- A warning row when the median is under 100 px: "Plates are small. Zoom in or move the camera; settings will not fix this."
- It needs `plate_width_px` on the event (a small field next to `settings_version`; old events have none).

### Zoom and focus
- The lens is motorized, so zoom could be set from the hub, which saves climbing the pole. It is a physical move, risky to automate, and untested. **Not in the first release.** When added: step buttons (zoom in/out a little), a live frame next to them, and the same version, read-back and revert rules. Until then, set zoom on site and note it.

### How we find out what works (the trial)
1. Pick one gate with a twin (two cameras on one weighbridge see the same truck).
2. Save Night plate on one camera only, leave the twin on its old version. Same trucks, same time, so the comparison is fair.
3. The Performance tab compares read rate and plate width by settings version per camera. After a few nights, keep what wins, copy it to the other cameras, and write the result in the version note.
4. The reset to v0 button is the way back at any step.

## How a change travels (apply at save)

1. The user saves on the hub. The hub validates (ranges, mode and shutter together), makes version N in state `pending`, and answers at once with that version. The page shows "Applying to wb02-left...".
2. The gate asks the hub for work with a **long poll**: `GET /api/edge/camera-work` that waits up to 25 seconds and returns early when work exists. Result: the gate hears about a save in about a second, with one idle request per 25 seconds per gate.
3. The gate takes the whole current object, edits the named fields, writes it, reads it back, compares. Old object saved locally first (as `anpr-camera` does).
4. The gate reports: `POST /api/edge/camera-report {camera, version, ok, error, values}`. The hub marks the version `applied` or `failed`.
5. If the read-back differs or the write fails, the gate puts the old object back by itself and reports `failed` with the reason and "kept v3".
6. If the gate does not answer within 60 seconds the hub marks the version `failed: the gate did not answer`. A late result for a version that has already timed out is ignored, and the gate undoes it (the work item carries an expiry time; a gate does not start work that has expired).
7. The page polls the version (every 1 second for 60 seconds) and shows: Applying, then Applied (green, with the time) or Failed (red, with the reason and what is still active).

Only one pending version per camera. A second save while one is pending gets 409.

## Reset to default

- Meaning: put the camera back to **v0, as found**. It is a normal save of a copy of v0, so it becomes a new version (for example v7 "reset to v0") and shows in the history.
- Optional second button, later: "Factory image reset" using the camera's `ImageParamReset`. It resets everything the camera considers picture settings, which may be more than the tool manages. It needs a real-camera test and a clear warning. Not in the first release.

## Drift

Someone can change a camera in its own web page. The gate reads each controllable camera every 5 minutes and compares with the active version.
- Same: nothing.
- Different: the camera shows **Changed outside the hub** (amber) with the differing values. The user can "Apply v3 again" or "Save what the camera has now as a new version".
- Captures taken while drifted carry no version (they show `?`), because their settings are not known.
- An unreachable camera shows "Camera not reachable" with the last error. Version changes are blocked until it answers.

## Data model (hub, same repository pattern as devices)

`CameraSettingsVersion`
- `device_id`, `camera_id`, `version` (int), `values` (the managed settings), `note`, `created_by`, `created_at`
- `copied_from` (device, camera, version) or none
- `state` (pending / applied / failed), `error`, `applied_at`, `expires_at`

`CameraState` (reported by the gate)
- `device_id`, `camera_id`, `active_version`, `last_read_values`, `last_read_at`, `reachable`, `last_error`, `drift` (list of differing settings), `controllable`

Events get one new field, `settings_version` (int or none), stamped by the gate from its confirmed active version for that camera, only when not drifted. Old events have none.

Heartbeat gains `camera_control: {camera: {active_version, drift, reachable}}` (small). The gate's software version tells the hub whether it can do this (1.1.0 or later). Older gates show "Update the gate software to change camera settings" and the controls are off.

## Hub API

Admin (browser):
- `GET /api/edge/cameras`: every camera with gate, active version, status, last change.
- `GET /api/edge/devices/<id>/cameras/<camera>/settings`: state, active values, ranges, version list.
- `POST .../settings`: `{values, note, base_version}` returns the new pending version (202).
- `POST .../settings/reset`: new version from v0.
- `POST .../settings/copy`: `{from_device, from_camera, from_version, note}` onto this camera. For many targets the browser calls it once per target and shows each result.
- `GET .../settings/versions/<n>`: state, for polling.

Gate:
- `GET /api/edge/camera-work` (long poll), `POST /api/edge/camera-report`.

All query and path parameters work on every page, as the project rule says.

## UI and UX

### Where
- New top-level **Cameras** page, `/cameras`: one table with a row per camera.
- Camera page `/cameras/:device/:camera`, tabs by query `?tab=settings|versions|history&version=3`.
- Gate detail Settings tab links to its cameras. The capture list, capture page, Performance tab and watch page link to the camera and version.

### Cameras table
Columns: Gate, Camera, Active version, Status (Applied / Applying / Failed / Changed outside the hub / Not reachable / No control), Last change (who, when), Needs a look. Filters in the URL: `?gate=`, `?status=`, `?q=`. Row click opens the camera page.

### Camera page, Settings tab
- Header: camera id, gate, status badge, "Active: v3, applied 2 hours ago by X".
- A form in three groups (Exposure, Image, Stream). Each field: label, current value from the active version, the allowed range, a plain hint ("Shorter shutter freezes a moving truck but makes the picture darker"). A changed field is marked and shows `was 100`.
- The bottom bar: **Save and apply**, **Discard changes**, **Reset to v0**. Save is off until something changed.
- Clicking Save opens a short summary table: setting, from, to, and "This changes a live gate now". A manual exposure change in the day asks for a second confirm.
- After Save, a status line under the bar: Applying... then Applied v4, or Failed with the reason. On failure the form keeps the user's values so they can fix and retry, and says "Still v3 on the camera".
- No cards: the groups are tables with label, value, range and hint columns.

### Versions tab
Table: Version, When, By, Note, Settings that changed from the previous version, State, Captures taken (count), Right rate (the existing accuracy measure), and row actions:
- **Apply again** (put this version back on this camera)
- **Copy to other cameras** opens a table of cameras with checkboxes, each row showing what would change on that camera. One Apply button. Results show per target, and a failure on one does not stop the others.
- **Compare** two versions (pick two rows: a side-by-side difference table).
The active version is marked. A drifted camera has a banner row.

### Captures
- Capture list: a **Cam** column with `v3`, filter `?settings=3`, and sort/group by version in the stats. `?` for unknown.
- Capture page: "Camera settings: v3 (shutter 1/250, gain 40, ...)" linking to that version.
- Performance tab: a per-camera table by settings version (captures, read rate, wrong-by-cause when that field exists). This is what shows whether a change helped.

### Words
Plain and short. Errors say what happened and what is still true: "The camera refused the login. Nothing changed. v3 is still active." No success banners beyond one green line.

## Schedules (in the first release)

A camera can follow a daily schedule, for example "v1 from 06:00, v3 from 18:00".
- A schedule is a short list of rows. Each row starts at a **clock time** (HH:MM), at **sunrise** or at **sunset**, with an optional offset in minutes (for example "sunset minus 30"), and applies one of that camera's own versions. Each day the gate works out today's start time of every row, sorts them, and the row with the latest start time that has passed applies. The last row carries over midnight. A row whose sun time does not exist that day (polar regions) is skipped.
- The **site settings** of a gate are a time zone, a latitude and a longitude, set once per gate in its Settings tab (Sohar: Asia/Muscat, about 24.35 N, 56.71 E). A schedule never uses the browser's zone. Sun times are worked out from the location and the zone, on the gate and on the hub with the same function, so the hub preview matches what the gate does.
- Without a time zone the schedule tab says "Set this gate's time zone first". Sun rows also need the location. Clock rows need only the zone.
- The gate holds the schedule and applies each change itself, so it keeps working when the hub or the link is down. The hub sends the schedule down with the other work, and the gate reports each change it makes (applied or failed) through the same report as a manual save.
- A scheduled change is not a new version. It re-applies an existing one. The history shows it as "Scheduled: v3" with the time.
- A manual save or Apply again still takes effect at once. It holds until the next schedule row, and the camera page says so: "Schedule on. Next: v1 at 06:00." There is a **Pause schedule** switch for work that needs a setting to stay.
- A scheduled change that fails (camera unreachable) is retried every minute for 10 minutes, then shown as failed with the reason and flagged on the Cameras table. The previous version stays active.
- A version used in a schedule can't be deleted (versions are never deleted anyway). Copying a version to another camera can copy its schedule rows too, as a separate checkbox.
- Safety: one schedule change per camera at a time, the same ranges and read-back checks, and no change while a manual save is pending.

Site settings UI (gate Settings tab, a table): Time zone (a searchable list of IANA names, validated on save), Latitude, Longitude, and a read-only line "Today: sunrise 06:12, sunset 17:41 (Asia/Muscat), gate time now 14:03". Saving with a bad zone or location shows the reason next to the field. The video player's clock zone can later default from this zone (today wb01 is assumed +5:30 and the camera's own zone is +4).

UI: a **Schedule** tab on the camera page. A table with Start (a choice of Clock time, Sunrise or Sunset, then the time or the offset in minutes, and a "Today at" column that shows the resolved time), Version (a dropdown of that camera's versions, showing the key values), and a remove button. Below it the site zone, the current row, the next change and a Pause switch. Save applies the schedule at once: the gate switches to the row that is due now. The Cameras table gets a Schedule column (On, Paused, none, with the next change).

Data: `CameraSchedule {device_id, camera_id, rows: [{at: clock|sunrise|sunset, time (for clock), offset_minutes, version}], paused, saved_at}` and `site {timezone, latitude, longitude}` on the device (stored like the `video` settings). The gate reports `schedule_row` in its heartbeat so the hub can show what it is following.

Build order: after step 3 (manual versions) and before step 4, as step 3b.

## Safety

- Whitelist and range checks on the hub and again on the gate (same model, one definition in `anpr-core`).
- The gate refuses work that has expired, is for a camera it does not control, or has a version lower than one it already applied.
- Auto-revert on a failed read-back.
- Rate limit: at most one change per camera every 10 seconds.
- Audit: every version records who and when. The hub's existing admin login identifies the person (see open questions).
- The camera password never leaves the gate. The hub only stores settings values.

## Gate-side build

- Move the reading and writing out of the command line into a library (`camera_settings.py` already is one). Add `CameraController` in `apps/edge`: long-polls for work, applies, reports, reads every 5 minutes, records v0 on first sight.
- It runs in its own thread, never touches the RTSP reader, and one slow camera does not block the others.
- The login comes from the camera config. The command line `anpr-camera` reuses the same controller.
- The pipeline asks the controller for each camera's confirmed version when it builds an event.
- New gate release 1.1.0 (the installer, `__version__`, a tag).

## Testing

- Unit: version rules, copy, reset, base-version conflict, expiry, drift detection, the password parser (special characters), report text never holds the password.
- Contract: work, report and heartbeat shapes; the TypeScript types are generated.
- Integration: hub and a gate controller with a fake camera: save, apply, fail, revert, timeout, reconnect.
- Web: tables, form change marks, diff dialog, status polling, copy dialog, URL params.
- Manual smoke, at night, on one real camera: save shutter, see it apply, see the next captures show the new version, copy to another camera, reset to v0.

## Build order

0. **Site settings first** (time zone, latitude, longitude, sun times in `anpr-core`, hub field and the Settings tab table). It stands alone and the schedules need it.
0b. **Read-only probe** on a real camera at a gate: read IR (`LampCtrl`), WDR, metering and exposure compensation paths and values with `anpr-camera`/curl, no writes. It decides which of those settings go in the first release. No code lands without the real response.
1. Core models and hub (versions, state, API, long poll), with tests. Include the ANPR presets and ranges.
2. Gate controller and the heartbeat/event stamping, with fake-camera tests. Release 1.1.0.
3. Cameras page and camera page (settings, versions, copy, reset).
3b. Schedules (gate and hub, then the Schedule tab).
4. Capture list, capture page and Performance tab show the version.
4b. `plate_width_px` on events, and the plate width columns and warning.
5. Real-camera smoke test, then the trial above on one gate (night, one camera, twin as control), then the other cameras one at a time.

Each step is a gated push with its own tests and a lessons entry for any bug.

## Open questions

Decided by the user:
1. Plain `v1, v2, v3` per camera; v0 is "as found".
2. No users yet: "by" shows the admin only. Add users later.
3. Twin cameras are suggested (ticked) in the copy dialog, never copied automatically.
4. Schedules are in the first release, with clock times, sunrise and sunset (with an offset).
5. Reset to default is "back to v0, as found"; a factory image reset button comes later.
6. Old captures stay without a version.
7. Each gate has a time zone and a location setting.

Still open: nothing.


## Built differently from the plan
- The gate polls every 5 seconds (plain poll, no long poll). A save reaches the camera in about 5 seconds; there is one small request per 5 seconds per gate. A long poll can be added later if the load matters.
- Settings versions, schedules (clock, sunrise, sunset with offset, pause, 60 s retries for 10 minutes), the Cameras and camera pages, the version on every capture, `plate_width_px` and the Performance by-version table are built (gate software 1.2.0).
- `anpr-camera probe --from-config` reads the cameras of a gate with the logins already in its configuration (no password typed). It is read-only and prints the raw IR, light mode, scene, white balance and defog answers, to decide whether those settings join the tool.

## IR lamp and defog (read on wb1-right, 10 Dec; not written yet)

- `GET /LAPI/V1.0/Channels/0/Image/LampCtrl` (no trailing slash) returns `Enabled` 1, `Type` 2, `Mode` 0, `NearLevel`, `MiddleLevel`, `FarLevel`, `SuperFarLevel` all 0, `LaserAngle` 50. With a trailing slash it answers "Common Error". The LAPI guide says the levels count only in the manual control modes. `Mode` 0 is probably "Global Mode" (the camera page lists Global, Overexposure Restrain, Road, Park, Custom Level, Custom Level Always On); the other numbers are not known yet.
- `GET /LAPI/V1.0/Channels/0/Image/Illumination` returns `{"Value": 40}`: the scene brightness, read only. Could be logged with each capture.
- `GET /LAPI/V1.0/Channel/0/Image/Defog` (and `Channels/0`) returns `Mode` 0, `Level` 5. The Uniview SDK documents defog mode as 0 On, 1 Off; the camera page offers Automatic, On, Off. Levels 6 to 9 are optical defog (black and white in fog), so 5 is the top of the normal range.
- wb1-right already has Day/Night Mode 0 (automatic). wb2-left showed Day on its page.
- To decode the numbers, set the option on the camera page, then run `anpr-camera probe --from-config --path <path>`, one option at a time.

