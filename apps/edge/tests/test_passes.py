import pytest
from anpr_core.accept_policy import AcceptRule
from anpr_core.edge import MAX_FRAMES, EdgeDecision
from anpr_edge.passes import MAX_PICTURES, PassSettings, PassTracker
from anpr_edge.types import Observation, PlateRead
from edge_support import ITS_PLATE, NEAR_TRUCK, at, picture

SETTINGS = PassSettings(gap_seconds=2.0, max_seconds=10.0)


def obs(
    seconds: float,
    digits: str | None = "1871",
    confidence: float = 0.93,
    *,
    sharp: float = 1.8,
    plate: bool = True,
    others: int = 0,
    area: float = 0.25,
) -> Observation:
    return Observation(
        camera_id="cam-1",
        captured_at=at(seconds),
        frame=picture(64, 48),
        detections=(NEAR_TRUCK, ITS_PLATE) if plate else (NEAR_TRUCK,),
        vehicle_area=area,
        other_vehicles=others,
        plate_seen=plate,
        read=PlateRead(digits, confidence) if digits else None,
        plate_sharpness=sharp if plate else None,
        processing_ms=300,
    )


def _pass(tracker: PassTracker, *observations: Observation) -> None:
    for o in observations:
        assert tracker.add(o) is None


def test_one_pass_gives_one_judgement_when_the_vehicle_leaves() -> None:
    tracker = PassTracker(SETTINGS)
    _pass(tracker, obs(0), obs(0.2), obs(0.4), obs(0.6))
    assert tracker.tick(at(1.5)) is None  # a short gap: the vehicle may still be there
    judgement = tracker.tick(at(2.7))
    assert judgement is not None
    assert (judgement.decision, judgement.digits) == (EdgeDecision.READ, "1871")
    assert (judgement.frames_seen, judgement.agreeing_frames) == (4, 4)
    assert tracker.tick(at(9)) is None  # and it is not reported twice
    assert not tracker.active


def test_a_pass_seen_in_too_few_frames_is_ignored_and_the_next_one_is_not() -> None:
    tracker = PassTracker(PassSettings(min_frames=3))
    _pass(tracker, obs(0), obs(0.3))  # a rear driving by
    assert tracker.tick(at(3)) is None
    assert not tracker.active
    _pass(tracker, obs(10), obs(10.3), obs(10.6))  # a front that stops
    judgement = tracker.tick(at(13))
    assert judgement is not None
    assert judgement.frames_seen == 3


def test_the_end_of_the_stream_also_drops_a_pass_seen_in_too_few_frames() -> None:
    tracker = PassTracker(PassSettings(min_frames=3))
    _pass(tracker, obs(0), obs(0.3))
    assert tracker.finish() is None


def test_the_frames_vote_and_one_blurred_outlier_does_not_spoil_the_pass() -> None:
    """Regression idea: scaling by agreement share would have held this pass."""
    tracker = PassTracker(SETTINGS)
    _pass(
        tracker,
        obs(0, "1871", 0.95),
        obs(0.2, "1871", 0.94),
        obs(0.4, "1877", 0.40),
        obs(0.6, "1871", 0.96),
        obs(0.8, "1871", 0.95),
        obs(1.0, "1871", 0.93),
    )
    judgement = tracker.finish()
    assert judgement is not None
    assert judgement.digits == "1871"
    assert judgement.agreeing_frames == 5
    assert judgement.ocr_confidence == pytest.approx((0.95 + 0.94 + 0.96 + 0.95 + 0.93) / 5)
    assert judgement.decision is EdgeDecision.READ


def test_the_rule_in_the_settings_decides_whether_a_read_is_used() -> None:
    strict = PassSettings(rule=AcceptRule(min_agreeing=3))
    for frames, expected in ((2, EdgeDecision.HELD), (3, EdgeDecision.READ)):
        tracker = PassTracker(strict)
        _pass(tracker, *[obs(0.2 * i) for i in range(frames)])
        judgement = tracker.finish()
        assert judgement is not None
        assert judgement.decision is expected
        assert judgement.digits == "1871"  # held, but still reported for a person to see


