import pytest
from anpr_core.accept_policy import TODAY, AcceptRule, FrameVote
from anpr_core.accept_replay import (
    NAMED_RULES,
    ReplayPass,
    RuleResult,
    band_of,
    passes_from_events,
    replay,
    reproduction,
    typed_digits,
)
from anpr_core.edge import CaptureOutcome, CaptureReview, EdgeDecision, EdgeEvent, FrameRead
from anpr_core.records import ImageRecord


def make(
    name: str,
    truth: str,
    *reads: tuple[str, float],
    sharp: tuple[float, ...] = (1.0,),
    logged: tuple[str | None, bool] = (None, False),
) -> ReplayPass:
    return ReplayPass(
        id=name,
        device="gate-1",
        reads=tuple(FrameVote(d, c) for d, c in reads),
        truth=truth,
        frame_sharpness=sharp,
        logged_digits=logged[0],
        logged_accepted=logged[1],
    )


PASSES = [
    make("right", "1871", ("1871", 0.95), ("1871", 0.95)),
    make("wrong", "1871", ("1877", 0.9), ("1877", 0.9)),
    make("weak", "1871", ("1871", 0.6)),
    make("nothing", "1871"),
]


def result(rule: AcceptRule, passes: list[ReplayPass] = PASSES) -> RuleResult:
    return replay(passes, {"r": rule})[0]


def test_coverage_accuracy_and_the_bound_follow_from_the_decisions() -> None:
    total = result(TODAY).total
    assert (total.passes, total.accepted, total.wrong, total.correct) == (4, 2, 1, 1)
    assert total.coverage == 0.5
    assert total.accuracy == 0.5
    assert total.wrong_upper_bound is not None
    assert total.wrong_upper_bound > 0.5


def test_a_stricter_rule_accepts_fewer_and_never_more() -> None:
    today = result(TODAY).total
    strict = result(AcceptRule(read_confidence=0.99)).total
    assert strict.accepted == 0
    assert strict.accepted <= today.accepted
    assert strict.accuracy is None
    assert strict.wrong_upper_bound is None


def test_an_accepted_pass_with_the_wrong_digits_is_counted_wrong() -> None:
    only = [make("w", "1871", ("1877", 0.99))]
    assert result(TODAY, only).total.wrong == 1


def test_the_tallies_split_by_blur_and_add_up_to_the_total() -> None:
    passes = [
        make("a", "1", ("1", 0.95), sharp=(0.3, 0.4)),
        make("b", "1", ("2", 0.95), sharp=(1.0,)),
        make("c", "1", ("1", 0.95), sharp=(2.5,)),
        make("d", "1", ("1", 0.95), sharp=()),
    ]
    r = result(TODAY, passes)
    assert {b: t.passes for b, t in r.by_band.items()} == {
        "blurry": 1,
        "middle": 1,
        "sharp": 1,
        "unknown": 1,
    }
    assert r.by_band["middle"].wrong == 1
    assert sum(t.accepted for t in r.by_band.values()) == r.total.accepted
    assert [band_of(p) for p in passes] == ["blurry", "middle", "sharp", "unknown"]


def test_the_named_rules_include_today_and_it_comes_first() -> None:
    assert next(iter(NAMED_RULES.values())) == TODAY
    assert len(replay(PASSES, NAMED_RULES)) == len(NAMED_RULES)


def test_todays_rule_reproduces_what_the_gate_decided_and_flags_a_log_that_does_not() -> None:
    same = make("s", "1", ("1", 0.95), logged=("1", True))
    held = make("h", "1", ("1", 0.5), logged=("1", False))
    different = make("d", "1", ("1", 0.95), logged=("1", False))
    assert reproduction([same, held, different]) == (2, 3)
    assert reproduction([]) == (0, 0)


@pytest.mark.parametrize(
    ("text", "digits"),
    [("5681DS", "5681"), ("283", "283"), ("DS5681", None), ("", None), (None, None)],
)
def test_typed_digits_are_the_leading_digits(text: str | None, digits: str | None) -> None:
    assert typed_digits(text) == digits


def checked(
    name: str,
    outcome: CaptureOutcome,
    plate: str | None,
    *,
    frames: bool = True,
    image_id: str | None = None,
) -> EdgeEvent:
    return EdgeEvent(
        id=name,
        device_id="gate-1",
        gate="WB01",
        camera_id="c",
        captured_at="2026-12-09T10:00:00Z",
        decision=EdgeDecision.READ,
        digits="1871",
        frames=[
            FrameRead(t_ms=0, digits="1871", confidence=0.9, sharpness=1.0),
            FrameRead(t_ms=200, digits=None, confidence=None, sharpness=0.5),
        ]
        if frames
        else [],
        review=CaptureReview(outcome=outcome, checked_at="t", plate=plate, image_id=image_id),
    )


def test_only_checked_passes_with_frames_and_a_typed_plate_become_truth() -> None:
    record = ImageRecord(
        id="img",
        uri="gs://b/x.jpg",
        width=1,
        height=1,
        device="gate-1",
        group="g",
        plate_text="1871DS",
    )
    events = [
        checked("typed-on-image", CaptureOutcome.CORRECTED, "9999", image_id="img"),
        checked("typed-on-check", CaptureOutcome.RIGHT, "1871"),
        checked("no-plate", CaptureOutcome.RIGHT, None),
        checked("not-front", CaptureOutcome.NOT_FRONT, "1871"),
        checked("unreadable", CaptureOutcome.UNREADABLE, None),
        checked("no-frames", CaptureOutcome.RIGHT, "1871", frames=False),
    ]
    events.append(events[0].model_copy(update={"id": "unchecked", "review": None}))
    found = passes_from_events(events, {"img": record})
    assert [p.id for p in found] == ["typed-on-image", "typed-on-check"]
    assert [p.truth for p in found] == ["1871", "1871"]  # the image's text wins, digits only
    first = found[0]
    assert first.reads == (FrameVote("1871", 0.9, 1.0),)  # a frame with no read is not a vote
    assert first.frame_sharpness == (1.0, 0.5)
    assert (first.logged_digits, first.logged_accepted) == ("1871", True)
