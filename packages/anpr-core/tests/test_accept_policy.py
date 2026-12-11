from typing import Any

import pytest
from anpr_core.accept_policy import TODAY, AcceptRule, FrameVote, accepts, vote


def frames(*reads: tuple[str, float]) -> list[FrameVote]:
    return [FrameVote(d, c) for d, c in reads]


def test_no_frames_has_no_vote() -> None:
    assert vote([]) is None


def test_the_winner_is_the_heaviest_and_confidence_is_the_winning_frames_mean() -> None:
    result = vote(frames(("1871", 0.95), ("1871", 0.93), ("1877", 0.40)))
    assert result is not None
    assert (result.digits, result.agreeing) == ("1871", 2)
    assert result.confidence == pytest.approx(0.94)


def test_a_strong_rival_caps_the_confidence_and_holds_the_pass() -> None:
    result = vote(frames(("1871", 0.9), ("1877", 0.9)))
    assert result is not None
    assert result.confidence == 0.5
    assert not accepts(result)


def test_a_looser_contested_share_lets_a_weak_rival_through() -> None:
    reads = frames(("1871", 0.95), ("1871", 0.95), ("1877", 0.6))
    strict, today = vote(reads, AcceptRule(contested_share=0.3)), vote(reads, TODAY)
    assert strict is not None
    assert today is not None
    assert strict.confidence == 0.5
    assert today.confidence == pytest.approx(0.95)


def test_a_tie_goes_to_the_larger_digit_string_so_the_answer_never_flips() -> None:
    first = vote(frames(("1111", 0.9), ("2222", 0.9)))
    second = vote(frames(("2222", 0.9), ("1111", 0.9)))
    assert first == second


def test_the_threshold_is_inclusive_and_min_agreeing_counts_frames() -> None:
    one = vote(frames(("1871", 0.85)))
    assert one is not None
    assert accepts(one)
    assert not accepts(one, AcceptRule(read_confidence=0.86))
    assert not accepts(one, AcceptRule(min_agreeing=2))
    two = vote(frames(("1871", 0.85), ("1871", 0.85)))
    assert two is not None
    assert accepts(two, AcceptRule(min_agreeing=2))


def test_a_blurry_plate_needs_more_confidence_and_an_unknown_sharpness_does_not() -> None:
    rule = AcceptRule(blurry_below=1.0, blurry_confidence=0.95)
    blurry = vote([FrameVote("1871", 0.9, 0.5)])
    sharp = vote([FrameVote("1871", 0.9, 2.0)])
    unknown = vote([FrameVote("1871", 0.9, None)])
    assert blurry is not None
    assert sharp is not None
    assert unknown is not None
    assert not accepts(blurry, rule)
    assert accepts(sharp, rule)
    assert accepts(unknown, rule)
    assert accepts(blurry, TODAY)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"read_confidence": 0.0},
        {"contested_share": 1.5},
        {"min_agreeing": 0},
        {"blurry_confidence": 2},
    ],
)
def test_a_rule_that_makes_no_sense_is_refused(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match=r"must be|above"):
        AcceptRule(**kwargs)
