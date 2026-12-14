"""The routes of the hub API."""

from __future__ import annotations

import hmac
import json
import logging
import re
import time
from collections import Counter
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

from anpr_core.auto_train import AutoTrainRule
from anpr_core.boxes import Box
from anpr_core.edge import EdgeEvent
from anpr_core.front_rules import REAR_SIDE, TRUCK_FRONT
from anpr_core.image_query import (
    QUEUE_NAMES,
    ImageQuery,
    Neighbours,
    devices_of,
    neighbours,
    queue_counts,
    select,
)
from anpr_core.image_trace import trace_event
from anpr_core.job_params import (
    IngestParams,
    PrelabelParams,
    RescoreParams,
    TidyParams,
    TrainDigitsParams,
    TrainJobParams,
    TrainOcrParams,
)
from anpr_core.jobs import TRAIN_KINDS, JobKind, JobRecord, JobStatus, newest_training_job
from anpr_core.labels import Annotation
from anpr_core.model_types import known_task, model_type
from anpr_core.ocr import OCR_TASK
from anpr_core.ports import JobRepository, ModelRepository, RecordRepository, UrlSigner
from anpr_core.records import (
    ImageRecord,
    NotFrontKind,
    ReviewStatus,
    normalize_plate,
    suggest_plate,
)
from anpr_core.registry import champion_of, choose_by_person, promote_if_better, put_back_in_use
from anpr_core.review_rules import ReviewAnswer, apply_answer
from anpr_core.splits import choose_exam, choose_golden
from anpr_core.tasks import HUB_CLASSES
from anpr_gcp.compute import LaunchError
from anpr_hub.agent_api import AgentService
from anpr_hub.auto_train import AutoTrain
from anpr_hub.camera_api import CameraService
from anpr_hub.check_api import CheckService
from anpr_hub.command_api import CommandService
from anpr_hub.edge_api import EdgeService, check_review, guard_exam
from anpr_hub.http import HttpError, Request, Response
from anpr_hub.model_catalogue import ModelCatalogue, Promotion
from anpr_hub.passed_api import PassedService
from anpr_hub.releases_api import ReleaseService
from anpr_hub.software_api import SoftwareService
from anpr_hub.video_api import VideoService
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, model_validator

logger = logging.getLogger(__name__)

SIGNING_THREADS = 10
CHANGED_ELSEWHERE = "this image was changed by someone else since you opened it"
MAX_PAGE = 50  # each image link is signed separately, so pages stay small
DEFAULT_PAGE = 20
MIN_TOKEN_CHARS = 16
# A job whose worker died would otherwise block new jobs forever.
STALE_JOB_AFTER = timedelta(hours=6)
AUTO_TRAIN_NOTE = "started by itself: enough checked pictures were waiting"
_REVIEW_SAVED = re.compile(r"/api/(images/[^/]+|edge/events/[^/]+)/review|/api/edge/review-bulk")
MAX_ATTEMPTS = 3  # a job whose worker machine is lost is started again, up to this many times
LOST_WORKER_GRACE = timedelta(minutes=4)  # a new machine needs a moment to appear
_FINAL_STATES = {JobStatus.SUCCEEDED, JobStatus.FAILED}
_ID = r"[A-Za-z0-9_-]{1,64}"


def _is_training(kind: JobKind) -> bool:
    return kind in TRAIN_KINDS


def _lane(kind: JobKind, params: dict[str, JsonValue]) -> str:
    """Training jobs for different models may overlap; anything else runs alone."""
    return f"train:{params.get('task')}" if kind is JobKind.TRAIN else kind.value


_PARAMS_FOR_KIND: dict[JobKind, type[BaseModel]] = {
    JobKind.INGEST: IngestParams,
    JobKind.PRELABEL: PrelabelParams,
    JobKind.TRAIN: TrainJobParams,
    JobKind.TIDY: TidyParams,
    JobKind.TRAIN_OCR: TrainOcrParams,
    JobKind.TRAIN_DIGITS: TrainDigitsParams,
    JobKind.RESCORE: RescoreParams,
}


class AnnotationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    class_id: int = Field(ge=0, lt=len(HUB_CLASSES.names))
    box: Box


def _shows_only_a_rear(annotations: list[AnnotationIn]) -> bool:
    classes = {a.class_id for a in annotations}
    return REAR_SIDE in classes and TRUCK_FRONT not in classes


class ReviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    annotations: list[AnnotationIn]
    unusable: bool = False
    # What is written on the plate, or a tick that it cannot be read. A front needs one.
    plate_text: str | None = None
    plate_unreadable: bool = False
    # Only for a picture that came from a gate capture, where the question is asked.
    near_enough: bool | None = None
    # A not-front says what it shows. Left out, a lone rear or side box still makes it a not-front.
    not_front_kind: NotFrontKind | None = None
    # The `reviewed_at` the page saw. Left out: no check. `null`: it expects "never reviewed".
    # Anything else must equal the stored value, or the save is refused (409).
    expected_reviewed_at: str | None = None

    @model_validator(mode="after")
    def _tidy_plate(self) -> ReviewBody:
        if self.plate_text is not None:
            self.plate_text = normalize_plate(self.plate_text)
        return self

    def answer(self) -> ReviewAnswer:
        boxes = tuple(
            Annotation(class_id=a.class_id, box=a.box, origin="human") for a in self.annotations
        )
        not_front = self.not_front_kind is not None or _shows_only_a_rear(self.annotations)
        return ReviewAnswer(
            front=not not_front,
            boxes=boxes,
            plate_text=self.plate_text,
            plate_unreadable=self.plate_unreadable,
            near_enough=self.near_enough,
            not_front_kind=self.not_front_kind,
        )


class GoldenBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    golden: bool


class ExamBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exam: bool


class ExamSampleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    non_fronts: int = Field(default=25, ge=0, le=500)
    fronts: int = Field(default=160, ge=0, le=1000)


class ExamSampleResult(BaseModel):
    added: int
    exam_total: int


class GoldenSampleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int = Field(default=200, ge=20, le=1000)  # the size the golden set should reach


class GoldenSampleResult(BaseModel):
    added: int
    golden_total: int


class JobBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: JobKind
    params: dict[str, JsonValue] = Field(default_factory=dict)


class ImageView(ImageRecord):
    """An image as the dashboard sees it: the record plus a short-lived link to the file."""

    url: str
    suggested_plate: (
        str | None
    )  # what the device read; a starting point, often wrong in the letters


class ImageDetail(ImageView):
    """One image and the images either side of it in the list the person came from."""

    previous_id: str | None
    next_id: str | None
    in_list: bool  # false only when the filters were given and the image is not in that list


class QueueCounts(BaseModel):
    queues: dict[str, int]
    devices: list[str]


class ImagePage(BaseModel):
    total: int
    items: list[ImageView]


class JobPage(BaseModel):
    items: list[JobRecord]


class JobCreated(BaseModel):
    job: JobRecord
    worker: str  # the machine type and zone the worker started on


class JobFailedToStart(BaseModel):
    error: str
    job: JobRecord


class ImageCounts(BaseModel):
    total: int
    plates_typed: int
    plates_unreadable: int
    by_status: dict[str, int]
    golden: int
    audit_pending: int


class Stats(BaseModel):
    images: ImageCounts
    jobs: list[JobRecord]


@dataclass(frozen=True)
class HubDeps:
    records: RecordRepository
    models: ModelRepository
    jobs: JobRepository
    signer: UrlSigner
    launch: Callable[[JobRecord], str]  # starts the worker; returns where it started
    vm_exists: Callable[[JobRecord], bool]  # is the job's worker machine still there?
    clock: Callable[[], str]
    new_id: Callable[[], str]
    token: str
    edge: EdgeService | None = None
    releases: ReleaseService | None = None
    video: VideoService | None = None
    cameras: CameraService | None = None
    agent: AgentService | None = None
    software: SoftwareService | None = None
    command_service: CommandService | None = None
    # Reads every record, never from a cache. The sampling routes count what is already there.
    fresh_records: RecordRepository | None = None
    # None: training never starts by itself.
    auto_train: AutoTrainRule | None = None
    # The switch: may a hub-started run choose its own result? Off until the owner turns it on.
    auto_promote: bool = False
    monotonic: Callable[[], float] = time.monotonic


