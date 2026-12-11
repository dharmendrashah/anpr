import pytest
from anpr_core.boxes import Box
from anpr_core.front_exam import ExamItem, score_front_exam, sign_test_p
from anpr_core.front_rules import TRUCK_FRONT, VEHICLE_CONF, accept_front
from anpr_core.labels import Annotation


def _items(
    false_fronts: int = 24,
    fixed: int = 12,
    near: int = 160,
    lost: int = 0,
    rejected: int = 30,
    rejected_newly: int = 0,
) -> list[ExamItem]:
    items = [
        ExamItem(
            id=f"ff{k}", truth="non_front", champion_accepts=True, candidate_accepts=k >= fixed
        )
        for k in range(false_fronts)
    ]
    items += [
        ExamItem(
            id=f"nf{k}", truth="near_front", champion_accepts=True, candidate_accepts=k >= lost
        )
        for k in range(near)
    ]
    items += [
        ExamItem(
            id=f"rj{k}",
            truth="non_front",
            champion_accepts=False,
            candidate_accepts=k < rejected_newly,
            source="rejected",
        )
        for k in range(rejected)
    ]
    return items


@pytest.mark.parametrize(
    ("fixed", "broken", "p"),
    [
        (7, 0, 0.015625),
        (9, 1, 0.021484375),
        (5, 0, 0.0625),
        (3, 3, 1.0),
        (0, 0, 1.0),
        (2, 8, 0.109375),
    ],
)
def test_the_sign_test_gives_the_exact_p_value(fixed: int, broken: int, p: float) -> None:
    assert sign_test_p(fixed, broken) == pytest.approx(p)


def test_a_candidate_that_fixes_half_and_loses_nothing_passes() -> None:
    result = score_front_exam(_items())
    assert (result.false_fronts, result.fixed, result.still_accepted) == (24, 12, 12)
    assert result.p_value == pytest.approx(2 * 1 / 2**12)
    assert result.loss_upper_bound == pytest.approx(0.01855, abs=1e-4)
    assert result.passed is True
    assert result.reasons == []
    assert result.fleet_ready is False  # fleet needs 60 false fronts


def test_fewer_than_21_false_fronts_is_not_decidable() -> None:
    result = score_front_exam(_items(false_fronts=20, fixed=20))
    assert (result.decidable, result.passed) == (False, False)
    assert "at least 21" in result.reasons[0]


def test_it_must_fix_at_least_a_third_rounded_up() -> None:
    assert score_front_exam(_items(false_fronts=25, fixed=8)).passed is False
    assert score_front_exam(_items(false_fronts=25, fixed=9)).passed is True


def test_one_lost_near_front_passes_at_160_and_two_fail() -> None:
    assert score_front_exam(_items(lost=1)).passed is True
    two = score_front_exam(_items(lost=2))
    assert two.passed is False
    assert "near fronts lost" in two.reasons[0]


def test_fewer_than_160_near_fronts_cannot_pass() -> None:
    result = score_front_exam(_items(near=159))
    assert result.passed is False
    assert "at least 160" in result.reasons[0]


def test_the_rejected_set_needs_30_and_may_newly_accept_one() -> None:
    assert score_front_exam(_items(rejected=29)).passed is False
    assert score_front_exam(_items(rejected_newly=1)).passed is True
    two = score_front_exam(_items(rejected_newly=2))
    assert two.passed is False
    assert two.rejected_set_newly_accepted == 2


def test_a_candidate_that_only_adds_false_fronts_has_no_fixes_and_fails() -> None:
    result = score_front_exam(_items(fixed=0))
    assert (result.fixed, result.passed) == (0, False)


def test_fleet_release_needs_60_false_fronts_and_at_most_a_quarter_still_accepted() -> None:
    fleet = score_front_exam(_items(false_fronts=60, fixed=51))  # 9 still accepted
    assert fleet.still_accepted_upper_bound == pytest.approx(0.2472, abs=1e-3)
    assert fleet.fleet_ready is True
    too_many = score_front_exam(_items(false_fronts=60, fixed=50))  # 10 still accepted
    assert too_many.passed is True
    assert too_many.fleet_ready is False


def test_a_champion_that_does_not_reproduce_its_own_gate_accepts_fails_the_scorer() -> None:
    items = _items(near=160)
    misses = [i for i in items if i.id in ("nf0", "nf1")]
    items = [i.model_copy(update={"champion_accepts": False}) if i in misses else i for i in items]
    result = score_front_exam(items)
    assert result.champion_reproduces == pytest.approx(182 / 184)
    assert result.passed is False
    assert any("does not match the gate" in r for r in result.reasons)
    assert score_front_exam(_items()).champion_reproduces == 1.0


def test_an_empty_exam_is_not_decidable_and_does_not_crash() -> None:
    result = score_front_exam([])
    assert (result.passed, result.decidable, result.p_value) == (False, False, None)


def _truck(conf: float, w: float) -> Annotation:
    return Annotation(
        class_id=TRUCK_FRONT, box=Box(cx=0.5, cy=0.5, w=w, h=w), confidence=conf, origin="ai"
    )


def test_a_front_counts_when_its_score_clears_the_threshold_and_it_is_the_largest() -> None:
    near, far = _truck(0.9, 0.5), _truck(0.95, 0.1)
    assert accept_front([far, near]) is near
    assert accept_front([_truck(VEHICLE_CONF - 0.01, 0.5)]) is None
    assert accept_front([_truck(0.4, 0.5)], threshold=0.3) is not None
    assert accept_front([_truck(0.9, 0.1)]) is None  # 1% of the frame: too far
    assert accept_front([]) is None
