from anpr_core.front_exam import FrontExamResult
from anpr_core.gate import AUTO_PROMOTE_GATE, Decision, GateConfig, Metrics, decide, decide_front


def _m(
    map50_95: float,
    *,
    version: str = "g1",
    images: int = 200,
    plate: float = 0.7,
    front: float = 0.7,
) -> Metrics:
    return Metrics(
        golden_version=version,
        images=images,
        map50=0.9,
        map50_95=map50_95,
        per_class_map50_95={"plate": plate, "truck_front": front},
    )


def test_a_clear_improvement_is_promoted() -> None:
    decision = decide(_m(0.75, plate=0.76, front=0.74), _m(0.70))
    assert decision.promote
    assert decision.reasons == ()


def test_a_tiny_gain_is_not_enough() -> None:
    decision = decide(_m(0.702), _m(0.70))
    assert not decision.promote
    assert any("gain" in r for r in decision.reasons)


def test_a_regression_in_one_class_blocks_promotion_even_if_the_average_improves() -> None:
    decision = decide(_m(0.75, plate=0.85, front=0.60), _m(0.70, plate=0.70, front=0.70))
    assert not decision.promote
    assert any("truck_front" in r for r in decision.reasons)


def test_different_golden_sets_cannot_be_compared() -> None:
    decision = decide(_m(0.80, version="g2"), _m(0.70, version="g1"))
    assert not decision.promote
    assert any("different golden sets" in r for r in decision.reasons)


def test_a_small_golden_set_blocks_promotion() -> None:
    decision = decide(_m(0.80, images=40), _m(0.70, images=40))
    assert not decision.promote
    assert any("at least" in r for r in decision.reasons)


def test_different_class_sets_block_promotion() -> None:
    candidate = Metrics(
        golden_version="g1", images=200, map50=0.9, map50_95=0.8, per_class_map50_95={"plate": 0.8}
    )
    decision = decide(candidate, _m(0.70))
    assert not decision.promote
    assert any("same kinds of object" in r for r in decision.reasons)


def test_every_failed_rule_is_reported() -> None:
    decision = decide(_m(0.69, version="g2", images=10), _m(0.70))
    assert len(decision.reasons) >= 3


def test_thresholds_can_be_tuned() -> None:
    config = GateConfig(min_images=10, min_gain=0.0, max_class_regression=0.5)
    assert decide(_m(0.70, images=10), _m(0.70, images=10), config).promote


def test_the_stricter_bar_needs_twice_the_gain_and_a_larger_golden_set() -> None:
    assert decide(
        _m(0.707, images=150), _m(0.70, images=150)
    ).promote  # +0.007 passes the usual bar
    assert not decide(_m(0.707, images=150), _m(0.70, images=150), AUTO_PROMOTE_GATE).promote
    assert not decide(_m(0.72, images=120), _m(0.70, images=120), AUTO_PROMOTE_GATE).promote
    assert decide(_m(0.72, images=150), _m(0.70, images=150), AUTO_PROMOTE_GATE).promote


def _front_exam(*, passed: bool = True) -> FrontExamResult:
    return FrontExamResult(
        false_fronts=25,
        fixed=20 if passed else 2,
        still_accepted=5,
        newly_accepted=0,
        p_value=0.001,
        near_fronts=160,
        lost=0,
        loss_upper_bound=0.02,
        champion_reproduces=1.0,
        rejected_set=30,
        rejected_set_newly_accepted=0,
        decidable=True,
        passed=passed,
        fleet_ready=False,
        still_accepted_upper_bound=0.4,
        reasons=[] if passed else ["fixed 2 of 25; at least a third needed"],
    )


def _golden(
    front: float, *, rear: float | None = None, version: str = "g1", images: int = 200
) -> Metrics:
    classes = {"truck_front": front}
    if rear is not None:
        classes["rear_side"] = rear
    return Metrics(
        golden_version=version,
        images=images,
        map50=0.9,
        map50_95=front,
        per_class_map50_95=classes,
    )


def _front(
    candidate: Metrics,
    champion: Metrics,
    exam: FrontExamResult | None = None,
    ref: str | None = "front-v1 vs old",
) -> Decision:
    return decide_front(candidate, champion, "old", exam or _front_exam(), ref)


def test_a_two_class_front_finder_that_passes_the_exam_is_chosen_without_a_golden_gain() -> None:
    decision = _front(_golden(0.91, rear=0.0), _golden(0.92))
    assert decision.promote
    assert decision.reasons == ()


def test_the_extra_class_is_not_compared_because_the_golden_set_has_none_of_it() -> None:
    assert _front(_golden(0.92, rear=0.0), _golden(0.92)).promote


def test_the_front_getting_worse_on_the_golden_set_blocks_the_choice() -> None:
    decision = _front(_golden(0.85, rear=0.5), _golden(0.92))
    assert not decision.promote
    assert any("truck_front" in r and "worse" in r for r in decision.reasons)


def test_a_failed_front_exam_blocks_the_choice_and_says_why() -> None:
    decision = _front(_golden(0.92, rear=0.5), _golden(0.92), _front_exam(passed=False))
    assert not decision.promote
    assert any("front exam" in r and "a third" in r for r in decision.reasons)


def test_no_front_exam_blocks_the_choice() -> None:
    decision = decide_front(_golden(0.92), _golden(0.92), "old", None, None)
    assert decision.reasons == ("the front exam has not been run on this model",)


def test_an_exam_run_against_another_chosen_model_does_not_count() -> None:
    decision = _front(_golden(0.92), _golden(0.92), ref="front-v1 vs somebody-else")
    assert not decision.promote
    assert any("different chosen model" in r for r in decision.reasons)


def test_the_front_finder_is_still_compared_on_the_same_golden_set_and_enough_pictures() -> None:
    different = _front(_golden(0.92, version="g2"), _golden(0.92))
    small = _front(_golden(0.92, images=40), _golden(0.92, images=40))
    assert any("different golden sets" in r for r in different.reasons)
    assert any("at least" in r for r in small.reasons)


def test_two_models_that_do_not_both_find_the_front_cannot_be_compared() -> None:
    only_plates = Metrics(
        golden_version="g1", images=200, map50=0.9, map50_95=0.9, per_class_map50_95={"plate": 0.9}
    )
    decision = _front(only_plates, _golden(0.92))
    assert not decision.promote
    assert any("both find the front" in r for r in decision.reasons)
