import hashlib
import threading
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest
from anpr_core.edge import HeartbeatIn
from anpr_core.releases import OfferedModel, ReleaseOffer
from anpr_edge.hub_client import AuthError, HubClient, RejectedError, TransientError
from anpr_edge.modelstore import InstalledRelease, ModelStore, UpdateError
from anpr_edge.pipeline import FramePipeline
from anpr_edge.updater import RETRY_AFTER_SECONDS, ModelUpdater
from edge_support import FakeDetector, FakeReader, FakeTimer

FILES = {
    "truck_front": b"truck weights",
    "plate": b"plate weights",
    "plate_digits": b"digit weights",
}


def offer(version: str = "1.1.0", **tamper: Any) -> ReleaseOffer:
    models = {}
    for task, content in FILES.items():
        models[task] = OfferedModel(
            model_id=f"{task}-{version}",
            sha256=hashlib.sha256(content).hexdigest(),
            size_bytes=len(content),
            url=f"https://files/{task}",
        )
    for task, change in tamper.items():
        models[task] = models[task].model_copy(update=change)
    return ReleaseOffer(version=version, models=models)


class Stream:
    def __init__(self, status: int, content: bytes, fail_after: int | None = None) -> None:
        self.status_code, self._content, self._fail_after = status, content, fail_after
        self.closed = False

    def iter_content(self, chunk_size: int) -> Iterable[bytes]:
        for start in range(0, len(self._content), 4):  # tiny chunks, to exercise the loop
            if self._fail_after is not None and start >= self._fail_after:
                raise ConnectionError("connection cut")
            yield self._content[start : start + 4]

    def close(self) -> None:
        self.closed = True


class Fetch:
    def __init__(self, files: dict[str, bytes] | None = None, status: int = 200) -> None:
        self.files = files or FILES
        self.status = status
        self.fail_after: int | None = None
        self.raises: Exception | None = None
        self.streams: list[Stream] = []

    def get(self, url: str, *, stream: bool, timeout: float) -> Stream:
        assert stream is True
        assert timeout > 0
        if self.raises:
            raise self.raises
        task = url.rsplit("/", 1)[1]
        made = Stream(self.status, self.files[task], self.fail_after)
        self.streams.append(made)
        return made


# --- the files on disk ------------------------------------------------------------------------


def test_a_downloaded_release_is_checked_stored_and_then_activated(tmp_path: Path) -> None:
    store, fetch = ModelStore(tmp_path), Fetch()
    assert store.current() is None
    installed = store.install(offer(), fetch)
    assert installed.version == "1.1.0"
    assert installed.models["plate"] == "plate-1.1.0"
    assert store.current() is None  # downloaded, not yet in use
    assert store.path(installed, "plate").read_bytes() == FILES["plate"]
    store.activate(installed)
    assert store.current() == installed
    assert all(s.closed for s in fetch.streams)
    assert not (tmp_path / "incoming" / "1.1.0").exists()


@pytest.mark.parametrize(
    ("tamper", "message"),
    [
        ({"plate": {"sha256": "0" * 64}}, "checksum"),
        ({"plate": {"size_bytes": 3}}, "larger than"),
        ({"plate": {"size_bytes": 999}}, "got 13 bytes, expected 999"),
    ],
)
def test_a_file_that_does_not_match_what_the_hub_published_is_refused(
    tmp_path: Path, tamper: dict[str, Any], message: str
) -> None:
    store = ModelStore(tmp_path)
    with pytest.raises(UpdateError, match=message):
        store.install(offer(**tamper), Fetch())
    assert store.current() is None
    assert not (tmp_path / "releases" / "1.1.0").exists()
    assert not (tmp_path / "incoming" / "1.1.0").exists()  # nothing half-done is left


