"""Read and change the picture settings of the gate's Uniview cameras over their LAPI web interface.

Run on the gate device, which is on the cameras' network. The camera takes a whole settings object
back, not a part of one, so a change reads the object, edits the named fields, writes it all back
and reads it again to be sure. The object as it was is saved first so `undo` can put it back.

    anpr-camera show  --camera 172.19.22.2
    anpr-camera diff  --camera 172.19.22.2 --profile night.json
    anpr-camera apply --camera 172.19.22.2 --profile night.json --only shutter
    anpr-camera undo  --camera 172.19.22.2 --file undo/172.19.22.2-exposure-20261210T000000Z.json

The camera login comes from ANPR_CAMERA_USER and ANPR_CAMERA_PASSWORD, never from an argument.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol, TextIO

from anpr_core.camera_control import CameraProfile
from pydantic import ValidationError

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 10.0
EXPOSURE = "/LAPI/V1.0/Channels/0/Image/Advanced/Exposure"
ENHANCE = "/LAPI/V1.0/Channels/0/Image/Enhance"
VIDEO = "/LAPI/V1.0/Channel/0/Media/VideoEncode"
# Read-only look at settings that may join the tool later: infrared lamp, defog, light mode.
PROBE = (
    "/LAPI/V1.0/Channels/0/Image/LampCtrl",
    "/LAPI/V1.0/Channels/0/Image/LampCtrl/",
    "/LAPI/V1.0/Channels/0/Image/Illumination",
    "/LAPI/V1.0/Channels/0/Image/Defog",
    "/LAPI/V1.0/Channel/0/Image/Defog",
    "/LAPI/V1.0/Channel/0/Image/LightMode",
    "/LAPI/V1.0/Channel/0/Image/CurrentScene",
    "/LAPI/V1.0/Channel/0/Image/WhiteBalance",
    "/LAPI/V1.0/Channels/0/Image/Advanced/Exposure",
    "/LAPI/V1.0/Channels/0/Image/Enhance",
)
MODES = {"automatic": 0, "manual": 1}  # mode 2 is refused by this firmware
DAY_NIGHT = {"automatic": 0, "day": 1, "night": 2}  # the camera's own page lists them in this order
# Settings that may be missing on a camera: they read as not known instead of failing the read.
OPTIONAL = ("shutter_slowest", "gain_max", "day_night")


class CameraError(RuntimeError):
    """The camera refused, could not be reached, or did not keep the change."""


class Response(Protocol):
    @property
    def status_code(self) -> int: ...

    def json(self) -> Any: ...


class Session(Protocol):
    """The part of a `requests` session this tool uses, with the camera login already set."""

    def get(self, url: str, *, timeout: float) -> Response: ...

    def put(self, url: str, *, json: object, timeout: float) -> Response: ...


Profile = CameraProfile  # the settings wanted; anything left out is not touched


@dataclass(frozen=True)
class _Where:
    resource: str
    path: tuple[str | int, ...]


# Where each setting lives inside its resource.
_WHERE: dict[str, _Where] = {
    "exposure_mode": _Where(EXPOSURE, ("Mode",)),
    "shutter": _Where(EXPOSURE, ("ShutterInfo", "Shutter")),
    "gain": _Where(EXPOSURE, ("GainInfo", "Gain")),
    "shutter_slowest": _Where(EXPOSURE, ("ShutterInfo", "MaxShutter")),
    "gain_max": _Where(EXPOSURE, ("GainInfo", "MaxGain")),
    "day_night": _Where(EXPOSURE, ("DayNight", "Mode")),
    "noise_2d": _Where(ENHANCE, ("2DNoiseReduce",)),
    "noise_3d": _Where(ENHANCE, ("3DNoiseReduce",)),
    "sharpness": _Where(ENHANCE, ("Sharpness",)),
    "bitrate": _Where(VIDEO, ("VideoEncoderCfg", 0, "VideoStreamCfg", "BitRate")),
}
SETTINGS = tuple(_WHERE)


@dataclass(frozen=True)
class Change:
    name: str
    current: object
    wanted: object


def _dig(data: Any, path: tuple[str | int, ...]) -> Any:
    for step in path:
        data = data[step]
    return data


def _set(data: Any, path: tuple[str | int, ...], value: object) -> None:
    holder = _dig(data, path[:-1])
    holder[path[-1]] = value


def _to_camera(name: str, value: object) -> object:
    if name == "exposure_mode":
        return MODES[str(value)]
    return DAY_NIGHT[str(value)] if name == "day_night" else value


def _from_camera(name: str, value: object) -> object:
    if name == "exposure_mode":
        return {number: label for label, number in MODES.items()}.get(int(str(value)), value)
    if name == "day_night":  # the camera's "input boolean" mode is not one this tool sets
        return {number: label for label, number in DAY_NIGHT.items()}.get(int(str(value)))
    return value


class Camera:
    def __init__(self, host: str, session: Session) -> None:
        self.host = host
        self._base = host if host.startswith("http") else f"http://{host}"
        self._session = session

    def _read(self, resource: str) -> Any:
        try:
            response = self._session.get(self._base + resource, timeout=TIMEOUT_SECONDS)
            return self._data(resource, response)
        except OSError as error:
            raise CameraError(f"{self.host}: could not reach the camera: {error}") from error

    def _write(self, resource: str, data: Any) -> None:
        try:
            response = self._session.put(self._base + resource, json=data, timeout=TIMEOUT_SECONDS)
            self._data(resource, response)
        except OSError as error:
            raise CameraError(f"{self.host}: could not reach the camera: {error}") from error

    def _data(self, resource: str, response: Response) -> Any:
        if response.status_code == 401:
            raise CameraError(f"{self.host}: the camera refused the login")
        if response.status_code != 200:
            raise CameraError(f"{self.host}: HTTP {response.status_code} for {resource}")
        try:
            reply = response.json()["Response"]
        except (ValueError, KeyError, TypeError) as error:
            raise CameraError(f"{self.host}: {resource} did not answer in LAPI form") from error
        if reply.get("ResponseCode") != 0:
            raise CameraError(f"{self.host}: {resource}: {reply.get('ResponseString')}")
        return reply.get("Data")

    def probe(self, resources: Sequence[str] = PROBE) -> dict[str, object]:
        """The raw answer of each resource (GET only); a refusal is reported, not raised."""
        found: dict[str, object] = {}
        for resource in resources:
            try:
                found[resource] = self._read(resource)
            except CameraError as error:
                found[resource] = f"not available: {error}"
        return found

    def current(self, names: Sequence[str] = SETTINGS) -> dict[str, object]:
        resources: dict[str, Any] = {}
        found: dict[str, object] = {}
        for name in names:
            where = _WHERE[name]
            if where.resource not in resources:
                resources[where.resource] = self._read(where.resource)
            try:
                found[name] = _from_camera(name, _dig(resources[where.resource], where.path))
            except (KeyError, IndexError, TypeError):
                if name not in OPTIONAL:
                    raise
                found[name] = None
        return found

    def changes(self, profile: Profile, only: str | None = None) -> list[Change]:
        wanted = profile.model_dump(exclude_none=True)
        if only is not None:
            if only not in SETTINGS:
                raise CameraError(f"unknown setting {only!r}; choose from {', '.join(SETTINGS)}")
            wanted = {name: value for name, value in wanted.items() if name == only}
        current = self.current(list(wanted))
        return [Change(n, current[n], v) for n, v in wanted.items() if current[n] != v]

    def apply(self, changes: Sequence[Change], undo_dir: Path) -> list[Path]:
        """Make the changes, one resource at a time. Returns the undo files that were written."""
        written: list[Path] = []
        for resource in dict.fromkeys(_WHERE[c.name].resource for c in changes):
            mine = [c for c in changes if _WHERE[c.name].resource == resource]
            before = self._read(resource)
            written.append(self._save_undo(resource, before, undo_dir))
            after = json.loads(json.dumps(before))
            for change in mine:
                _set(after, _WHERE[change.name].path, _to_camera(change.name, change.wanted))
            self._write(resource, after)
            kept = self._read(resource)
            for change in mine:
                got = _from_camera(change.name, _dig(kept, _WHERE[change.name].path))
                if got != change.wanted:
                    raise CameraError(
                        f"{self.host}: {change.name} is {got!r} after the change, not "
                        f"{change.wanted!r}. The old values are in {written[-1]}"
                    )
        return written

    def undo(self, file: Path) -> None:
        saved = json.loads(file.read_text())
        resource = saved["resource"]
        if resource not in {EXPOSURE, ENHANCE, VIDEO}:
            raise CameraError(f"{file} does not name a setting this tool changes")
        self._write(resource, saved["data"])
        if self._read(resource) != saved["data"]:
            raise CameraError(f"{self.host}: {resource} does not match the saved copy after undo")

    def _save_undo(self, resource: str, data: Any, folder: Path) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        name = resource.rsplit("/", 1)[-1]
        file = folder / f"{self.host.removeprefix('http://')}-{name}-{stamp}.json"
        file.write_text(json.dumps({"resource": resource, "data": data}, indent=1))
        return file


def _say(text: str, stream: TextIO | None = None) -> None:
    (stream or sys.stdout).write(text + "\n")


def load_profile(path: Path) -> Profile:
    try:
        return Profile.model_validate_json(path.read_text())
    except (OSError, ValidationError) as error:
        raise CameraError(f"profile {path}: {error}") from error


def make_session(user: str, password: str) -> Session:
    import requests
    from requests.auth import HTTPDigestAuth

    session = requests.Session()
    session.auth = HTTPDigestAuth(user, password)
    return session  # type: ignore[return-value]  # requests' signature is wider than ours


def main(argv: Sequence[str] | None = None, *, session: Session | None = None) -> int:
    parser = argparse.ArgumentParser(prog="anpr-camera", description=__doc__.split("\n")[0])
    parser.add_argument("command", choices=["show", "diff", "apply", "undo", "probe"])
    parser.add_argument("--camera", action="append", help="address, repeatable")
    parser.add_argument(
        "--from-config",
        nargs="?",
        const=Path("/etc/anpr-edge/config.json"),
        type=Path,
        help="read-only commands: use the gate's own cameras and the logins in its configuration",
    )
    parser.add_argument("--path", action="append", help="probe: read this path only, repeatable")
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--only", choices=SETTINGS, help="change just this setting")
    parser.add_argument("--all", action="store_true", help="apply every difference")
    parser.add_argument("--file", type=Path, help="the undo file to put back")
    parser.add_argument("--undo-dir", type=Path, default=Path("camera-undo"))
    args = parser.parse_args(argv)
    if args.from_config is not None and args.command not in ("show", "probe"):
        parser.error("--from-config is only for show and probe")
    if (args.from_config is None) == (not args.camera):
        parser.error("give --camera, or --from-config, not both and not neither")
    if args.path and args.command != "probe":
        parser.error("--path is only for probe")
    if args.command in ("diff", "apply") and args.profile is None:
        parser.error("--profile is needed")
    if args.command == "apply" and not (args.only or args.all):
        parser.error("name one setting with --only, or give --all")
    if args.command == "undo" and (args.file is None or len(args.camera) != 1):
        parser.error("undo needs --file and exactly one --camera")
    if args.from_config is not None:
        return _from_config(args, session)
    if session is None:
        user, password = os.environ.get("ANPR_CAMERA_USER"), os.environ.get("ANPR_CAMERA_PASSWORD")
        if not user or not password:
            _say("set ANPR_CAMERA_USER and ANPR_CAMERA_PASSWORD", sys.stderr)
            return 2
        session = make_session(user, password)

    failed = False
    for host in args.camera:
        camera = Camera(host, session)
        try:
            _run(camera, args)
        except CameraError as error:
            _say(str(error), sys.stderr)
            failed = True
    return 1 if failed else 0


def _from_config(args: argparse.Namespace, session: Session | None) -> int:
    from anpr_edge.camera_control import login_from
    from anpr_edge.config import ConfigError, load_config

    try:
        config = load_config(args.from_config)
    except ConfigError as error:
        _say(str(error), sys.stderr)
        return 2
    failed = False
    for entry in config.cameras:
        login = login_from(entry.source) if entry.kind == "rtsp" else None
        if login is None:
            _say(f"{entry.id}: not a camera with a login in its stream address, skipped")
            continue
        camera = Camera(login.host, session or make_session(login.user, login.password))
        _say(f"--- {entry.id}")
        try:
            _run(camera, args)
        except CameraError as error:
            _say(str(error), sys.stderr)
            failed = True
    return 1 if failed else 0


def _run(camera: Camera, args: argparse.Namespace) -> None:
    if args.command == "probe":
        for resource, data in camera.probe(args.path or PROBE).items():
            _say(f"{camera.host}  {resource}\n{json.dumps(data, indent=1)}")
    elif args.command == "show":
        for name, value in camera.current().items():
            _say(f"{camera.host}  {name:14} {value}")
    elif args.command == "undo":
        camera.undo(args.file)
        _say(f"{camera.host}  put back from {args.file}")
    else:
        changes = camera.changes(load_profile(args.profile), args.only)
        if not changes:
            _say(f"{camera.host}  already as wanted")
        for change in changes:
            _say(f"{camera.host}  {change.name:14} {change.current} -> {change.wanted}")
        if args.command == "apply" and changes:
            for file in camera.apply(changes, args.undo_dir):
                _say(f"{camera.host}  done, old values saved in {file}")


if __name__ == "__main__":
    raise SystemExit(main())
