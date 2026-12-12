import pytest
from anpr_core.edge import (
    CaptureOutcome,
    CaptureReview,
    EdgeDecision,
    EdgeEvent,
    Timings,
    Verification,
    VerificationStatus,
)
from anpr_core.passed import percentile, summarise


def event(
    event_id: str,
    status: VerificationStatus | None = VerificationStatus.VERIFIED,
    match: str = "ALL_DIGITS",
    matched: str = "1871",
    models: dict[str, str] | None = None,
    timings: Timings | None = None,
    review: CaptureReview | None = None,
) -> EdgeEvent:
    return EdgeEvent(
        id=event_id,
        device_id="d1",
        gate="G1",
        camera_id="cam1",
        captured_at="2026-12-04T10:00:00Z",
        decision=EdgeDecision.READ,
        digits="1871",
        verification=None
        if status is None
        else Verification(status=status, match_type=match, matched_value=matched),
        models={"truck_front": "f1", "plate": "p1", "plate_digits": "d1"}
        if models is None
        else models,
        timings=timings,
        review=review,
    )


def times(vehicle: int | None, total: int | None = 100) -> Timings:
    return Timings(vehicle_ms=vehicle, plate_ms=10, ocr_ms=20, backend_ms=50, total_ms=total)


@pytest.mark.parametrize(
    ("values", "percent", "want"),
    [
        ([], 50, None),
        ([7], 50, 7),
        ([7], 95, 7),
        ([1, 2], 50, 1),
        ([1, 2], 95, 2),
        (list(range(1, 21)), 95, 19),
        (list(range(1, 22)), 95, 20),
        (list(range(100, 0, -1)), 95, 95),
        ([5, 5, 5, 9], 50, 5),
        ([5, 5, 5, 9], 100, 9),
    ],
)
def test_percentile_is_nearest_rank(values: list[int], percent: int, want: int | None) -> None:
    assert percentile(values, percent) == want


@pytest.mark.parametrize("percent", [0, 101, -5])
def test_percentile_refuses_a_bad_percent(percent: int) -> None:
    with pytest.raises(ValueError, match="percent"):
        percentile([1], percent)


def test_percentile_does_not_drift_on_a_float_edge() -> None:
    assert percentile(list(range(1, 11)), 70) == 7


def test_exact_and_partial_matches_are_counted_apart() -> None:
    got = summarise(
        [
            event("a"),
            event("b"),
            event("c", match="FIRST_3_DIGITS", matched="187"),
            event("d", match="FULL_VEHICLE_NUMBER", matched="OM 1871"),
            event("e", status=VerificationStatus.NOT_FOUND),
            event("f", status=VerificationStatus.REJECTED),
            event("g", status=VerificationStatus.ERROR),
            event("h", status=VerificationStatus.SKIPPED),
            event("i", status=None),
        ]
    )
    assert (got.captures, got.answered, got.exact, got.partial, got.no_answer) == (9, 6, 2, 2, 3)


def test_a_model_row_counts_answers_and_exact_matches() -> None:
    got = summarise(
        [
            event("a", models={"plate": "p1"}, timings=times(40)),
            event("b", models={"plate": "p1"}, status=VerificationStatus.NOT_FOUND),
            event(
                "c", models={"plate": "p2"}, match="LAST_3_DIGITS", matched="871", timings=times(40)
            ),
        ]
    )
    rows = {(m.task, m.model_id): (m.answered, m.exact, m.times.n) for m in got.models}
    assert rows == {("plate", "p1"): (2, 1, 1), ("plate", "p2"): (1, 0, 1)}
    assert all(m.exact <= m.answered for m in got.models)


def test_only_the_three_timed_tasks_get_rows_and_empty_models_still_count() -> None:
    got = summarise(
        [
            event("a", models={"plate_ocr": "x", "truck_front": "f1"}, timings=times(40)),
            event("b", models={}, timings=times(60)),
        ]
    )
    assert [(m.task, m.model_id) for m in got.models] == [("truck_front", "f1")]
    assert got.steps.whole.n == 2


def test_models_come_in_task_order() -> None:
    got = summarise([event("a")])
    assert [m.task for m in got.models] == ["truck_front", "plate", "plate_digits"]


def test_a_missing_timing_is_left_out_not_counted_as_zero() -> None:
    got = summarise(
        [
            event("a", timings=times(40)),
            event("b", timings=times(None)),
            event("c", timings=None),
            event("d", timings=times(80)),
        ]
    )
    assert got.steps.vehicle.n == 2
    assert got.steps.vehicle.median_ms == 40
    assert got.steps.whole.n == 3
    assert got.models[0].times.n == 2


def test_times_are_taken_from_passed_captures_only() -> None:
    got = summarise(
        [
            event("a", timings=times(40)),
            event("b", status=VerificationStatus.NOT_FOUND, timings=times(900)),
        ]
    )
    assert got.steps.vehicle.p95_ms == 40


def test_an_empty_period_has_no_numbers() -> None:
    got = summarise([])
    assert (got.captures, got.answered, got.exact, got.models) == (0, 0, 0, [])
    assert got.steps.whole == got.steps.whole.model_copy(
        update={"n": 0, "median_ms": None, "p95_ms": None}
    )


def test_checked_exact_matches_say_how_many_were_not_a_front() -> None:
    def review(outcome: CaptureOutcome) -> CaptureReview:
        return CaptureReview(outcome=outcome, checked_at="2026-12-04T11:00:00Z")

    got = summarise(
        [
            event("a", review=review(CaptureOutcome.RIGHT)),
            event("b", review=review(CaptureOutcome.NOT_FRONT)),
            event("c"),
            event(
                "d", status=VerificationStatus.NOT_FOUND, review=review(CaptureOutcome.NOT_FRONT)
            ),
        ]
    )
    assert (got.checked, got.checked_not_front) == (2, 1)
