from anpr_core.gate import AUTO_PROMOTE_GATE, GateConfig, Metrics, decide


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