def test_a_download_that_fails_is_refused_and_cleaned_up(tmp_path: Path) -> None:
    store = ModelStore(tmp_path)
    with pytest.raises(UpdateError, match="HTTP 403"):
        store.install(offer(), Fetch(status=403))
    broken = Fetch()
    broken.fail_after = 4
    with pytest.raises(UpdateError, match="connection cut"):
        store.install(offer(), broken)
    unreachable = Fetch()
    unreachable.raises = TimeoutError("slow")
    with pytest.raises(UpdateError, match="slow"):
        store.install(offer(), unreachable)
    assert list((tmp_path / "releases").iterdir()) == []
    assert all(s.closed for s in broken.streams)


def test_the_new_release_replaces_the_old_one_and_only_the_previous_one_is_kept(
    tmp_path: Path,
) -> None:
    store = ModelStore(tmp_path)
    for version in ("1.0.0", "1.1.0", "1.2.0"):
        store.activate(store.install(offer(version), Fetch()))
    kept = sorted(p.name for p in (tmp_path / "releases").iterdir())
    assert kept == ["1.1.0", "1.2.0"]  # the previous one stays, for a quick way back
    current = store.current()
    assert current is not None
    assert current.version == "1.2.0"


def test_a_damaged_or_incomplete_installation_counts_as_nothing_installed(tmp_path: Path) -> None:
    store = ModelStore(tmp_path)
    (tmp_path / "current.json").write_text("{not json")
    assert store.current() is None
    installed = store.install(offer(), Fetch())
    store.activate(installed)
    store.path(installed, "plate").unlink()  # a disk problem
    assert store.current() is None


def test_installing_the_same_version_again_starts_clean(tmp_path: Path) -> None:
    store = ModelStore(tmp_path)
    store.install(offer(), Fetch())
    (tmp_path / "releases" / "1.1.0" / "stale.txt").write_text("old")
    store.install(offer(), Fetch())
    assert not (tmp_path / "releases" / "1.1.0" / "stale.txt").exists()


# --- the hub client ----------------------------------------------------------------------------


class Reply:
    def __init__(self, status: int, body: Any = None) -> None:
        self.status_code, self._body, self.text = status, body or {}, ""

    def json(self) -> Any:
        return self._body


class HubSession:
    def __init__(self, reply: Reply | Exception) -> None:
        self.reply = reply

    def _answer(self) -> Reply:
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    def post(self, url: str, *, json: Any, headers: dict[str, str], timeout: float) -> Reply:
        return self._answer()

    def get(self, url: str, *, headers: dict[str, str], timeout: float) -> Reply:
        assert url.endswith("/api/edge/release")
        assert headers == {"Authorization": "Bearer t"}
        return self._answer()

    def put(self, url: str, *, data: bytes, headers: dict[str, str], timeout: float) -> Reply:
        raise AssertionError


def test_the_heartbeat_answer_names_the_release_the_hub_wants_run() -> None:
    beat = HeartbeatIn(software_version="1")
    assert (
        HubClient(
            "https://h", "t", HubSession(Reply(200, {"ok": True, "release": "1.2.0"}))
        ).heartbeat(beat)
        == "1.2.0"
    )
    assert (
        HubClient(
            "https://h", "t", HubSession(Reply(200, {"ok": True, "release": None}))
        ).heartbeat(beat)
        is None
    )
    assert HubClient("https://h", "t", HubSession(Reply(200, {"ok": True}))).heartbeat(beat) is None
    assert (
        HubClient("https://h", "t", HubSession(Reply(200, {"release": 7}))).heartbeat(beat) is None
    )


def test_the_release_offer_is_read_or_reported_missing_or_refused() -> None:
    body = {"release": offer().model_dump(mode="json")}
    assert HubClient("https://h", "t", HubSession(Reply(200, body))).get_release() == offer()
    assert (
        HubClient("https://h", "t", HubSession(Reply(200, {"release": None}))).get_release() is None
    )
    with pytest.raises(RejectedError, match="malformed"):
        HubClient(
            "https://h", "t", HubSession(Reply(200, {"release": {"version": "1"}}))
        ).get_release()
    with pytest.raises(AuthError):
        HubClient("https://h", "t", HubSession(Reply(401))).get_release()
    with pytest.raises(TransientError):
        HubClient("https://h", "t", HubSession(ConnectionError("down"))).get_release()


