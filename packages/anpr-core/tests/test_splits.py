import pytest
from anpr_core.boxes import Box
from anpr_core.labels import Annotation
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.splits import assign_splits


def _rec(rec_id: str, group: str, status: ReviewStatus = ReviewStatus.REVIEWED) -> ImageRecord:
    return ImageRecord(
        id=rec_id,
        uri=f"gs://b/{rec_id}.jpg",
        width=100,
        height=100,
        device="d",
        group=group,
        status=status,
        annotations=[Annotation(class_id=0, box=Box(cx=0.5, cy=0.5, w=0.2, h=0.2))],
    )


def test_images_of_one_group_always_share_a_split() -> None:
    records = [_rec(f"{g}-{i}", g) for g in ("a", "b", "c", "d", "e", "f") for i in range(3)]
    result = assign_splits(records)
    for group in ("a", "b", "c", "d", "e", "f"):
        assert len({result[f"{group}-{i}"] for i in range(3)}) == 1


def test_assignment_is_deterministic() -> None:
    records = [_rec(str(i), f"g{i}") for i in range(50)]
    assert assign_splits(records) == assign_splits(list(reversed(records)))


def test_adding_images_never_moves_existing_ones() -> None:
    first = [_rec(str(i), f"g{i}") for i in range(100)]
    before = assign_splits(first)
    after = assign_splits(first + [_rec(f"n{i}", f"new{i}") for i in range(100)])
    assert all(after[i] == split for i, split in before.items())


def test_validation_share_is_close_to_the_requested_fraction() -> None:
    records = [_rec(str(i), f"g{i}") for i in range(2000)]
    result = assign_splits(records, val_fraction=0.15)
    share = sum(1 for s in result.values() if s == "val") / len(records)
    assert share == pytest.approx(0.15, abs=0.03)


def test_golden_group_is_held_out_and_its_siblings_are_excluded() -> None:
    records = [_rec("g1", "vehicle-1"), _rec("sibling", "vehicle-1"), _rec("other", "vehicle-2")]
    result = assign_splits(records, golden_ids=["g1"])
    assert result["g1"] == "golden"
    assert result["sibling"] == "excluded"  # same vehicle must not leak into training
    assert result["other"] in ("train", "val")


def test_golden_images_must_be_human_reviewed() -> None:
    records = [_rec("g1", "v1", ReviewStatus.AUTO_ACCEPTED)]
    with pytest.raises(ValueError, match="human-reviewed"):
        assign_splits(records, golden_ids=["g1"])


def test_unknown_golden_id_is_an_error() -> None:
    with pytest.raises(ValueError, match="not found"):
        assign_splits([_rec("a", "g")], golden_ids=["missing"])


def test_untrusted_images_are_excluded() -> None:
    result = assign_splits(
        [_rec("a", "g1", ReviewStatus.PROPOSED), _rec("b", "g2", ReviewStatus.NEW)]
    )
    assert set(result.values()) == {"excluded"}


def test_auto_accepted_images_can_be_used_for_training() -> None:
    assert assign_splits([_rec("a", "g1", ReviewStatus.AUTO_ACCEPTED)])["a"] in ("train", "val")


@pytest.mark.parametrize("fraction", [0.0, 1.0, -0.1, 1.5])
def test_val_fraction_must_be_strictly_between_zero_and_one(fraction: float) -> None:
    with pytest.raises(ValueError, match="val_fraction"):
        assign_splits([], val_fraction=fraction)
