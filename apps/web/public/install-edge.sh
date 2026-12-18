#!/usr/bin/env bash
# Install the ANPR gate device on this machine. Run as root:
#
#   curl -fsSL https://<hub address>/install-edge.sh | sudo bash
#
# It asks a few questions, installs Docker if it is missing, logs in to the image registry, pulls
# the gate image and starts it. Run it again at any time to change a value or update the image:
# the earlier answers are offered as defaults. The AI models are NOT part of the image: the gate
# downloads the released ones from the hub by itself.
#
# What you need before you start
#   1. the device registered on the hub (Gates page, "Add a gate device"): its token is shown once
#   2. a GitHub user name and a token with the read:packages permission, to pull the private image
#   3. the camera's RTSP address
set -euo pipefail

# Stamped by the release process; a test keeps it equal to the software version.
DEFAULT_VERSION="1.16.0"
DEFAULT_HUB_URL="https://anpr-hub-fjpq6txaga-el.a.run.app"
IMAGE_REPO="ghcr.io/dharmendrashah/anpr-edge"

INSTALL_DIR="${ANPR_INSTALL_DIR:-/opt/anpr-edge}"
STATE_DIR="${ANPR_STATE_DIR:-/var/lib/anpr-edge}"
NONINTERACTIVE="${ANPR_NONINTERACTIVE:-0}" # 1: take every answer from ANPR_* variables, never ask

say() { printf '\n==> %s\n' "$*"; }
fail() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

if [ "${ANPR_SKIP_ROOT_CHECK:-0}" != 1 ] && [ "$(id -u)" -ne 0 ]; then
  fail "run this as root: curl -fsSL <hub>/install-edge.sh | sudo bash"
fi

# Prompts read from the terminal, not stdin, because the script itself arrives on stdin.
if [ "$NONINTERACTIVE" != 1 ]; then
  TTY="${ANPR_TTY:-/dev/tty}"
  if [ -r "$TTY" ]; then exec 3<"$TTY"; else fail "no terminal to ask questions on; see ANPR_NONINTERACTIVE in the guide"; fi
fi

# --- earlier answers become the defaults ------------------------------------------------------
CONFIG="$INSTALL_DIR/config.json"
ENVFILE="$INSTALL_DIR/edge.env"
PREV_ENV="$INSTALL_DIR/install.answers"
[ -f "$PREV_ENV" ] && . "$PREV_ENV"
# The agent may have moved the gate to another version since the answers were saved: the version
# in .env is the one that is running, so a re-run starts from it and never goes back.
IMAGE_ENV="$INSTALL_DIR/.env"
if [ -f "$IMAGE_ENV" ]; then
  running="$(sed -n "s|^ANPR_IMAGE=$IMAGE_REPO:\([0-9][0-9.]*\)\(-cpu\)\{0,1\}\$|\1|p" "$IMAGE_ENV")"
  running="${running%%$'\n'*}" # the first match only
  [ -n "$running" ] && IMAGE_VERSION="$running"
fi

# ask VAR "question" "default" [secret]: sets VAR. A value already in the environment wins in
# non-interactive mode; in interactive mode it is offered as the default.
ask() {
  local var="$1" question="$2" default="${3:-}" secret="${4:-}" current answer
  current="${!var:-$default}"
  if [ "$NONINTERACTIVE" = 1 ]; then
    [ -n "$current" ] || fail "$var is required (non-interactive mode)"
    printf -v "$var" '%s' "$current"; return
  fi
  while :; do
    if [ -n "$secret" ]; then
      if [ -n "$current" ]; then printf '%s [keep the saved one: press Enter]: ' "$question" >&2
      else printf '%s: ' "$question" >&2; fi
      IFS= read -r -s answer <&3 || true; printf '\n' >&2
    else
      if [ -n "$current" ]; then printf '%s [%s]: ' "$question" "$current" >&2
      else printf '%s: ' "$question" >&2; fi
      IFS= read -r answer <&3 || true
    fi
    answer="${answer//$'\r'/}" # a pasted line can end in a carriage return
    answer="${answer#"${answer%%[![:space:]]*}"}" # trim leading spaces
    answer="${answer%"${answer##*[![:space:]]}"}" # trim trailing spaces
    if [ -n "$secret" ]; then answer="${answer#[Bb]earer }"; fi # a pasted "Bearer <token>" header value
    answer="${answer:-$current}"
    if [ -n "$answer" ]; then printf -v "$var" '%s' "$answer"; return; fi
    echo "  This is needed." >&2
  done
}

# ask_id VAR "question" "default": like ask, but the answer must be usable as an id.
ask_id() {
  local var="$1" shown_default="${3:-}"
  while :; do
    ask "$var" "$2" "$shown_default"
    if [[ "${!var}" =~ ^[A-Za-z0-9_-]{1,64}$ ]]; then return; fi
    [ "$NONINTERACTIVE" = 1 ] && fail "$var must use only letters, numbers, - and _ (no spaces), up to 64 characters"
    echo "  Use only letters, numbers, - and _ (no spaces), up to 64 characters." >&2
    printf -v "$var" ''
    shown_default=""
  done
}

ask_yes_no() { # VAR "question" default(y/n)
  local var="$1" question="$2" default="$3" answer
  if [ "$NONINTERACTIVE" = 1 ]; then
    answer="${!var:-$default}"
  else
    printf '%s [%s]: ' "$question" "$default" >&2
    IFS= read -r answer <&3 || true
    answer="${answer:-$default}"
  fi
  case "$answer" in y | Y | yes | 1) printf -v "$var" y ;; *) printf -v "$var" n ;; esac
}

