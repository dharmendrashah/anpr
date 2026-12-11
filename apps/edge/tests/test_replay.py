from anpr_core.labels import Annotation
from anpr_edge.pipeline import FramePipeline
from anpr_edge.replay import MIN_AGREEMENT, Latency, latency_of, replay
from anpr_edge.types import PlateRead
from edge_support import FAR_TRUCK, ITS_PLATE, NEAR_TRUCK, FakeDetector, FakeReader, picture


def _gate(*vehicles: Annotation) -> FramePipeline:
    return FramePipeline(
        FakeDetector(*vehicles),
        FakeDetector(ITS_PLATE),
        FakeReader(PlateRead("1871", 0.9)),
    )


def test_a_gate_that_keeps_and_drops_what_the_hub_does_agrees() -> None:
    kept = replay(_gate(NEAR_TRUCK), {"a": picture(), "b": picture()}, {"a": True, "b": True})
    assert (kept.compared, kept.agreed, kept.mismatches) == (2, 2, [])
    assert kept.passed
    dropped = replay(_gate(FAR_TRUCK), {"a": picture()}, {"a": False})
    assert dropped.passed


def test_every_disagreement_is_listed_with_both_answers() -> None:
    report = replay(_gate(NEAR_TRUCK), {"a": picture(), "b": picture()}, {"a": True, "b": False})
    assert [(m.image_id, m.edge_kept, m.hub_kept) for m in report.mismatches] == [
        ("b", True, False)
    ]
    assert report.agreement == 0.5
    assert not report.passed


def test_the_pass_line_is_99_percent_and_an_empty_replay_never_passes() -> None:
    assert MIN_AGREEMENT == 0.99
    assert not replay(_gate(NEAR_TRUCK), {}, {}).passed
    pictures = {str(i): picture() for i in range(100)}
    one_wrong = {str(i): i != 0 for i in range(100)}
    assert replay(_gate(NEAR_TRUCK), pictures, one_wrong).passed  # 99 of 100
    two_wrong = {str(i): i > 1 for i in range(100)}
    assert not replay(_gate(NEAR_TRUCK), pictures, two_wrong).passed


def test_each_picture_is_timed_and_summarised() -> None:
    ticks = iter([0.0, 0.010, 0.010, 0.040])  # two pictures: 10 ms and 30 ms
    report = replay(
        _gate(NEAR_TRUCK),
        {"a": picture(), "b": picture()},
        {"a": True, "b": True},
        lambda: next(ticks),
    )
    assert report.latency == Latency(count=2, median_ms=30.0, p95_ms=30.0, max_ms=30.0)


def test_latency_of_nothing_is_none_and_p95_is_the_slow_end() -> None:
    assert latency_of([]) is None
    summary = latency_of([float(i) for i in range(1, 101)])
    assert summary is not None
    assert (summary.median_ms, summary.p95_ms, summary.max_ms) == (51.0, 95.0, 100.0)