# --- the updater ------------------------------------------------------------------------------


class World:
    def __init__(self, tmp_path: Path) -> None:
        self.store = ModelStore(tmp_path)
        self.fetch = Fetch()
        self.offered: ReleaseOffer | None = offer()
        self.offer_error: Exception | None = None
        self.loaded: list[str] = []
        self.load_error: Exception | None = None
        self.applied: list[FramePipeline] = []
        self.running = ""
        self.now = 1000.0
        self.updater = ModelUpdater(
            store=self.store,
            get_offer=self._offer,
            fetcher=self.fetch,
            load=self._load,
            apply=self._apply,
            running=lambda: self.running,
            clock=lambda: self.now,
        )

    def _offer(self) -> ReleaseOffer | None:
        if self.offer_error:
            raise self.offer_error
        return self.offered

    def _load(self, release: InstalledRelease) -> FramePipeline:
        assert all(p.is_file() for p in self.store.files(release).values())
        if self.load_error:
            raise self.load_error
        self.loaded.append(release.version)
        return FramePipeline(
            FakeDetector(),
            FakeDetector(),
            FakeReader(None),
            timer=FakeTimer(),
            models=release.models,
            release_version=release.version,
        )

    def _apply(self, pipeline: FramePipeline) -> None:
        self.applied.append(pipeline)
        self.running = pipeline.release_version


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def test_a_new_release_is_downloaded_tried_activated_and_switched_to(world: World) -> None:
    assert world.updater.update() is True
    assert world.loaded == ["1.1.0"]
    [pipeline] = world.applied
    assert (pipeline.release_version, pipeline.models["plate"]) == ("1.1.0", "plate-1.1.0")
    assert world.updater.status == "running 1.1.0"
    assert world.store.current() is not None  # it will be used after a restart too


def test_nothing_happens_when_the_device_already_runs_the_offered_release(world: World) -> None:
    world.running = "1.1.0"
    assert world.updater.update() is False
    assert world.applied == []
    assert world.fetch.streams == []  # nothing was downloaded
    assert world.updater.status == "running 1.1.0"


def test_a_failed_download_keeps_the_old_models_and_says_why(world: World) -> None:
    world.running = "1.0.0"
    world.offered = offer(plate={"sha256": "0" * 64})
    assert world.updater.update() is False
    assert world.applied == []
    assert world.running == "1.0.0"
    assert "update to 1.1.0 failed" in world.updater.status
    assert "checksum" in world.updater.status
    assert "still running 1.0.0" in world.updater.status


def test_models_that_cannot_be_started_are_never_switched_to_or_remembered(world: World) -> None:
    world.running = "1.0.0"
    world.load_error = RuntimeError("CUDA out of memory")
    assert world.updater.update() is False
    assert world.applied == []
    assert world.store.current() is None  # a restart will not pick the broken release up
    assert "CUDA out of memory" in world.updater.status


def test_a_failed_release_is_not_retried_at_once_but_is_after_half_an_hour(world: World) -> None:
    world.load_error = RuntimeError("bad weights")
    world.updater.update()
    world.fetch.streams.clear()
    world.updater.update()
    assert world.fetch.streams == []  # still cooling down
    world.now += RETRY_AFTER_SECONDS + 1
    world.load_error = None
    assert (
        world.updater.update() is True
    )  # the hub's release may have been fixed, or a transient fault passed


def test_a_newer_release_is_tried_even_while_an_older_failure_cools_down(world: World) -> None:
    world.load_error = RuntimeError("bad weights")
    world.updater.update()
    world.load_error = None
    world.offered = offer("1.2.0")
    assert world.updater.update() is True
    assert world.running == "1.2.0"