# --- the machine ------------------------------------------------------------------------------
ARCH="$(uname -m)"
case "$ARCH" in
  aarch64 | arm64) TAG_SUFFIX="";    PLATFORM_NOTE="Jetson (arm64, GPU)" ;;
  x86_64 | amd64)  TAG_SUFFIX="-cpu"; PLATFORM_NOTE="x86-64 computer (CPU only: for the bench, not a gate)" ;;
  *) fail "unsupported machine type $ARCH" ;;
esac
say "This machine: $PLATFORM_NOTE"

# --- Docker -----------------------------------------------------------------------------------
if command -v docker >/dev/null 2>&1; then
  say "Docker is installed: $(docker --version)"
else
  say "Docker is not installed: installing it"
  command -v curl >/dev/null 2>&1 || fail "curl is needed to install Docker"
  installer="$(mktemp)"
  curl -fsSL https://get.docker.com -o "$installer" || fail "could not download the Docker installer"
  sh "$installer" </dev/null || fail "the Docker installer failed"
  rm -f "$installer"
  command -v systemctl >/dev/null 2>&1 && systemctl enable --now docker >/dev/null 2>&1 || true
  command -v docker >/dev/null 2>&1 || fail "Docker is still missing after the install"
fi
docker info >/dev/null 2>&1 || fail "Docker is installed but not running (try: systemctl start docker)"
if ! docker compose version >/dev/null 2>&1; then
  say "Installing the Docker Compose plugin"
  apt-get install -y docker-compose-plugin </dev/null >/dev/null 2>&1 || fail "could not install the Docker Compose plugin"
fi
if [ -z "$TAG_SUFFIX" ] && ! docker info 2>/dev/null | grep -qi nvidia; then
  echo "WARNING: Docker does not list the NVIDIA runtime. On a Jetson run: sudo apt install nvidia-container" >&2
fi

# --- questions --------------------------------------------------------------------------------
say "A few questions (Enter keeps the value in brackets)"
ask HUB_URL "ANPR hub address" "${HUB_URL:-$DEFAULT_HUB_URL}"
HUB_URL="${HUB_URL%/}"
ask_id DEVICE_ID "Device id, exactly as registered on the hub (for the logs)" "${DEVICE_ID:-}"
ask DEVICE_TOKEN "Device token (shown once when the device was registered)" "${DEVICE_TOKEN:-}" secret
ask_id CAMERA_ID "Camera name (letters, numbers, - and _)" "${CAMERA_ID:-cam-1}"
ask CAMERA_URL "Camera RTSP address (rtsp://user:password@host:554/path)" "${CAMERA_URL:-}" secret
ask CAMERA_BOUND "Does this camera watch vehicles coming in or going out? (inbound/outbound)" "${CAMERA_BOUND:-inbound}"
case "$CAMERA_BOUND" in inbound | outbound) ;; *) fail "answer inbound or outbound" ;; esac
ask FRAME_STRIDE "Look at one frame in how many" "${FRAME_STRIDE:-5}"
case "$FRAME_STRIDE" in '' | *[!0-9]* | 0) fail "the frame step must be a whole number of at least 1" ;; esac

echo "The backend only validates the read: its answer is shown on the hub next to each vehicle." >&2
ask_yes_no USE_BACKEND "Check each confident read against the backend?" "${USE_BACKEND:-y}"
if [ "$USE_BACKEND" = y ]; then
  ask BACKEND_URL "Backend vehicle-details address" "${BACKEND_URL:-https://tmsbackend.jindalsteel.om/api/tms/camera/vehicle-details}"
  ask WEIGHBRIDGE "Weighbridge id" "${WEIGHBRIDGE:-}"
  ask BACKEND_TOKEN "Backend token" "${BACKEND_TOKEN:-}" secret
