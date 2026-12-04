import pytest
from anpr_core.boxes import Box
from anpr_core.labels import Annotation
from anpr_core.triage import can_auto_accept, is_audit_sample, review_priority


def _p(confidence: float | None) -> Annotation:
    return Annotation(
        class_id=0, box=Box(cx=0.5, cy=0.5, w=0.2, h=0.2), confidence=confidence, origin="ai"
    )


def test_least_confident_box_sets_the_priority() -> None:
    assert review_priority([_p(0.95), _p(0.4)]) == pytest.approx(0.6)


def test_unsure_images_come_before_sure_ones_and_before_empty_ones() -> None:
    unsure, sure, empty = (
        review_priority([_p(0.2)]),
        review_priority([_p(0.99)]),
        review_priority([]),
    )
    assert unsure > empty > sure


def test_a_box_without_confidence_counts_as_completely_unsure() -> None:
    assert review_priority([_p(None)]) == 1.0


def test_auto_accept_needs_every_box_above_the_threshold() -> None:
    assert can_auto_accept([_p(0.95), _p(0.91)], min_confidence=0.9)
    assert not can_auto_accept([_p(0.95), _p(0.85)], min_confidence=0.9)


def test_an_image_with_no_boxes_is_never_auto_accepted() -> None:
    assert not can_auto_accept([])


def test_a_box_without_confidence_is_never_auto_accepted() -> None:
    assert not can_auto_accept([_p(None)])


@pytest.mark.parametrize("threshold", [0.0, -0.2, 1.1])
def test_auto_accept_threshold_is_validated(threshold: float) -> None:
    with pytest.raises(ValueError, match="min_confidence"):
        can_auto_accept([_p(0.9)], min_confidence=threshold)


def test_audit_sampling_is_stable_and_respects_the_extremes() -> None:
    ids = [f"img{i}" for i in range(1000)]
    assert [is_audit_sample(i, fraction=0.1) for i in ids] == [
        is_audit_sample(i, fraction=0.1) for i in ids
    ]
    assert not any(is_audit_sample(i, fraction=0.0) for i in ids)
    assert all(is_audit_sample(i, fraction=1.0) for i in ids)
    share = sum(is_audit_sample(i, fraction=0.1) for i in ids) / len(ids)
    assert share == pytest.approx(0.1, abs=0.03)


def test_audit_fraction_is_validated() -> None:
    with pytest.raises(ValueError, match="fraction"):
        is_audit_sample("x", fraction=1.5)
