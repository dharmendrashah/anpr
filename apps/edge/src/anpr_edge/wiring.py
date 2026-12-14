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
from collections.abc import Mapping
from pathlib import Path

from anpr_core.accept_policy import AcceptRule
from anpr_core.tasks import PLATE, TRUCK_FRONT, Task
from anpr_ml.engine import UltralyticsDetector, load_yolo
from PIL import Image

from anpr_edge.camera_control import CameraController
from anpr_edge.capture import open_stream, silence_ffmpeg_once
from anpr_edge.config import CameraConfig, EdgeConfig, read_backend_token, read_token
from anpr_edge.handover import ControllerHandover
from anpr_edge.hub_client import HubClient
from anpr_edge.models import model_id
from anpr_edge.modelstore import InstalledRelease, ModelStore, UpdateError
from anpr_edge.passes import PassSettings
from anpr_edge.pipeline import FramePipeline
from anpr_edge.runner import GateRunner
from anpr_edge.sender import Sender
from anpr_edge.service import Service
from anpr_edge.sources import CaptureSource, DirectorySource, FrameSource
from anpr_edge.spool import Spool
from anpr_edge.types import PlateRead
from anpr_edge.updater import ModelUpdater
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
        self._net = importlib.import_module("anpr_ml.digit_net")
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


def _detector(
    task: Task, weights: Path, imgsz: int, conf: float, device: str
) -> UltralyticsDetector:
    # A model with fewer classes than the task (the single-class champion) never emits the rest.
    return UltralyticsDetector(
        load_yolo(weights), task.model_classes, imgsz=imgsz, conf=conf, device=device
    )


def build_pipeline(
    files: Mapping[str, Path],
    models: Mapping[str, str],
    release_version: str,
    config: EdgeConfig,
    device: str,
) -> FramePipeline:
    """Load the three models and try each once, so a broken file fails here and not on a vehicle."""
    pipeline = FramePipeline(
        _detector(
            TRUCK_FRONT,
            files["truck_front"],
            config.vehicle_imgsz,
            config.vehicle_conf,
            device,
        ),
        _detector(PLATE, files["plate"], config.plate_imgsz, config.plate_conf, device),
        DigitReader(files["plate_digits"], device),
        models=models,
        release_version=release_version,
        min_front_area=config.min_front_area,
    )
    pipeline.warm_up()
    return pipeline


def _source(camera: CameraConfig, stop: threading.Event) -> FrameSource:
    if camera.kind == "directory":
        return DirectorySource(camera.id, Path(camera.source), camera.frame_stride)
    cv2 = importlib.import_module("cv2")
    silence_ffmpeg_once()
    return CaptureSource(
        camera.id,
        lambda: open_stream(camera.source, cv2),
        stride=camera.frame_stride,
        reconnect=camera.kind == "rtsp",
        stopped=stop.is_set,
    )


def build_service(config: EdgeConfig, stop: threading.Event) -> Service:
    device = pick_device(config.device)
    spool = Spool(config.spool_dir, config.max_spool_mb * 1024 * 1024)
    session = importlib.import_module("requests").Session()
    client = HubClient(config.hub_url, read_token(config), session)
    runner_holder: list[GateRunner] = []
    first: list[FramePipeline] = []
    updater: ModelUpdater | None = None

    if config.models is not None:
        logger.info("models pinned by the configuration: this device will not update them")
        files = {
            "truck_front": config.models.truck_front,
            "plate": config.models.plate,
            "plate_digits": config.models.plate_digits,
        }
        ids = {task: model_id(task, path) for task, path in files.items()}
        first.append(build_pipeline(files, ids, "pinned", config, device))
    else:
        store = ModelStore(config.models_dir)

        def load(release: InstalledRelease) -> FramePipeline:
            logger.info("loading models release %s on device %s", release.version, device)
            return build_pipeline(
                store.files(release), release.models, release.version, config, device
            )

        def apply(pipeline: FramePipeline) -> None:
            if runner_holder:
                runner_holder[0].swap_pipeline(pipeline)
            else:
                first.append(pipeline)

        def running() -> str:
            if runner_holder:
                return runner_holder[0].pipeline.release_version
            return first[0].release_version if first else ""

        updater = ModelUpdater(
            store=store,
            get_offer=client.get_release,
            fetcher=session,
            load=load,
            apply=apply,
            running=running,
            clock=time.monotonic,
        )
        if not updater.start(stop):
            raise UpdateError("stopped before any models were available")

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
    controller = CameraController(
        cameras=config.cameras,
        client=client,
        clock=time.monotonic,
        undo_dir=config.models_dir.parent / "camera-undo",
        picture=lambda camera_id: (
            runner_holder[0].newest_jpeg(camera_id) if runner_holder else None
        ),
        upload=client.upload_picture,
    )
    handover = ControllerHandover(session, clock=time.monotonic, stop=stop)
    runner = GateRunner(
        pipeline=first[0],
        spool=spool,
        settings=PassSettings(
            config.gap_seconds,
            config.max_pass_seconds,
            AcceptRule(
                read_confidence=config.read_confidence,
                contested_share=config.contested_share,
                min_agreeing=config.min_agreeing_frames,
                blurry_below=config.blurry_below,
                blurry_confidence=config.blurry_confidence,
            ),
            config.min_pass_frames,
        ),
        camera_ids=[c.id for c in config.cameras],
        software_version=config.software_version,
        jpeg_quality=config.jpeg_quality,
        new_id=lambda: uuid.uuid4().hex,
        clock=time.monotonic,
        verifier=verifier,
        handover=handover,
        settings_version=controller.version_of,
    )
    runner_holder.append(runner)
    return Service(
        runner=runner,
        sources=[_source(c, stop) for c in config.cameras],
        sender=Sender(spool, client, time.monotonic),
        client=client,
        stop=stop,
        heartbeat_seconds=config.heartbeat_seconds,
        send_interval_seconds=config.send_interval_seconds,
        clock=time.monotonic,
        updater=updater,
        cameras=controller,
        handover=handover,
    )
