"""The model files on the device's disk, and how a downloaded release becomes the one in use.

Layout under the models folder:

    releases/<version>/<task>.pt   the files of one release (this and the previous one are kept)
    current.json                   which release is in use, written last and by renaming

A release is downloaded into a temporary folder, every file is checked against the size and
SHA-256 the hub published, and only then is it moved into place. So a cut connection or a power
cut can leave rubbish behind but never a half-installed release that would be used.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
from collections.abc import Iterable
from pathlib import Path
from typing import Protocol

from anpr_core.releases import ReleaseOffer
from pydantic import BaseModel, ValidationError

logger = logging.getLogger(__name__)

CHUNK = 1024 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 120.0


class UpdateError(RuntimeError):
    """A release could not be installed or started. The previous one stays in use."""


class StreamResponse(Protocol):
    @property
    def status_code(self) -> int: ...

    def iter_content(self, chunk_size: int) -> Iterable[bytes]: ...

    def close(self) -> None: ...


class Fetcher(Protocol):
    """The part of a `requests` session used to download a file."""

    def get(self, url: str, *, stream: bool, timeout: float) -> StreamResponse: ...


class InstalledRelease(BaseModel):
    version: str
    models: dict[str, str]  # task -> the model id the hub knows it by


class ModelStore:
    def __init__(self, root: Path) -> None:
        self._root = root
        self._releases = root / "releases"
        self._incoming = root / "incoming"
        self._releases.mkdir(parents=True, exist_ok=True)

    def path(self, release: InstalledRelease, task: str) -> Path:
        return self._releases / release.version / f"{task}.pt"

    def files(self, release: InstalledRelease) -> dict[str, Path]:
        return {task: self.path(release, task) for task in release.models}

    def current(self) -> InstalledRelease | None:
        """The release in use, or None when there is none or it is damaged."""
        try:
            installed = InstalledRelease.model_validate_json(
                (self._root / "current.json").read_text()
            )
        except FileNotFoundError:
            return None
        except (OSError, ValidationError, ValueError) as error:
            logger.warning("current.json cannot be used: %s", error)
            return None
        missing = [t for t, p in self.files(installed).items() if not p.is_file()]
        if missing:
            logger.warning("release %s is missing files for %s", installed.version, missing)
            return None
        return installed

    def install(self, offer: ReleaseOffer, fetcher: Fetcher) -> InstalledRelease:
        """Download and check every file. Nothing is in use until `activate`."""
        staging = self._incoming / offer.version
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        try:
            for task, model in offer.models.items():
                self._download(fetcher, task, model.url, model.sha256, model.size_bytes, staging)
            target = self._releases / offer.version
            shutil.rmtree(target, ignore_errors=True)
            os.replace(staging, target)
        except OSError as error:
            raise UpdateError(f"could not store release {offer.version}: {error}") from error
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        return InstalledRelease(
            version=offer.version, models={t: m.model_id for t, m in offer.models.items()}
        )

    def activate(self, release: InstalledRelease) -> None:
        previous = self.current()
        staged = self._root / "current.json.tmp"
        staged.write_text(release.model_dump_json())
        os.replace(staged, self._root / "current.json")
        keep = {release.version} | ({previous.version} if previous else set())
        for folder in self._releases.iterdir():
            if folder.name not in keep:
                shutil.rmtree(folder, ignore_errors=True)

    def _download(
        self, fetcher: Fetcher, task: str, url: str, sha256: str, size: int, folder: Path
    ) -> None:
        try:
            response = fetcher.get(url, stream=True, timeout=DOWNLOAD_TIMEOUT_SECONDS)
        except OSError as error:
            raise UpdateError(f"{task}: download failed: {error}") from error
        try:
            if response.status_code != 200:
                raise UpdateError(f"{task}: download answered HTTP {response.status_code}")
            digest, received = hashlib.sha256(), 0
            with (folder / f"{task}.pt").open("wb") as out:
                for chunk in response.iter_content(CHUNK):
                    received += len(chunk)
                    if received > size:
                        raise UpdateError(
                            f"{task}: the file is larger than the {size} bytes announced"
                        )
                    digest.update(chunk)
                    out.write(chunk)
        except OSError as error:
            raise UpdateError(f"{task}: download failed: {error}") from error
        finally:
            response.close()
        if received != size:
            raise UpdateError(f"{task}: got {received} bytes, expected {size}")
        if digest.hexdigest() != sha256:
            raise UpdateError(f"{task}: the file does not match its checksum")