def test_a_blurry_plate_is_held_under_a_blur_rule_and_a_sharp_one_is_read() -> None:
    blur_rule = PassSettings(rule=AcceptRule(blurry_below=1.0, blurry_confidence=0.95))
    for sharp, expected in ((0.4, EdgeDecision.HELD), (2.0, EdgeDecision.READ)):
        tracker = PassTracker(blur_rule)
        _pass(tracker, obs(0, confidence=0.9, sharp=sharp), obs(0.2, confidence=0.9, sharp=sharp))
        judgement = tracker.finish()
        assert judgement is not None
        assert judgement.decision is expected


def test_a_split_vote_is_contested_and_held() -> None:
    tracker = PassTracker(SETTINGS)
    _pass(
        tracker,
        obs(0, "1871", 0.95),
        obs(0.2, "1877", 0.94),
        obs(0.4, "1871", 0.93),
        obs(0.6, "1877", 0.95),
    )
    judgement = tracker.finish()
    assert judgement is not None
    assert judgement.decision is EdgeDecision.HELD
    assert judgement.ocr_confidence == pytest.approx(0.5)  # capped: two readings are equally likely


def test_a_rival_reading_with_little_weight_does_not_contest() -> None:
    tracker = PassTracker(SETTINGS)
    _pass(
        tracker,
        obs(0, "1871", 0.9),
        obs(0.2, "1871", 0.9),
        obs(0.4, "1871", 0.9),
        obs(0.6, "1877", 0.8),
    )
    judgement = tracker.finish()
    assert judgement is not None
    assert judgement.decision is EdgeDecision.READ  # 0.8 against 2.7 is not a contest


def test_a_confident_enough_read_is_used_an_unsure_one_is_held() -> None:
    sure, unsure = PassTracker(SETTINGS), PassTracker(SETTINGS)
    _pass(sure, obs(0, confidence=0.85))
    _pass(unsure, obs(0, confidence=0.84))
    assert sure.finish().decision is EdgeDecision.READ  # type: ignore[union-attr]
    held = unsure.finish()
    assert held is not None
    assert (held.decision, held.digits) == (
        EdgeDecision.HELD,
        "1871",
    )  # the read is kept for review


def test_a_vehicle_whose_plate_was_never_found_is_a_no_plate_pass() -> None:
    tracker = PassTracker(SETTINGS)
    _pass(tracker, obs(0, None, plate=False), obs(0.3, None, plate=False))
    judgement = tracker.finish()
    assert judgement is not None
    assert (judgement.decision, judgement.digits, judgement.ocr_confidence) == (
        EdgeDecision.NO_PLATE,
        None,
        None,
    )
    assert judgement.agreeing_frames == 0


def test_a_plate_that_was_seen_but_never_read_is_held_not_no_plate() -> None:
    tracker = PassTracker(SETTINGS)
    _pass(tracker, obs(0, None, plate=True, sharp=0.4))
    judgement = tracker.finish()
    assert judgement is not None
    assert judgement.decision is EdgeDecision.HELD
    assert judgement.digits is None


def test_the_picture_is_the_sharpest_frame_of_the_winning_read() -> None:
    tracker = PassTracker(SETTINGS)
    best = obs(0.4, "1871", 0.95, sharp=2.2)
    _pass(
        tracker,
        obs(0, "1871", 0.9, sharp=1.0),
        best,
        obs(0.8, "1871", 0.92, sharp=1.5),
        obs(1.0, "1877", 0.99, sharp=3.0),
    )  # sharper, but a losing reading
    judgement = tracker.finish()
    assert judgement is not None
    assert judgement.captured_at == best.captured_at
    assert judgement.image is best.frame
    assert judgement.plate_sharpness == 2.2


def test_other_vehicles_are_counted_as_the_most_seen_at_once() -> None:
    tracker = PassTracker(SETTINGS)
    _pass(tracker, obs(0, others=0), obs(0.2, others=2), obs(0.4, others=1))
    assert tracker.finish().other_vehicles == 2  # type: ignore[union-attr]


def test_a_vehicle_that_stays_is_reported_once_then_ignored_until_it_leaves() -> None:
    tracker = PassTracker(PassSettings(gap_seconds=2.0, max_seconds=5.0))
    _pass(tracker, obs(0), obs(1.5), obs(3), obs(4.5))
    first = tracker.add(obs(5.5))
    assert first is not None  # reported when the limit is reached, while it is still there
    assert tracker.add(obs(7)) is None
    assert tracker.add(obs(8.5)) is None
    assert tracker.tick(at(9.5)) is None
    assert tracker.tick(at(11.5)) is None  # it left: nothing more to report
    _pass(tracker, obs(30))  # the next vehicle starts a fresh pass
    assert tracker.tick(at(33)) is not None


