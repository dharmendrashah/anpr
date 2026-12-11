# Device agent: self-update, health and remote commands

Status: plan, 11 Dec 2026. Owner decisions are in section 6. Build status is in section 5. It reuses what exists: the device login, the heartbeat, the work queue the camera control already uses, and the installer.

## 0. Why, and what stays the same

Today a new gate software version means someone logs in to each gate and re-runs the installer. The aim: install one small service on each gate once, then do updates, health checks and support from the hub.

Rules that do not change:
- Nothing reaches a gate without the owner's yes (section 3: publishing a version does not move any gate by itself).
- The model updater inside the container stays as it is. The agent changes the gate SOFTWARE (the image). Models still come from releases.
- The gate keeps working if the hub or the agent is down. The agent is outside the container, so a crash in one never stops the other.

## 1. Shape

```
 hub (Cloud Run)  <--- HTTPS, outbound only, device token --- anpr-agent (systemd, on the host)
                                                                 |-- docker compose (the gate container)
                                                                 |-- host readings (RAM, disk, GPU, network)
                                                                 `-- allowlisted commands
```

- **Runs on the host, as a systemd service** (`Restart=always`, starts at boot). A container cannot safely update or restart itself, and it cannot read the host's network, disk and GPU without broad privileges.
- **Python 3, standard library only, shipped as one `.pyz` file.** No pip on the Jetson. The hub serves it like `install-edge.sh`. The installer fetches it and checks its SHA-256.
- **Only outbound calls.** The gates sit behind a plant network; nothing connects in. The agent polls the hub: every 30 s normally, every 2 s while someone has the console open (the hub says which in its answer). No websockets, so it works on the current Cloud Run function.
- **Same login as the gate** (`/opt/anpr-edge/edge.env`). Agent calls live under `/api/agent/` and are checked as the device.
- **Own repo folder:** `apps/agent` (stdlib only, strict types, tests). Small interfaces for what it touches (`Docker`, `Shell`, `HostReader`, `Hub`, `Clock`), so the logic is tested with fakes and nothing needs a gate.

## 2. Health and system information

Reported every 30 s (and kept every 5 min for 7 days, for the trend lines):

| Group | What |
|---|---|
| System | hostname, OS and kernel, Jetson model and power mode, uptime, last boot, reboot needed, clock sync state and offset |
| Network | each interface with its IPs and MAC, link up or down, default gateway, DNS, public address as the hub sees it (from the request, no extra call), round trip to the hub, the camera, the backend |
| Memory and disk | RAM and swap used and total, disk used and free for `/` and the gate's data folder (spool, models) |
| GPU and CPU | GPU load, GPU and CPU temperature, CPU load, throttling flag (Jetson: sysfs and `tegrastats`) |
| Software | agent version, gate image tag, container state, restarts in the last hour, started at |
| From the gate (already sent) | camera status, queue depth, models, release version, last read |

**Health status** is worked out on the hub, so thresholds change without touching the gates: green, amber, red, with the reasons listed.
- Red: no agent report for 3 min, the gate container is down, no heartbeat from the gate for 3 min, clock off by more than 30 s (event times matter), disk over 95%, a camera not ok.
- Amber: disk over 85%, temperature over 80 C, throttling, memory over 90%, spool queue over 100, container restarted 3 times in an hour, update failed.
- The Gates page shows one status per gate with the reason, and a Device page shows everything above as a table (tables, not cards).

## 3. Software updates

**Data on the hub** (new, small):
- Software versions the owner has published (a list, each with the git tag and a note). A version is added by a person on the Gates page, not by a tag push.
- On each device: `target_software` (a version, or none), and `follow_stable` (off by default). The hub keeps one `stable` version.
- The owner's press does one of: set a device's target; set stable and tick gates to follow it. Nothing moves otherwise.

**What the agent does** (a small state machine; each step is saved to disk so a power cut in the middle resumes or rolls back):
1. Sees `target != running` and the gate is quiet (no pass in the last 5 min, from the heartbeat) and inside the allowed hours the hub sends (default any time; set per gate).
2. Pulls `ghcr.io/dharmendrashah/anpr-edge:<target>` (the agent builds the name itself from the version; the hub never sends an image name). Registry login comes from the gate's own saved answers.
3. Dry run: the new image with `--check` against the live config. Fails here: stop, nothing changed, report.
4. Remember the current tag as `previous`. Change one line (`ANPR_IMAGE` in `/opt/anpr-edge/.env`), `docker compose up -d`.
5. **Verify**, for up to 3 min, asking the hub (so the whole path gate to hub is tested, not only that the container started): the gate reports the new version, a fresh heartbeat after the restart, models loaded, every camera ok, queue not growing, no restart loop.
6. Pass: report done, keep `previous` for rollback, remove older images. Fail: switch back to `previous`, run the same verification, report `rolled_back` with the reason. The gate is never left on a version that did not verify.
7. A failed target is not retried until the owner changes it.

A hub that is down or an image that cannot be pulled changes nothing.

**Needed in the installer** (once, then the agent owns it): `compose.yml` reads the image from `${ANPR_IMAGE}`, and the installer writes the agent, its service file, and `/etc/anpr-agent/`. Existing gates need the installer re-run one time. A version that needs a different compose file (new volume, new env) is marked `needs_reinstall` and the agent refuses it instead of guessing.

**The agent updates itself the same way:** the hub advertises the agent version and its SHA-256; the agent downloads, checks, self-tests, swaps the file, exits so systemd restarts it, and the old file is restored if the new one does not report within 2 min.

## 4. Commands from the hub, and the web console

**Commands are a queue**, like the camera work: the hub stores a command for a device, the agent picks it up on its next poll, runs it, and posts the output. A command has an id, who asked, the device, a kind, arguments, status (queued, running, done, failed, expired, cancelled), exit code, output (cut at 64 KB), times. It expires after 10 min if not picked up. The agent saves the ids it has run, so a command never runs twice. That table is also the audit log.

**Three levels, each stricter than the next one up:**

1. **Typed actions (on from the start).** Each is a fixed command on the gate with checked arguments, not text from the hub: restart the gate, restart the agent, reboot, update to version, roll back, show logs (last N lines, which service), show containers, run a health check now, take a diagnostics bundle, show the camera test picture, show disk, show network. Safe to let any signed-in person with the hub token use.
2. **Read-only shell commands (on from the start).** A fixed list the agent allows (`df`, `free`, `ip addr`, `uptime`, `nvidia-smi` or `tegrastats` once, `journalctl` for our units, `docker ps`, `ping` and `curl` to named targets). No pipes, no redirects, no shell expansion: run as an argument list.
3. **Free shell (off by default).** The owner turns it on for one gate for a set time (default 30 min, at most 2 h) by pressing "Allow shell" and typing the gate name. It turns itself off. Every command is saved. Known secrets are masked in the output. A reboot or an update cannot be started from it (use the typed action).

**The web TUI.** On the Device page, a Console tab: a command box with a picker for levels 1 and 2 (and a free line when level 3 is armed), history as a table with the output opening in a popup (every popup openable by URL, as the rest of the hub). Output arrives within about 2 s while the tab is open. This is a command console, not a full terminal: no full-screen programs (vim, top). If you want a real terminal, see decision 2.

**Safety:**
- The allowlist lives in the agent, not the hub, so a hub mistake cannot add a command.
- One command at a time per gate, each with a time limit.
- Commands can be signed with a key kept in Secret Manager and checked by the agent (public key written at install), so a stolen database write cannot run anything. Recommended from the start for level 3 and for update targets; see decision 3.
- The shared hub token is the weak point: whoever has it can use levels 1 and 2 on every gate. Rotating it is already on the list; sign-in with Google is the planned fix and should land before level 3 is used.

## 5. Build order

| Step | What | Done when |
|---|---|---|
| A | Hub: device agent report, health rules, Device page (read-only) | health shows from a fake agent; tests for each rule. BUILT 11 Dec: `anpr_core/agent.py`, `anpr_hub/agent_api.py` (`POST /api/agent/report`, `GET /api/agent/health`, `GET /api/agent/devices/<id>`), Health column on Gates, Device tab on a gate. Only the latest report is kept; the 5-minute history for trend lines is not built yet. |
| B | Agent core: host readers, reporter, state file, systemd unit, installer step | a bench machine shows in the hub and survives reboot. CODE BUILT 11 Dec: `apps/agent` (standard library only, Python 3.10+), `tools/build_agent.py` makes `anpr-agent.pyz` plus its SHA-256, the deploy script puts both in the hub's static files, and the installer downloads, checks the hash and installs the systemd service after the gate has started (any failure there only warns). The compose `${ANPR_IMAGE}` change moves to step C. NOT YET PROVED: a real gate or bench machine (register it, run the installer, reboot it); the Jetson-only readings (GPU load paths, power mode); `throttled` is not read yet. Run `python3 anpr-agent.pyz --print --install-dir /opt/anpr-edge` on a gate to see exactly what it would send. |
| C | Update state machine with fakes, then real Docker on the bench; the pass, the fail and the rollback each tested for real by shipping a deliberately broken image tag | all three paths shown on the bench. BUILT AND BENCH-TESTED 11 Dec. Hub: `/api/software` (publish a version, mark stable, per-gate target or follow-stable; the ack to an agent report carries the order, a `quiet` flag from the last 5 minutes of events, and the hub's own view of the gate). Web: Software page. Agent: pull, quiet wait, `--check` of the new image, save the phase, change `ANPR_IMAGE` in `.env`, `up -d`, watch up to 4 minutes through the hub (version, models, cameras that were ok, queue, container stays on one start for 3 checks), else put the old image back and confirm it. A failed or rolled-back version is not retried until the owner asks for another. Installer: compose names `${ANPR_IMAGE}`, a re-run keeps the version the agent moved to; existing gates need one re-run. Bench (`tools/bench_agent_update.py`, real Docker, local registry, stand-in gate images): good version done; crashing version rolled back; version refusing its check never switched; missing tag failed with no change; version loading no models rolled back; agent killed with -9 while verifying finished the job on restart. It found one bug (L55). DEFERRED: allowed hours (the quiet rule covers safety). NOT PROVED: a Jetson, the NVIDIA runtime, real ghcr pulls on a gate, the real edge `--check`. The bench lowers the watch window to 60 s and swaps the image repository. |
| D | Commands: queue on the hub, typed actions and the read-only list, Console tab | each action tested with fakes; a real run on the bench. BUILT 11 Dec, not on a gate yet. Hub: `device_commands` queue (one open command per gate; a waiting one expires after 10 min; a running one with no answer fails after 5 min; the row is the audit log), `/api/edge/devices/<id>/commands` (queue, list, show, cancel), `/api/agent/commands/<id>/result`. The agent's report answer carries the next command and asks for a 2 s poll while the Console page is open (the page's list request stamps `console_seen_at`) or a command is open or has just finished. Agent: actions `report`, `restart_gate`, `clean_images`, `reboot` (`shutdown -r +1` so the answer can be sent); `restart_gate` and `clean_images` refuse while an image update is under way. Read-only lines are matched word by word against a short list (`commands.ALLOWED`), never given to a shell: `df -h`, `free -m`, `uptime`, `docker ps`, `docker images`, `docker logs --tail N <name>`, `journalctl -u anpr-agent -n N`, `nvidia-smi` and a few more. Console tab at `/gates/<id>/console`: picker, history table, output popup at `?open=<id>`. Level 3 (free shell) is step F. The agent on a gate only gets the new code when the installer is re-run, until step E. |
| E | Agent self-update | a bad agent build rolls back on the bench. BUILT AND BENCH-TESTED 11 Dec as agent 0.2.0. It is a console action `update_agent`, so the owner presses it per gate; nothing follows the hub by itself. The agent fetches `/anpr-agent.pyz` and its `.sha256` from the hub, checks the hash (same hash: "already up to date"), writes `<file>.new`, runs it with `--version` and a new `--check` (reads the machine once, sends nothing), keeps the old file as `.previous`, writes `agent-swap.json`, swaps the file and exits so systemd starts the new one. The first report the hub accepts confirms it and removes `.previous`. If the new agent starts more than 3 times without reaching the hub, or does not reach it within 2 minutes, the old file is put back and the hub shows an amber "an agent update was undone". Refused while an image update is under way. Bench (`tools/bench_agent_selfupdate.py`, real `.pyz` builds, a restart loop standing in for systemd): good swap; a build failing `--check` refused with nothing changed; a build crashing on every start undone after 4 starts; a build that cannot reach the hub undone after 2 minutes. NOT PROVED: systemd on a gate. Gates on agent 0.1.0 have no command support, so they need the installer re-run once. |
| F | Signed commands, free shell with the timed arm | BUILT 11 Dec as agent 0.3.0, SWITCHED OFF until the owner reviews it and runs `infra/gcp/setup_command_signing.sh` (needs `gcloud auth login`; it makes the key in Secret Manager, never prints it, and touches `infra/gcp/command-signing.enabled`, which `deploy_hub.sh` reads). Signing is RSA PKCS#1 v1.5 with SHA-256 so the agent checks it with the standard library only (`signature.py`, tested against `cryptography`). The signed text is `anpr-command-v1`, command id, gate, kind, text, deadline. The deadline is 10 minutes for a job, and for a shell line at most 10 minutes and never past the arming; it is compared with the hub's clock sent in each reply, not the gate's. The gate keeps the hub's public key as `command-key.pem` the first time the hub offers it (`GET /api/agent/command-key`) and never replaces it; to change the key, delete the file by hand. Once a key is kept, an unsigned command, one for another gate, a changed one or an expired one is refused. A gate with no key still takes the old unsigned jobs but never the shell. The free shell is a hub-side arming (`POST /api/edge/devices/<id>/shell`, the owner types the gate name, 30 minutes by default, 120 at most, 0 turns it off) plus a Console input. It runs the line with `/bin/sh -c` as the agent user (root on the gate), 60 s limit, output joined and secrets from `edge.env` and camera addresses replaced with `***`. Reboot, shutdown and image pull/up lines are refused with a pointer to the typed actions; this stops accidents, it is NOT a security boundary. Without a key the hub cannot arm the shell. NOT PROVED: a real hub with the secret, a real gate. |
| G | One gate (not the pilot gate, not the camera-test gate), then the others, owner presses each | |

Tests: fakes for every interface; contract tests that the agent's JSON equals the hub's models (one fixture file read by both); a crash test at each step of the update (kill after pull, after the compose change, during verify). The Jetson readings (sysfs, tegrastats) cannot be proved off the device, so step B reads them through one small class with sample files taken from a real gate, and the first real run is recorded in the status file.

Effort, honest guess: A and B 1 to 1.5 days, C 1 day (the part that must not fail), D 1 day, E half a day, F 1 day, with the bench test between each. About 5 days of work, so it runs beside, not before, the pilot on Mon 21. The first gate install should wait until the pilot gate is stable.

## 6. Decisions (owner answered 11 Dec)

All four recommendations were accepted: (1) per-gate choice with optional follow stable; (2) command console with levels 1 to 3, and NO real terminal will be built (use Tailscale SSH or Cloudflare Access if one is ever needed); (3) signed commands from step D; (4) keep the saved GitHub token on each gate. The shared hub token risk is accepted for now. The original questions follow.

1. **Update policy.** Recommended: hub publishes a version, the owner chooses per gate (or ticks "follow stable"), and the agent only updates when the gate is quiet. Alternative: every gate follows the newest version without a press. That breaks the "nothing reaches a gate without the owner's yes" rule, so it needs an explicit change.
2. **Console depth.** Recommended: command console with levels 1 to 3 as above. If you need a true terminal (vim, interactive tools), the sound way is a tunnel product (Tailscale SSH or Cloudflare Access) rather than building one on this hub. It is a separate, small decision.
3. **Signed commands.** Recommended yes, from step D. It costs about half a day and means the hub's data store alone cannot run code on a gate.
4. **Registry access.** Recommended: keep the saved GitHub token on each gate for now. Alternative: make the image public (no token on gates, but the image is readable by anyone).

## 7. Not in this plan

Changing models (the existing release flow), camera setting changes (the camera control), the 7-digit decoder, any new detection work.
