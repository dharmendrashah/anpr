"""Switch to a newly released set of models without restarting the container or rebuilding it.

The hub tells the device in every heartbeat which release it should run. When that differs from
what is running, the new release is downloaded and checked, started next to the old one and
tried once on a blank picture, and only then does the gate switch to it. Any failure leaves the
old models running, is reported to the hub, and is not retried for half an hour.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from anpr_core.releases import ReleaseOffer

from anpr_edge.hub_client import AuthError, RejectedError, TransientError
from anpr_edge.modelstore import Fetcher, InstalledRelease, ModelStore, UpdateError
from anpr_edge.pipeline import FramePipeline

logger = logging.getLogger(__name__)

RETRY_AFTER_SECONDS = 1800.0
REASON_CHARS = 150


class ModelUpdater:
    def __init__(
        self,
        *,
        store: ModelStore,
        get_offer: Callable[[], ReleaseOffer | None],
        fetcher: Fetcher,
        load: Callable[[InstalledRelease], FramePipeline],
        apply: Callable[[FramePipeline], None],
        running: Callable[[], str],
        clock: Callable[[], float],
    ) -> None:
        self._store = store
        self._get_offer = get_offer
        self._fetcher = fetcher
        self._load = load  # builds the pipeline of a release and tries it out; raises if it fails
        self._apply = apply  # makes the gate use it
        self._running = running
        self._clock = clock
        self._failed: dict[str, float] = {}
        self._busy = threading.Lock()
        self._thread: threading.Thread | None = None
        self.status = ""

    def start(self, stop: threading.Event, retry_seconds: float = 30.0) -> bool:
        """Get models running at startup: the release already on disk, else wait for the hub.

        A device with no models cannot do anything, so this keeps trying until it has some or
        `stop` is set. Returns True once a release is running.
        """
        installed = self._store.current()
        if installed is not None:
            try:
                self._apply(self._load(installed))
            except Exception as error:  # a damaged installation is replaced by a fresh download
                logger.exception("the installed release %s cannot be started", installed.version)
                self.status = f"installed release {installed.version} is damaged: {_short(error)}"
            else:
                self.status = f"running {installed.version}"
                return True
        while not stop.is_set():
            if self.update() or self._running():
                return True
            logger.warning("no models yet (%s); trying again in %.0f s", self.status, retry_seconds)
            stop.wait(retry_seconds)
        return False

    def request(self, version: str | None) -> None:
        """The hub says `version` should run. Starts an update in the background if needed."""
        if version is None or version == self._running():
            return
        if not self._busy.acquire(blocking=False):
            return  # an update is already in progress
        self._thread = threading.Thread(
            target=self._run_then_release, args=(version,), name="model-update", daemon=True
        )
        self._thread.start()

    def wait(self, timeout: float = 30.0) -> None:
        thread = self._thread
        if thread is not None:
            thread.join(timeout)

    def update(self, version: str | None = None) -> bool:
        """Install and switch to the release the hub offers. True if the gate switched."""
        if not self._busy.acquire(blocking=False):
            return False
        return self._run_then_release(version)

    def _run_then_release(self, version: str | None) -> bool:
        try:
            return self._update(version)
        finally:
            self._busy.release()

    def _update(self, version: str | None) -> bool:
        if version is not None and self._recently_failed(version):
            return False
        try:
            offer = self._get_offer()
        except (TransientError, AuthError, RejectedError) as error:
            self.status = f"could not ask the hub for the release: {_short(error)}"
            return False
        if offer is None:
            self.status = "no release is published yet"
            return False
        if offer.version == self._running():
            self.status = f"running {offer.version}"
            return False
        if self._recently_failed(offer.version):
            return False
        self.status = f"downloading {offer.version}"
        try:
            installed = self._store.install(offer, self._fetcher)
            pipeline = self._load(installed)
            self._store.activate(installed)
        except UpdateError as error:
            return self._failure(offer.version, error)
        except Exception as error:  # a broken model file can fail in any library
            logger.exception("release %s could not be started", offer.version)
            return self._failure(offer.version, error)
        self._apply(pipeline)
        self.status = f"running {offer.version}"
        logger.info("now running models release %s", offer.version)
        return True

    def _failure(self, version: str, error: Exception) -> bool:
        logger.warning("update to %s failed: %s", version, error)
        self._failed[version] = self._clock()
        still = self._running() or "the previous models"
        self.status = f"update to {version} failed: {_short(error)}; still running {still}"
        return False

    def _recently_failed(self, version: str) -> bool:
        failed_at = self._failed.get(version)
        return failed_at is not None and self._clock() - failed_at < RETRY_AFTER_SECONDS


def _short(error: Exception) -> str:
    return str(error)[:REASON_CHARS] or type(error).__name__