fi

ask IMAGE_VERSION "Gate software version to install" "${IMAGE_VERSION:-$DEFAULT_VERSION}"
case "$IMAGE_VERSION" in [0-9]*.[0-9]*.[0-9]*) ;; *) fail "give a version like 1.0.0" ;; esac
ask GHCR_USER "GitHub user name for pulling the image" "${GHCR_USER:-}"
ask GHCR_TOKEN "GitHub token with read:packages" "${GHCR_TOKEN:-}" secret

# --- check the hub and the token before changing anything -------------------------------------
say "Checking the hub accepts this device"
status="$(curl -sS -o /dev/null -m 20 -w '%{http_code}' -H "Authorization: Bearer $DEVICE_TOKEN" "$HUB_URL/api/edge/release" || true)"
case "$status" in
  200) echo "The hub knows this device." ;;
  401) fail "the hub does not know this token. Check it, or make a new one on the Gates page." ;;
  403) fail "this device is disabled on the hub. Enable it on the Gates page." ;;
  *) fail "could not reach the hub at $HUB_URL (answer: ${status:-none})" ;;
esac

# --- write the files --------------------------------------------------------------------------
say "Writing the configuration to $INSTALL_DIR"
umask 077
mkdir -p "$INSTALL_DIR" "$STATE_DIR"
IMAGE="$IMAGE_REPO:$IMAGE_VERSION$TAG_SUFFIX"

# config.json holds no secrets except the camera address: that carries the camera's password,
# so the file is readable by root and the container user only.
json() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; } # escape a value for a JSON string
VERIFICATION=""
if [ "$USE_BACKEND" = y ]; then
  VERIFICATION=',
  "verification": {"url": "'"$(json "$BACKEND_URL")"'", "weighbridge": "'"$(json "$WEIGHBRIDGE")"'"}'
fi
cat >"$CONFIG" <<JSON
{
  "device_id": "$(json "$DEVICE_ID")",
  "hub_url": "$(json "$HUB_URL")",
  "cameras": [
    {"id": "$(json "$CAMERA_ID")", "kind": "rtsp", "source": "$(json "$CAMERA_URL")", "bound": "$CAMERA_BOUND", "frame_stride": $FRAME_STRIDE}
  ],
  "models_dir": "/var/lib/anpr-edge/models",
  "spool_dir": "/var/lib/anpr-edge/spool"$VERIFICATION
}
JSON

echo "ANPR_EDGE_TOKEN=$DEVICE_TOKEN" >"$ENVFILE"
if [ "$USE_BACKEND" = y ]; then echo "ANPR_BACKEND_TOKEN=$BACKEND_TOKEN" >>"$ENVFILE"; fi
chmod 600 "$ENVFILE"

# Remember the answers, secrets included, in a file only root can read, so a re-run needs no retyping.
{
  for v in HUB_URL DEVICE_ID DEVICE_TOKEN CAMERA_ID CAMERA_URL CAMERA_BOUND FRAME_STRIDE USE_BACKEND \
    BACKEND_URL WEIGHBRIDGE BACKEND_TOKEN IMAGE_VERSION GHCR_USER GHCR_TOKEN; do
    printf '%s=%q\n' "$v" "${!v:-}"
  done
} >"$PREV_ENV"
chmod 600 "$PREV_ENV" "$CONFIG"

if [ -z "$TAG_SUFFIX" ]; then
  RUNTIME_LINES='    runtime: nvidia
    user: "999:994"
    group_add: ["${VIDEO_GID:-44}"]'
else
  RUNTIME_LINES='    user: "999:994"'
fi
# The image is named in .env, not in compose.yml, so the agent can change the version by editing
# that one line.
printf 'ANPR_IMAGE=%s\n' "$IMAGE" >"$IMAGE_ENV"
cat >"$INSTALL_DIR/compose.yml" <<YML
name: anpr-edge
services:
  edge:
    image: \${ANPR_IMAGE:?set in .env}
$RUNTIME_LINES
    restart: unless-stopped
    stop_grace_period: 30s
    logging:
      driver: json-file
      options: {max-size: "10m", max-file: "5"}
    env_file: ./edge.env
    environment:
      GSETTINGS_BACKEND: memory # GStreamer pulls in dconf, which warns when it cannot write a cache folder
    volumes:
      - ./config.json:/etc/anpr-edge/config.json:ro
      - $STATE_DIR:/var/lib/anpr-edge
YML
chown -R 999:994 "$STATE_DIR" 2>/dev/null || true
chown 999:994 "$CONFIG" "$ENVFILE" 2>/dev/null || true

