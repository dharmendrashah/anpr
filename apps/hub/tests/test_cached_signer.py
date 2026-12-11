import threading

import pytest
from anpr_hub import cached_signer
from anpr_hub.cached_signer import CachedUrlSigner


class CountingSigner:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def sign(self, uri: str) -> str:
        self.calls.append(uri)
        return f"{uri}?sig={len(self.calls)}"


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def test_the_same_link_is_handed_out_until_it_is_old() -> None:
    inner, clock = CountingSigner(), Clock()
    signer = CachedUrlSigner(inner, ttl=900, clock=clock)
    first = signer.sign("gs://b/a.jpg")
    clock.t = 899
    assert signer.sign("gs://b/a.jpg") == first
    assert inner.calls == ["gs://b/a.jpg"]
    clock.t = 900
    assert signer.sign("gs://b/a.jpg") != first
    assert len(inner.calls) == 2


def test_each_file_gets_its_own_link() -> None:
    inner = CountingSigner()
    signer = CachedUrlSigner(inner, ttl=900, clock=Clock())
    assert signer.sign("gs://b/a.jpg") != signer.sign("gs://b/b.jpg")


def test_a_failed_signing_is_not_remembered() -> None:
    class Flaky:
        def __init__(self) -> None:
            self.fail = True

        def sign(self, uri: str) -> str:
            if self.fail:
                raise RuntimeError("google said no")
            return "ok"

    inner = Flaky()
    signer = CachedUrlSigner(inner, ttl=900, clock=Clock())
    with pytest.raises(RuntimeError):
        signer.sign("gs://b/a.jpg")
    inner.fail = False
    assert signer.sign("gs://b/a.jpg") == "ok"


def test_the_oldest_links_are_dropped_when_full(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(cached_signer, "MAX_LINKS", 4)
    inner, clock = CountingSigner(), Clock()
    signer = CachedUrlSigner(inner, ttl=900, clock=clock)
    for i in range(5):
        clock.t = i
        signer.sign(f"gs://b/{i}.jpg")
    assert len(inner.calls) == 5
    signer.sign("gs://b/4.jpg")  # the newest is still held
    assert len(inner.calls) == 5
    signer.sign("gs://b/0.jpg")  # the oldest was dropped
    assert len(inner.calls) == 6


def test_threads_signing_together_all_get_a_link() -> None:
    signer = CachedUrlSigner(CountingSigner(), ttl=900, clock=Clock())
    results: list[str] = []
    threads = [
        threading.Thread(target=lambda: results.append(signer.sign("gs://b/a.jpg")))
        for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == 8
