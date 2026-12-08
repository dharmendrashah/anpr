"""Connect the gate to the real world: YOLO, the digit reader, OpenCV and HTTP.

Needs the gate's hardware and libraries, so it is covered by a run on the device (see
`.docs/17-edge-device.md`), not by unit tests. Everything it builds is tested through fakes.
"""

from __future__ import annotations

import importlib
import logging
import threading
import time
import uuid
from pathlib import Path

from anpr_core.tasks import HUB_CLASSES, PLATE, TRUCK_FRONT
from anpr_ml.engine import UltralyticsDetector, load_yolo
from PIL import Image

from anpr_edge.config import CameraConfig, EdgeConfig, read_backend_token, read_token
from anpr_edge.hub_client import HttpSession, HubClient
from anpr_edge.models import model_id
from anpr_edge.passes import PassSettings
from anpr_edge.pipeline import FramePipeline
from anpr_edge.runner import GateRunner
from anpr_edge.sender import Sender
from anpr_edge.service import Service
from anpr_edge.sources import CaptureSource, DirectorySource, FrameSource
from anpr_edge.spool import Spool
from anpr_edge.types import PlateRead
from anpr_edge.verification import BackendVerifier, Verifier

logger = logging.getLogger(__name__)


def pick_device(wanted: str) -> str:
    if wanted != "auto":
        return wanted
    torch = importlib.import_module("torch")
    return "0" if torch.cuda.is_available() else "cpu"


class DigitReader:
    """The company's plate digit reader behind the `PlateReader` interface."""

    def __init__(self, weights: Path, device: str) -> None:
        self._net = importlib.import_module("anpr_edge.digit_net")
        torch_device = "cpu" if device == "cpu" else f"cuda:{device}"
        self._device = torch_device
        self._model = self._net.load_oman_lp_digit_model(weights, torch_device)

    def read(self, plate: Image.Image) -> PlateRead | None:
        result = self._net.recognize_oman_lp_digits_with_confidence(
            self._model, plate, self._device
        )
        if not result.digits:
            return None
        return PlateRead(digits=str(result.digits), confidence=float(result.confidence))


def _detector(task_class: str, weights: Path, imgsz: int, conf: float, device: str):  # type: ignore[no-untyped-def]
    class_ids = {0: HUB_CLASSES.id_of(task_class)}
    return UltralyticsDetector(load_yolo(weights), class_ids, imgsz=imgsz, conf=conf, device=device)


def _source(camera: CameraConfig, stop: threading.Event) -> FrameSource:
    if camera.kind == "directory":
        return DirectorySource(camera.id, Path(camera.source), camera.frame_stride)
    cv2 = importlib.import_module("cv2")
    return CaptureSource(
        camera.id,
        lambda: cv2.VideoCapture(camera.source),
        stride=camera.frame_stride,
        reconnect=camera.kind == "rtsp",
        stopped=stop.is_set,
    )


def build_service(config: EdgeConfig, stop: threading.Event) -> Service:
    device = pick_device(config.device)
    logger.info("loading models on device %s", device)
    pipeline = FramePipeline(
        _detector(
            TRUCK_FRONT.class_name,
            config.models.truck_front,
            config.vehicle_imgsz,
            config.vehicle_conf,
            device,
        ),
        _detector(
            PLATE.class_name, config.models.plate, config.plate_imgsz, config.plate_conf, device
        ),
        DigitReader(config.models.digits, device),
    )
    pipeline.warm_up()
    models = {
        "truck_front": model_id("truck_front", config.models.truck_front),
        "plate": model_id("plate", config.models.plate),
        "plate_digits": model_id("plate_digits", config.models.digits),
    }
    spool = Spool(config.spool_dir, config.max_spool_mb * 1024 * 1024)
    session: HttpSession = importlib.import_module("requests").Session()
    client = HubClient(config.hub_url, read_token(config), session)
    verifier: Verifier | None = None
    if config.verification is not None:
        verifier = BackendVerifier(
            session,
            url=config.verification.url,
            token=read_backend_token(config.verification),
            weighbridge=config.verification.weighbridge,
            bounds={c.id: c.bound for c in config.cameras},
            timeout_seconds=config.verification.timeout_seconds,
        )
    runner = GateRunner(
        pipeline=pipeline,
        spool=spool,
        settings=PassSettings(config.gap_seconds, config.max_pass_seconds, config.read_confidence),
        camera_ids=[c.id for c in config.cameras],
        models=models,
        software_version=config.software_version,
        jpeg_quality=config.jpeg_quality,
        new_id=lambda: uuid.uuid4().hex,
        clock=time.monotonic,
        verifier=verifier,
    )
    return Service(
        runner=runner,
        sources=[_source(c, stop) for c in config.cameras],
        sender=Sender(spool, client, time.monotonic),
        client=client,
        stop=stop,
        heartbeat_seconds=config.heartbeat_seconds,
        send_interval_seconds=config.send_interval_seconds,
        clock=time.monotonic,
    )