# --- image and start --------------------------------------------------------------------------
say "Logging in to the image registry and pulling $IMAGE"
printf '%s' "$GHCR_TOKEN" | docker login ghcr.io -u "$GHCR_USER" --password-stdin >/dev/null \
  || fail "the registry refused that GitHub user name or token (the token needs read:packages)"
# The script itself arrives on stdin (curl | bash), so every command that might read stdin is
# given /dev/null: otherwise it swallows the rest of the script and the install stops silently.
docker compose -f "$INSTALL_DIR/compose.yml" pull </dev/null || fail "could not pull $IMAGE (is the version right?)"

say "Checking the configuration inside the image"
docker compose -f "$INSTALL_DIR/compose.yml" run --rm -T edge --config /etc/anpr-edge/config.json --check </dev/null \
  || fail "the gate rejected its configuration (message above)"

say "Installing the anpr-camera command"
# Not essential: the gate runs without it, so a failure here only warns.
BIN_DIR="${ANPR_BIN_DIR:-/usr/local/bin}"
if curl -fsSL -m 30 "$HUB_URL/anpr-camera.sh" -o "$BIN_DIR/anpr-camera" </dev/null 2>/dev/null; then
  chmod 755 "$BIN_DIR/anpr-camera"
else
  echo "WARNING: could not install the anpr-camera command from $HUB_URL/anpr-camera.sh" >&2
fi

say "Starting the gate"
docker compose -f "$INSTALL_DIR/compose.yml" up -d </dev/null || fail "the gate did not start"
sleep 5
docker compose -f "$INSTALL_DIR/compose.yml" ps </dev/null || true
if [ -z "$(docker compose -f "$INSTALL_DIR/compose.yml" ps -q </dev/null 2>/dev/null)" ]; then
  fail "the gate is not running: see  sudo docker compose -f $INSTALL_DIR/compose.yml logs"
fi

# --- the device agent ------------------------------------------------------------------------
# It runs beside the gate, not inside it, and reports the machine's health to the hub. It is not
# essential: the gate runs without it, so any failure here only warns.
AGENT_FILE="$INSTALL_DIR/anpr-agent.pyz"
UNIT_DIR="${ANPR_SYSTEMD_DIR:-/etc/systemd/system}"

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1
}

install_agent() {
  command -v python3 >/dev/null 2>&1 || { echo "python3 is missing" >&2; return 1; }
  python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || { echo "python3 older than 3.10" >&2; return 1; }
  command -v systemctl >/dev/null 2>&1 || { echo "systemd is missing" >&2; return 1; }
  local tmp expected
  tmp="$(mktemp)"
  curl -fsSL -m 60 "$HUB_URL/anpr-agent.pyz" -o "$tmp" </dev/null || { rm -f "$tmp"; echo "could not download the agent" >&2; return 1; }
  expected="$(curl -fsSL -m 30 "$HUB_URL/anpr-agent.pyz.sha256" </dev/null | cut -d' ' -f1)" || expected=""
  if [ -z "$expected" ] || [ "$expected" != "$(sha256_of "$tmp")" ]; then
    rm -f "$tmp"; echo "the downloaded agent does not match its checksum" >&2; return 1
  fi
  cp "$tmp" "$AGENT_FILE" && rm -f "$tmp" && chmod 755 "$AGENT_FILE"
  cat >"$UNIT_DIR/anpr-agent.service" <<UNIT
[Unit]
Description=ANPR device agent
After=network-online.target docker.service
Wants=network-online.target

[Service]
ExecStart=/usr/bin/env python3 $AGENT_FILE --install-dir $INSTALL_DIR
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload </dev/null && systemctl enable anpr-agent </dev/null >/dev/null 2>&1 && systemctl restart anpr-agent </dev/null
}

say "Installing the device agent"
if install_agent; then AGENT_NOTE="The device agent is running (sudo systemctl status anpr-agent)."
else
  AGENT_NOTE="The device agent was NOT installed (see the warning above); the gate runs without it."
  echo "WARNING: $AGENT_NOTE" >&2
fi

cat <<DONE

Done. The gate is running as '$DEVICE_ID' and starts again by itself after a reboot.

  On the hub (Gates page) it shows as Online within a minute, with its software version and models.
  The models come from the hub's current release. If none has been released yet, the gate waits
  and says so in its log; release one on the Releases page and the gate picks it up by itself.

  $AGENT_NOTE

  Watch it:   sudo docker compose -f $INSTALL_DIR/compose.yml logs -f
  Stop it:    sudo docker compose -f $INSTALL_DIR/compose.yml down
  Change a value or update: run this installer again.
DONE
