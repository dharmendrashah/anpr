"""The device's settings, read from one JSON file. The secret token is never in the file."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from anpr_core.edge import ID_PATTERN
from anpr_core.front_rules import MIN_READABLE_FRONT_AREA, VEHICLE_CONF, VEHICLE_IMGSZ
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from anpr_edge import __version__

MIN_TOKEN_CHARS = 20


class ConfigError(ValueError):
    """The configuration cannot be used. The message says what to fix."""


class CameraConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=ID_PATTERN)
    kind: Literal["rtsp", "video", "directory"]
    source: str = Field(min_length=1)  # a stream URL, a video file or a folder of pictures
    frame_stride: int = Field(default=5, ge=1)  # look at one frame in this many
    bound: Literal["inbound", "outbound"] = "inbound"  # told to the backend with each plate


class ModelFiles(BaseModel):
    model_config = ConfigDict(extra="forbid")

    truck_front: Path
    plate: Path
    plate_digits: Path


class VerificationConfig(BaseModel):
    """Asking the backend about each confident read. Note that a match makes the backend write a
    camera log, so only switch this on where that is wanted."""

    model_config = ConfigDict(extra="forbid")

    url: str = Field(pattern=r"^https?://")
    weighbridge: str = Field(min_length=1, max_length=64)
    token_env: str = "ANPR_BACKEND_TOKEN"
    timeout_seconds: float = Field(default=5.0, gt=0.0, le=60.0)


class EdgeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: str = Field(
        pattern=ID_PATTERN
    )  # for the logs; the hub knows the device by its token
    hub_url: str = Field(pattern=r"^https?://")
    token_env: str = "ANPR_EDGE_TOKEN"  # the environment variable holding the device token
    cameras: list[CameraConfig] = Field(min_length=1)
    # Normally absent: the models come from the hub's current release and update themselves.
    # Give the files to pin this device to them (bench work); it then never updates.
    models: ModelFiles | None = None
    models_dir: Path = Path("/var/lib/anpr-edge/models")  # where downloaded releases are kept
    verification: VerificationConfig | None = None  # absent: the backend is not asked
    device: str = "auto"  # "auto", "cpu" or a GPU number
    vehicle_conf: float = Field(default=VEHICLE_CONF, gt=0.0, le=1.0)
    plate_conf: float = Field(default=0.25, gt=0.0, le=1.0)
    # A front smaller than this share of the frame is too far to read: nothing runs on it.
    min_front_area: float = Field(default=MIN_READABLE_FRONT_AREA, gt=0.0, lt=1.0)
    vehicle_imgsz: int = Field(default=VEHICLE_IMGSZ, gt=0)
    plate_imgsz: int = Field(default=640, gt=0)
    # Since 1.10.0 every read is sent to the backend, so these four no longer hold a read back.
    # They stay so that older config files still load.
    read_confidence: float = Field(default=0.85, gt=0.0, le=1.0)
    min_agreeing_frames: int = Field(default=1, ge=1)
    blurry_below: float | None = Field(default=None, gt=0.0)
    blurry_confidence: float = Field(default=0.95, gt=0.0, le=1.0)
    contested_share: float = Field(default=0.5, gt=0.0, le=1.0)  # a split vote caps the confidence
    # A pass seen in fewer frames is a rear or a side driving by and is ignored (see PassSettings).
    min_pass_frames: int = Field(default=5, ge=1)
    gap_seconds: float = Field(default=2.0, gt=0.0)
    max_pass_seconds: float = Field(default=10.0, gt=0.0)
    spool_dir: Path = Path("/var/lib/anpr-edge/spool")
    max_spool_mb: int = Field(default=2048, ge=16)
    heartbeat_seconds: float = Field(default=30.0, gt=0.0)
    send_interval_seconds: float = Field(default=2.0, gt=0.0)
    jpeg_quality: int = Field(default=85, ge=40, le=100)
    software_version: str = __version__

    @field_validator("cameras")
    @classmethod
    def _unique_cameras(cls, cameras: list[CameraConfig]) -> list[CameraConfig]:
        ids = [c.id for c in cameras]
        if len(set(ids)) != len(ids):
            raise ValueError("camera ids must be unique")
        return cameras


def load_config(path: Path) -> EdgeConfig:
    try:
        return EdgeConfig.model_validate(json.loads(path.read_text()))
    except OSError as error:
        raise ConfigError(f"cannot read {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise ConfigError(f"{path} is not valid JSON: {error}") from error
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors()
        )
        raise ConfigError(f"{path} has problems: {problems}") from error


def read_token(config: EdgeConfig, environ: Mapping[str, str] | None = None) -> str:
    """The device token, from the environment. Whitespace around it is ignored."""
    token = (os.environ if environ is None else environ).get(config.token_env, "").strip()
    if len(token) < MIN_TOKEN_CHARS:
        raise ConfigError(
            f"set {config.token_env} to the device token given when the device was registered"
        )
    return token


def read_backend_token(
    verification: VerificationConfig, environ: Mapping[str, str] | None = None
) -> str:
    token = (os.environ if environ is None else environ).get(verification.token_env, "").strip()
    if len(token) < MIN_TOKEN_CHARS:
        raise ConfigError(f"set {verification.token_env} to the backend token for verification")
    return token