def test_when_the_stream_ends_what_is_pending_is_reported() -> None:
    tracker = PassTracker(SETTINGS)
    assert tracker.finish() is None  # nothing in progress
    _pass(tracker, obs(0))
    assert tracker.finish() is not None
    assert tracker.finish() is None


def test_ticks_without_a_vehicle_do_nothing() -> None:
    tracker = PassTracker(SETTINGS)
    assert tracker.tick(at(100)) is None


def test_only_a_few_pictures_are_kept_in_memory_per_pass() -> None:
    tracker = PassTracker(SETTINGS)
    for n in range(MAX_PICTURES + 6):
        assert tracker.add(obs(n * 0.1, f"{1000 + n}", 0.5 + n / 100)) is None
    assert len(tracker._pictures) == MAX_PICTURES
    judgement = tracker.finish()
    assert judgement is not None
    assert judgement.frames_seen == MAX_PICTURES + 6  # every frame still counted


def test_a_long_gap_between_two_vehicle_frames_is_two_passes_not_one() -> None:
    """Regression L30: only an empty frame used to close a pass, so a replay of photos taken
    days apart (or a device that fell behind) merged different vehicles into one event."""
    tracker = PassTracker(SETTINGS)
    _pass(tracker, obs(0, "1871"), obs(0.5, "1871"))
    first = tracker.add(obs(3600, "9252"))  # an hour later, with no empty frame in between
    assert first is not None
    assert (first.digits, first.frames_seen) == ("1871", 2)
    second = tracker.finish()
    assert second is not None
    assert (second.digits, second.frames_seen) == ("9252", 1)


def test_a_vehicle_that_stayed_past_the_limit_is_not_reported_again_after_a_gap() -> None:
    tracker = PassTracker(PassSettings(gap_seconds=2.0, max_seconds=5.0))
    _pass(tracker, obs(0), obs(1.5), obs(3), obs(4.5))
    assert tracker.add(obs(5.5)) is not None  # reported while still there
    assert tracker.add(obs(100)) is None  # a gap: the old pass closes silently, a new one starts
    assert tracker.finish() is not None  # and the new vehicle is reported on its own


def test_every_frame_read_is_kept_in_order_with_its_time_since_the_first_frame() -> None:
    tracker = PassTracker(SETTINGS)
    _pass(
        tracker,
        obs(0, "1871", 0.95, sharp=2.0),
        obs(0.2, None, plate=False),
        obs(0.5, "1877", 0.40, sharp=0.7),
    )
    judgement = tracker.tick(at(3.0))
    assert judgement is not None
    assert [(f.t_ms, f.digits, f.confidence, f.sharpness) for f in judgement.frames] == [
        (0, "1871", 0.95, 2.0),
        (200, None, None, None),
        (500, "1877", 0.40, 0.7),
    ]


def test_the_frame_log_is_capped_and_a_wild_sharpness_cannot_break_the_event() -> None:
    tracker = PassTracker(SETTINGS)
    _pass(tracker, *[obs(n * 0.1, sharp=99.0) for n in range(MAX_FRAMES + 5)])
    judgement = tracker.tick(at(20.0))
    assert judgement is not None
    assert len(judgement.frames) == MAX_FRAMES
    assert judgement.frames_seen == MAX_FRAMES + 5  # the counts still cover every frame
    assert {f.sharpness for f in judgement.frames} == {50.0}


def test_a_new_pass_starts_a_new_frame_log() -> None:
    tracker = PassTracker(SETTINGS)
    _pass(tracker, obs(0), obs(0.2))
    assert tracker.tick(at(3.0)) is not None
    _pass(tracker, obs(10, "2222"))
    judgement = tracker.tick(at(14.0))
    assert judgement is not None
    assert [(f.t_ms, f.digits) for f in judgement.frames] == [(0, "2222")]


def test_each_logged_frame_carries_how_big_the_kept_front_was() -> None:
    tracker = PassTracker(SETTINGS)
    _pass(tracker, obs(0, area=0.04), obs(0.2, area=0.2))
    judgement = tracker.tick(at(3.0))
    assert judgement is not None
    assert [f.front_area for f in judgement.frames] == [0.04, 0.2]
