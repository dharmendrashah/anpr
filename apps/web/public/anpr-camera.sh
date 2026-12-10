#!/usr/bin/env bash
# anpr-camera: read and change the picture settings of this gate's cameras.
#
#   anpr-camera show  --camera 172.19.22.2 --camera 172.19.22.5
#   anpr-camera diff  --camera 172.19.22.2 --profile night.json
#   anpr-camera apply --camera 172.19.22.2 --profile night.json --only shutter
#   anpr-camera probe --from-config      (read-only, every camera of this gate, no password needed)
#   anpr-camera undo  --camera 172.19.22.2 --file /camera-undo/<saved file>.json
#
# It runs the tool that is inside the gate software image, so it always matches the gate's version.
# The camera login comes from ANPR_CAMERA_USER (default admin) and ANPR_CAMERA_PASSWORD; if the
# password is not set it is asked for and never shown. A profile file is read from the folder you
# run this in. The old values of every change are saved in /var/lib/anpr-edge/camera-undo.
#
# Install on a gate (done by install-edge.sh too):
#   sudo curl -fsSL <hub address>/anpr-camera.sh -o /usr/local/bin/anpr-camera && sudo chmod 755 /usr/local/bin/anpr-camera
set -euo pipefail

INSTALL_DIR="${ANPR_INSTALL_DIR:-/opt/anpr-edge}"
STATE_DIR="${ANPR_STATE_DIR:-/var/lib/anpr-edge}"
COMPOSE="$INSTALL_DIR/compose.yml"
UNDO_DIR="$STATE_DIR/camera-undo"

fail() { printf 'anpr-camera: %s\n' "$*" >&2; exit 1; }

command -v docker >/dev/null 2>&1 || fail "Docker is not installed on this machine"
[ -f "$COMPOSE" ] || fail "no gate installed in $INSTALL_DIR (run the installer first)"
[ "$#" -gt 0 ] || set -- --help

export ANPR_CAMERA_USER="${ANPR_CAMERA_USER:-admin}"
case " $* " in *" --from-config "*) ANPR_CAMERA_PASSWORD="${ANPR_CAMERA_PASSWORD:-unused}" ;; esac
if [ -z "${ANPR_CAMERA_PASSWORD:-}" ]; then
  TTY="${ANPR_TTY:-/dev/tty}"
  [ -r "$TTY" ] || fail "set ANPR_CAMERA_PASSWORD (there is no terminal to ask on)"
  printf 'Camera password for %s: ' "$ANPR_CAMERA_USER" >&2
  IFS= read -r -s ANPR_CAMERA_PASSWORD <"$TTY" || true
  printf '\n' >&2
  [ -n "$ANPR_CAMERA_PASSWORD" ] || fail "no password given"
  export ANPR_CAMERA_PASSWORD
fi

mkdir -p "$UNDO_DIR"
chown 999:994 "$UNDO_DIR" 2>/dev/null || true

extra=()
case " $* " in *" --undo-dir "*) ;; *) extra=(--undo-dir /camera-undo) ;; esac

exec docker compose -f "$COMPOSE" run --rm -T --no-deps --entrypoint anpr-camera \
  -v "$PWD:/work:ro" -w /work -v "$UNDO_DIR:/camera-undo" \
  -e ANPR_CAMERA_USER -e ANPR_CAMERA_PASSWORD \
  edge "$@" ${extra[@]+"${extra[@]}"} </dev/null