def test_the_hub_being_unreachable_or_having_nothing_to_offer_is_just_a_status(
    world: World,
) -> None:
    world.offer_error = TransientError("down")
    assert world.updater.update() is False
    assert "could not ask the hub" in world.updater.status
    world.offer_error = None
    world.offered = None
    assert world.updater.update() is False
    assert world.updater.status == "no release is published yet"
    assert world.applied == []


def test_a_heartbeat_naming_a_release_starts_a_background_update(world: World) -> None:
    world.updater.request("1.1.0")
    world.updater.wait()
    assert world.running == "1.1.0"


def test_a_heartbeat_with_nothing_new_does_not_start_anything(world: World) -> None:
    world.running = "1.1.0"
    world.updater.request(None)
    world.updater.request("1.1.0")
    world.updater.wait()
    assert world.fetch.streams == []


def test_only_one_update_runs_at_a_time(world: World) -> None:
    started, release = threading.Event(), threading.Event()

    def slow_offer() -> ReleaseOffer | None:
        started.set()
        assert release.wait(5)
        return world.offered

    world.updater._get_offer = slow_offer
    world.updater.request("1.1.0")
    assert started.wait(5)
    world.updater.request("1.1.0")  # a second heartbeat arrives meanwhile
    assert world.updater.update() is False  # and so does a direct call
    release.set()
    world.updater.wait()
    assert world.loaded == ["1.1.0"]  # the release was installed once


# --- starting up ------------------------------------------------------------------------------


def test_a_device_with_a_release_on_disk_starts_with_it_and_downloads_nothing(world: World) -> None:
    world.store.activate(world.store.install(offer("1.0.0"), Fetch()))
    world.fetch.streams.clear()
    assert world.updater.start(threading.Event()) is True
    assert world.running == "1.0.0"
    assert world.fetch.streams == []
    assert world.updater.status == "running 1.0.0"


def test_a_device_with_no_models_downloads_the_release_before_it_starts(world: World) -> None:
    assert world.updater.start(threading.Event()) is True
    assert world.running == "1.1.0"


def test_a_damaged_release_on_disk_is_replaced_by_a_download(world: World) -> None:
    world.store.activate(world.store.install(offer("1.0.0"), Fetch()))
    original_load = world._load

    def load_once_broken(release: InstalledRelease) -> FramePipeline:
        if release.version == "1.0.0":
            raise RuntimeError("corrupt weights")
        return original_load(release)

    world.updater._load = load_once_broken
    stop = threading.Event()
    waits: list[float] = []

    def bounded_wait(timeout: float | None = None) -> bool:
        waits.append(timeout or 0.0)
        if len(waits) >= 3:
            stop.set()  # a safety net: a mistake here must fail the test, not hang the suite
        return stop.is_set()

    stop.wait = bounded_wait  # type: ignore[method-assign]
    assert world.updater.start(stop) is True
    assert waits == []  # it downloaded at once, with no waiting
    assert world.running == "1.1.0"


def test_a_device_waits_for_the_hub_until_it_has_something_and_stops_when_asked(
    world: World,
) -> None:
    world.offered = None
    stop = threading.Event()
    waits: list[float] = []
    real_wait = stop.wait

    def wait(timeout: float | None = None) -> bool:
        waits.append(timeout or 0.0)
        if len(waits) == 2:
            world.offered = offer()  # the release appears on the hub
        return real_wait(0)

    stop.wait = wait  # type: ignore[method-assign]
    assert world.updater.start(stop, retry_seconds=7.0) is True
    assert waits == [7.0, 7.0]
    assert world.running == "1.1.0"


def test_a_device_that_is_stopped_before_it_ever_had_models_gives_up(world: World) -> None:
    world.offered = None
    stop = threading.Event()
    stop.set()
    assert world.updater.start(stop) is False
    assert world.applied == []