Handler = Callable[..., Response]


class Hub:
    def __init__(self, deps: HubDeps) -> None:
        # Secret Manager values often end with a newline; nobody types one into a browser.
        fresh = deps.records if deps.fresh_records is None else deps.fresh_records
        deps = replace(deps, token=deps.token.strip(), fresh_records=fresh)
        if len(deps.token) < MIN_TOKEN_CHARS:
            raise ValueError(f"the API token must have at least {MIN_TOKEN_CHARS} characters")
        self._deps = deps
        self._auto_train = (
            None
            if deps.auto_train is None
            else AutoTrain(
                deps.auto_train,
                deps.records,
                deps.jobs,
                self._start_training,
                deps.clock,
                deps.monotonic,
            )
        )
        self._routes: list[tuple[str, re.Pattern[str], Handler, str]] = [
            ("GET", re.compile(r"/api/health"), self._health, "none"),
            ("GET", re.compile(r"/api/stats"), self._stats, "admin"),
            ("GET", re.compile(r"/api/images"), self._list_images, "admin"),
            ("GET", re.compile(r"/api/image-counts"), self._image_counts, "admin"),
            ("GET", re.compile(rf"/api/images/(?P<image_id>{_ID})"), self._get_image, "admin"),
            ("PUT", re.compile(rf"/api/images/(?P<image_id>{_ID})/review"), self._review, "admin"),
            ("PUT", re.compile(rf"/api/images/(?P<image_id>{_ID})/golden"), self._golden, "admin"),
            ("PUT", re.compile(rf"/api/images/(?P<image_id>{_ID})/exam"), self._exam, "admin"),
            ("PUT", re.compile(rf"/api/images/(?P<image_id>{_ID})/reopen"), self._reopen, "admin"),
            ("POST", re.compile(r"/api/exam/sample"), self._sample_exam, "admin"),
            ("POST", re.compile(r"/api/golden/sample"), self._sample_golden, "admin"),
            ("GET", re.compile(r"/api/jobs"), self._list_jobs, "admin"),
            ("POST", re.compile(r"/api/jobs"), self._create_job, "admin"),
            ("GET", re.compile(rf"/api/jobs/(?P<job_id>{_ID})"), self._get_job, "admin"),
            (
                "POST",
                re.compile(rf"/api/models/(?P<model_id>{_ID})/promote"),
                self._promote,
                "admin",
            ),
            (
                "POST",
                re.compile(rf"/api/models/(?P<model_id>{_ID})/choose"),
                self._choose,
                "admin",
            ),
            (
                "POST",
                re.compile(rf"/api/models/(?P<model_id>{_ID})/put-back"),
                self._put_back,
                "admin",
            ),
        ]
        catalogue = ModelCatalogue(
            deps.models,
            None if deps.releases is None else deps.releases.releases,
            deps.auto_promote,
        )
        self._routes += catalogue.routes()
        if deps.edge is not None:
            self._routes += deps.edge.routes()
            self._routes += CheckService(deps.edge).routes()
            self._routes += PassedService(deps.edge).routes()
        if deps.releases is not None:
            if deps.edge is None:
                raise ValueError("releases are offered to devices, so the edge service is needed")
            self._routes += deps.releases.routes()
        if deps.video is not None:
            self._routes += deps.video.routes()
        if deps.cameras is not None:
            if deps.edge is None:
                raise ValueError("cameras are changed by gates, so the edge service is needed")
            self._routes += deps.cameras.routes()
        if deps.agent is not None:
            if deps.edge is None:
                raise ValueError("the agent logs in as a device, so the edge service is needed")
            self._routes += deps.agent.routes()
        if deps.software is not None:
            self._routes += deps.software.routes()
        if deps.command_service is not None:
            self._routes += deps.command_service.routes()

    def handle(self, request: Request) -> Response:
        try:
            response = self._dispatch(request)
            self._after_save(request, response)
            return response
        except HttpError as error:
            return Response(error.status, {"error": error.message})
        except ValidationError as error:
            details = json.loads(error.json(include_url=False, include_context=False))
            return Response(422, {"error": "invalid request", "details": details})

    def _after_save(self, request: Request, response: Response) -> None:
        """A saved check may be the one that makes a training run worth starting."""
        if (
            self._auto_train is not None
            and request.method in ("PUT", "POST")
            and response.status == 200
            and _REVIEW_SAVED.fullmatch(request.path)
        ):
            started = self._auto_train.tick()
            if started:
                logger.info("training started by itself for %s", started)

    def _dispatch(self, request: Request) -> Response:
        path_matched = False
        for method, pattern, handler, auth in self._routes:
            match = pattern.fullmatch(request.path)
            if match is None:
                continue
            path_matched = True
            if method != request.method:
                continue
            arguments: dict[str, object] = dict(match.groupdict())
            if auth == "admin":
                self._require_token(request.headers)
            elif auth == "device":
                assert self._deps.edge is not None  # device routes exist only with the service
                arguments["device"] = self._deps.edge.authenticate(request.headers)
            return handler(request, **arguments)
        if path_matched:
            raise HttpError(405, "method not allowed")
        raise HttpError(404, "not found")

    def _require_token(self, headers: Mapping[str, str]) -> None:
        provided = headers.get("authorization", "").removeprefix("Bearer ").strip()
        if not hmac.compare_digest(provided.encode(), self._deps.token.encode()):
            logger.warning(
                "rejected request: authorization header present=%s, token length=%d (expected %d)",
                "authorization" in headers,
                len(provided),
                len(self._deps.token),
            )
            raise HttpError(401, "missing or wrong token")

    # --- images -------------------------------------------------------------------------

    def _view_of(self, record: ImageRecord) -> ImageView:
        return ImageView(
            **record.model_dump(),
            url=self._deps.signer.sign(record.uri),
            suggested_plate=suggest_plate(record.uri),
        )

    def _image_view(self, record: ImageRecord) -> dict[str, object]:
        return self._view_of(record).model_dump(mode="json")

    def _record_or_404(self, image_id: str) -> ImageRecord:
        record = self._deps.records.get(image_id)
        if record is None:
            raise HttpError(404, f"unknown image {image_id!r}")
        return record

    def _query_of(self, query: Mapping[str, str]) -> ImageQuery:
        """The filters in the address. Anything the hub does not know is refused."""
        rear = query.get("rear")
        if rear not in (None, "", "true"):
            raise HttpError(422, "rear can only be true")
        status = query.get("status") or None
        if status is not None and status not in QUEUE_NAMES:
            raise HttpError(422, f"unknown status {status!r}")
        raw_sort = query.get("sort") or None
        if raw_sort not in (None, "newest", "oldest"):
            raise HttpError(422, "sort must be newest or oldest")
        return ImageQuery(
            status=status,
            device=query.get("device"),
            rear=True if rear == "true" else None,
            q=query.get("q"),
            sort="newest" if raw_sort == "newest" else "oldest" if raw_sort == "oldest" else None,
        )

    def _list_images(self, request: Request) -> Response:
        limit = _int_query(request.query, "limit", DEFAULT_PAGE, 1, MAX_PAGE)
        offset = _int_query(request.query, "offset", 0, 0, 10_000_000)
        records = select(self._deps.records.list(), self._query_of(request.query))
        page = records[offset : offset + limit]
        # Each link is a separate call to Google; doing them side by side keeps a page quick.
        with ThreadPoolExecutor(max_workers=SIGNING_THREADS) as pool:
            items = list(pool.map(self._view_of, page))
        views = ImagePage(total=len(records), items=items)
        return Response(200, views.model_dump(mode="json"))

    def _image_counts(self, request: Request) -> Response:
        """How many images each queue holds under the filters, and every gate that has images."""
        query = self._query_of(request.query)
        records = self._deps.records.list()
        counts = QueueCounts(queues=queue_counts(records, query), devices=devices_of(records))
        return Response(200, counts.model_dump(mode="json"))

    def _get_image(self, request: Request, image_id: str) -> Response:
        record = self._record_or_404(image_id)
        query = self._query_of(request.query)
        next_to = Neighbours(previous_id=None, next_id=None, in_list=True)
        if query != ImageQuery():
            next_to = neighbours(select(self._deps.records.list(), query), image_id)
        detail = ImageDetail(**self._view_of(record).model_dump(), **next_to.model_dump())
        return Response(200, detail.model_dump(mode="json"))

    def _capture_of(self, record: ImageRecord) -> EdgeEvent | None:
        """The gate capture this picture came from, when the hub keeps captures and it exists."""
        edge = self._deps.edge
        if edge is None or record.event_id is None:
            return None
        return edge.events.get(record.event_id)

    def _review(self, request: Request, image_id: str) -> Response:
        body = ReviewBody.model_validate(request.body)
        record = self._record_or_404(image_id)
        event = self._capture_of(record)
        if body.unusable:
            return self._reject(record, body, event)
        answer = body.answer()
        check_review(event, record, answer)
        self._refuse_if_changed(record, body)
        now = self._deps.clock()
        if event is not None:
            assert self._deps.edge is not None  # a capture is found only through the service
            trace_event(record, event)
            self._deps.edge.write_capture_review(event, record, answer, now, "pictures")
        apply_answer(record, answer, now)
        self._deps.records.save(record)
        return Response(200, self._image_view(record))

    def _refuse_if_changed(self, record: ImageRecord, body: ReviewBody) -> None:
        if "expected_reviewed_at" in body.model_fields_set and (
            body.expected_reviewed_at != record.reviewed_at
        ):
            raise HttpError(409, CHANGED_ELSEWHERE)

    def _reject(self, record: ImageRecord, body: ReviewBody, event: EdgeEvent | None) -> Response:
        """No vehicle worth keeping. A picture a gate capture came from is checked, not rejected."""
        guard_exam(record)
        if event is not None:
            raise HttpError(409, "this picture came from a gate capture: say what it shows instead")
        self._refuse_if_changed(record, body)
        record.annotations = []
        record.background = False
        record.status = ReviewStatus.UNUSABLE
        record.reviewed_at = self._deps.clock()
        record.audit_pending = False
        record.plate_text, record.plate_unreadable = None, False
        record.golden = False
        record.exam = False
        self._deps.records.save(record)
        return Response(200, self._image_view(record))

    def _reopen(self, request: Request, image_id: str) -> Response:
        """Take a decision back: the image returns to the review queue with the AI's proposals.

        The capture it came from is cleared first, so a failed image write is repeated safely.
        """
        record = self._record_or_404(image_id)
        guard_exam(record)
        event = self._capture_of(record)
        if event is not None and event.review is not None:
            assert self._deps.edge is not None
            self._deps.edge.clear_capture_review(event)
        record.status = ReviewStatus.PROPOSED
        record.annotations = []
        record.golden = False
        record.exam = False
        record.audit_pending = False
        record.reviewed_at = self._deps.clock()
        self._deps.records.save(record)
        return Response(200, self._image_view(record))

    def _fresh(self) -> RecordRepository:
        fresh = self._deps.fresh_records
        assert fresh is not None  # set in __init__
        return fresh

    def _sample_golden(self, request: Request) -> Response:
        """Top the golden set up to `count` images, chosen from the human-reviewed ones."""
        body = GoldenSampleBody.model_validate(request.body or {})
        self._refuse_golden_change()
        since = self._last_training_start()
        records = self._fresh().list()
        have = sum(r.golden for r in records)
        chosen = set(choose_golden(records, max(0, body.count - have), since=since))
        for record in records:
            if record.id in chosen:
                record.golden = True
                self._deps.records.save(record)
        result = GoldenSampleResult(added=len(chosen), golden_total=have + len(chosen))
        return Response(200, result.model_dump(mode="json"))

    def _last_training_start(self) -> str | None:
        """When the newest training run began; checks made before it may have been trained on."""
        job = newest_training_job(self._deps.jobs.list())
        if job is None:
            return None
        if not job.started_at:
            raise HttpError(409, "a training job is starting; try again in a minute")
        return job.started_at

    def _refuse_golden_change(self) -> None:
        """New golden pictures change the reader's test set; its champion is not re-measured."""
        if champion_of(self._deps.models, OCR_TASK) is not None:
            raise HttpError(
                409,
                "the plate reader is in use and its score is kept for the current golden set; "
                "adding golden pictures would block every new reader until it is measured again",
            )

    def _golden(self, request: Request, image_id: str) -> Response:
        body = GoldenBody.model_validate(request.body)
        record = self._record_or_404(image_id)
        if body.golden and not record.golden:
            self._refuse_golden_change()
        if body.golden and record.status is not ReviewStatus.REVIEWED:
            raise HttpError(409, "only human-reviewed images can be part of the golden set")
        if body.golden and record.exam:
            raise HttpError(409, "this image is in the exam; take it out of the exam first")
        if body.golden and record.background:
            raise HttpError(409, "a vehicle to ignore has no plate; it cannot be golden")
        record.golden = body.golden
        self._deps.records.save(record)
        return Response(200, self._image_view(record))

    def _exam(self, request: Request, image_id: str) -> Response:
        body = ExamBody.model_validate(request.body)
        record = self._record_or_404(image_id)
        if body.exam and record.status is not ReviewStatus.REVIEWED:
            raise HttpError(409, "only human-reviewed images can be part of the exam")
        if body.exam and record.golden:
            raise HttpError(409, "this image is golden; take it out of the golden set first")
        record.exam = body.exam
        self._deps.records.save(record)
        return Response(200, self._image_view(record))

    def _sample_exam(self, request: Request) -> Response:
        """Top the exam up from checked gate captures: non-fronts, and near fronts at random."""
        body = ExamSampleBody.model_validate(request.body or {})
        records = self._fresh().list()
        have = sum(r.exam for r in records)
        since = self._last_training_start()
        chosen = set(
            choose_exam(records, non_fronts=body.non_fronts, fronts=body.fronts, since=since)
        )
        for record in records:
            if record.id in chosen:
                record.exam = True
                self._deps.records.save(record)
        result = ExamSampleResult(added=len(chosen), exam_total=have + len(chosen))
        return Response(200, result.model_dump(mode="json"))

    # --- jobs ---------------------------------------------------------------------------

    def _list_jobs(self, request: Request) -> Response:
        self._reconcile_jobs()
        jobs = self._deps.jobs.list()[:MAX_PAGE]
        return Response(200, JobPage(items=jobs).model_dump(mode="json"))

    def _get_job(self, request: Request, job_id: str) -> Response:
        job = self._deps.jobs.get(job_id)
        if job is None:
            raise HttpError(404, f"unknown job {job_id!r}")
        return Response(200, job.model_dump(mode="json"))

    def _reconcile_jobs(self) -> None:
        """Find jobs whose worker machine has disappeared and start them again, or fail them.

        Spot machines can be reclaimed by Google at any time. The worker cannot report that it
        died, so without this a lost job would stay "running" for ever and block the next one.
        """
        now = _parse_time(self._deps.clock())
        for job in self._deps.jobs.list():
            if job.status in _FINAL_STATES:
                continue
            asked = _parse_time(job.launched_at or job.created_at)
            if now - asked < LOST_WORKER_GRACE:
                continue
            try:
                if self._deps.vm_exists(job):
                    continue
            except (LaunchError, ValueError) as error:
                logger.warning("could not check the worker of job %s: %s", job.id, error)
                continue  # not knowing is not the same as the machine being gone
            self._restart_or_fail(job)

    def _restart_or_fail(self, job: JobRecord) -> None:
        stamp = self._deps.clock()
        if job.attempts >= MAX_ATTEMPTS:
            self._fail(
                job, f"the worker machine was lost {job.attempts} times (spot capacity reclaimed)"
            )
            return
        again = job.model_copy(
            update={
                "status": JobStatus.QUEUED,
                "attempts": job.attempts + 1,
                "started_at": None,
                "progress": None,
                "launched_at": stamp,
                "message": f"restarted (attempt {job.attempts + 1}): the worker machine was lost",
            }
        )
        self._deps.jobs.save(again)
        try:
            self._deps.launch(again)
        except (LaunchError, ValueError) as error:
            self._fail(again, f"could not restart after the worker machine was lost: {error}")

    def _fail(self, job: JobRecord, message: str) -> None:
        logger.warning("job %s failed: %s", job.id, message)
        failed = job.model_copy(
            update={
                "status": JobStatus.FAILED,
                "finished_at": self._deps.clock(),
                "message": message[:500],
            }
        )
        self._deps.jobs.save(failed)

    def _start_training(self, task: str) -> bool:
        """The automatic start of one model's run. False when one is going or could not start."""
        if model_type(task).train_job == "train_digits":
            kind = JobKind.TRAIN_DIGITS
            params = TrainDigitsParams().model_dump(mode="json")
        else:
            kind = JobKind.TRAIN
            params = self._train_params(TrainJobParams(task=task))
        try:
            response = self._start_job(kind, params, AUTO_TRAIN_NOTE)
        except HttpError:
            return False
        return response.status == 201

    def _live_jobs(self) -> list[JobRecord]:
        self._reconcile_jobs()
        now = _parse_time(self._deps.clock())
        return [
            job
            for job in self._deps.jobs.list()
            if job.status not in _FINAL_STATES
            and now - _parse_time(job.created_at) < STALE_JOB_AFTER
        ]

    def _blocking_job(self, kind: JobKind, params: dict[str, JsonValue]) -> JobRecord | None:
        for job in self._live_jobs():
            both_training = _is_training(kind) and _is_training(job.kind)
            if not both_training or _lane(kind, params) == _lane(job.kind, job.params):
                return job
        return None

    def _create_job(self, request: Request) -> Response:
        body = JobBody.model_validate(request.body)
        params = _PARAMS_FOR_KIND[body.kind].model_validate(body.params).model_dump(mode="json")
        if body.kind is JobKind.TRAIN:
            task = params["task"]
            trained = (
                isinstance(task, str) and known_task(task) and model_type(task).train_job == "train"
            )
            if not trained:
                raise HttpError(422, f"the hub does not train {task!r} with a finder run")
            params = self._train_params(TrainJobParams.model_validate(params))
        if body.kind is JobKind.RESCORE:
            self._check_rescore(RescoreParams.model_validate(params))
        return self._start_job(body.kind, params)

    def _check_rescore(self, params: RescoreParams) -> None:
        """Only the models the gates use can be measured again, and only their own versions."""
        if not known_task(params.task) or params.task == OCR_TASK:
            raise HttpError(422, f"the hub does not measure {params.task!r} again")
        own = {model.id for model in self._deps.models.list(params.task)}
        unknown = [model_id for model_id in params.model_ids if model_id not in own]
        if unknown:
            raise HttpError(422, f"not a version of {params.task!r}: {', '.join(unknown)}")

    def _train_params(self, params: TrainJobParams) -> dict[str, JsonValue]:
        """The hub alone decides whether a run chooses its own result. Left out when it does not,
        so a worker built before the field existed still reads the job."""
        allowed = self._deps.auto_promote and model_type(params.task).auto_promote
        data = params.model_copy(update={"auto_promote": allowed}).model_dump(mode="json")
        if not allowed:
            del data["auto_promote"]
        return data

    def _start_job(self, kind: JobKind, params: dict[str, JsonValue], note: str = "") -> Response:
        active = self._blocking_job(kind, params)
        if active is not None:
            raise HttpError(409, f"job {active.id} is still {active.status.value}")

        job = JobRecord(
            id=self._deps.new_id(),
            kind=kind,
            params=params,
            created_at=self._deps.clock(),
            launched_at=self._deps.clock(),
            message=note,
        )
        self._deps.jobs.save(job)
        try:
            worker = self._deps.launch(job)
        except (LaunchError, ValueError) as error:
            logger.warning("could not start a worker for job %s: %s", job.id, error)
            failed = job.model_copy(
                update={
                    "status": JobStatus.FAILED,
                    "finished_at": self._deps.clock(),
                    "message": f"could not start a worker: {error}"[:500],
                }
            )
            self._deps.jobs.save(failed)
            body_out = JobFailedToStart(error=str(error), job=failed)
            return Response(502, body_out.model_dump(mode="json"))
        return Response(201, JobCreated(job=job, worker=worker).model_dump(mode="json"))

    # --- models and stats ---------------------------------------------------------------

    def _refuse_while_training(self, model_id: str) -> None:
        """A run of the same model may still add a better one; a choice now could be out of date."""
        model = self._deps.models.get(model_id)
        if model is None:
            raise HttpError(404, f"unknown model {model_id!r}")
        for job in self._live_jobs():
            if job.kind is JobKind.RESCORE and job.params.get("task") == model.task:
                raise HttpError(409, "the versions are being measured again; wait for it")
        if not known_task(model.task) or model_type(model.task).train_job is None:
            return
        spec = model_type(model.task)
        lane = _lane(JobKind(spec.train_job), {"task": model.task})
        for job in self._live_jobs():
            if _is_training(job.kind) and _lane(job.kind, job.params) == lane:
                raise HttpError(409, f"a {spec.label.lower()} run is still going")

    def _promote(self, request: Request, model_id: str) -> Response:
        self._refuse_while_training(model_id)
        try:
            decision = promote_if_better(
                self._deps.models, model_id, now=self._deps.clock(), by="person"
            )
        except KeyError as error:
            raise HttpError(404, f"unknown model {model_id!r}") from error
        except ValueError as error:
            raise HttpError(409, str(error)) from error
        promotion = Promotion(promoted=decision.promote, reasons=list(decision.reasons))
        return Response(200, promotion.model_dump(mode="json"))

    def _choose(self, request: Request, model_id: str) -> Response:
        """A person's choice, with no gate. A version already chosen stays chosen."""
        self._refuse_while_training(model_id)
        try:
            choose_by_person(self._deps.models, model_id, now=self._deps.clock())
        except KeyError as error:
            raise HttpError(404, f"unknown model {model_id!r}") from error
        return Response(200, Promotion(promoted=True, reasons=[]).model_dump(mode="json"))

    def _put_back(self, request: Request, model_id: str) -> Response:
        self._refuse_while_training(model_id)
        try:
            put_back_in_use(self._deps.models, model_id, now=self._deps.clock())
        except KeyError as error:
            raise HttpError(404, f"unknown model {model_id!r}") from error
        except ValueError as error:
            raise HttpError(409, str(error)) from error
        return Response(200, Promotion(promoted=True, reasons=[]).model_dump(mode="json"))

    def _health(self, request: Request) -> Response:
        return Response(200, {"ok": True})

    def _stats(self, request: Request) -> Response:
        records = self._deps.records.list()
        stats = Stats(
            images=ImageCounts(
                total=len(records),
                plates_typed=sum(r.plate_text is not None for r in records),
                plates_unreadable=sum(r.plate_unreadable for r in records),
                by_status=dict(Counter(r.status.value for r in records)),
                golden=sum(r.golden for r in records),
                audit_pending=sum(r.audit_pending for r in records),
            ),
            jobs=self._deps.jobs.list()[:5],
        )
        return Response(200, stats.model_dump(mode="json"))


def _int_query(query: Mapping[str, str], name: str, default: int, low: int, high: int) -> int:
    raw = query.get(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as error:
        raise HttpError(422, f"{name} must be a whole number") from error
    if not low <= value <= high:
        raise HttpError(422, f"{name} must be between {low} and {high}")
    return value


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
