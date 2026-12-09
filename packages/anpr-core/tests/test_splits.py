import pytest
from anpr_core.boxes import Box
from anpr_core.labels import Annotation
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.splits import assign_splits, choose_golden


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


def _reviewed(name: str, device: str, group: str, *, golden: bool = False) -> ImageRecord:
    return ImageRecord(
        id=name,
        uri=f"gs://b/{name}.jpg",
        width=10,
        height=10,
        device=device,
        group=group,
        status=ReviewStatus.REVIEWED,
        golden=golden,
    )


def test_the_golden_choice_is_one_image_per_vehicle() -> None:
    records = [_reviewed(f"{g}-{n}", "d1", g) for g in ("a", "b", "c") for n in (1, 2, 3)]
    chosen = choose_golden(records, 10)
    assert len(chosen) == 3
    assert len({next(r.group for r in records if r.id == i) for i in chosen}) == 3


def test_every_device_is_represented_before_one_is_repeated() -> None:
    records = [_reviewed(f"r{n}", "right", f"gr{n}") for n in range(20)]
    records += [_reviewed(f"l{n}", "left", f"gl{n}") for n in range(3)]
    chosen = set(choose_golden(records, 6))
    assert sum(i.startswith("l") for i in chosen) == 3  # all three left-camera images were taken


def test_only_human_reviewed_images_can_be_golden() -> None:
    auto = _reviewed("auto", "d", "g1").model_copy(update={"status": ReviewStatus.AUTO_ACCEPTED})
    rejected = _reviewed("rej", "d", "g2").model_copy(update={"status": ReviewStatus.UNUSABLE})
    assert choose_golden([auto, rejected], 5) == []


def test_asking_again_tops_up_without_repeating_a_vehicle() -> None:
    records = [_reviewed("k1", "d", "g1", golden=True), _reviewed("k2", "d", "g1")]
    records += [_reviewed(f"x{n}", "d", f"gx{n}") for n in range(4)]
    chosen = choose_golden(records, 3)
    assert "k2" not in chosen  # same vehicle as an existing golden image
    assert len(chosen) == 3


def test_the_golden_choice_is_repeatable_and_leaves_no_leak() -> None:
    records = [_reviewed(f"i{n}", "d", f"g{n % 12}") for n in range(60)]
    first = choose_golden(records, 5)
    assert first == choose_golden(list(reversed(records)), 5)
    chosen_records = [r.model_copy(update={"golden": r.id in first}) for r in records]
    splits = assign_splits(chosen_records, golden_ids=first)
    assert {splits[i] for i in first} == {"golden"}  # accepted by the split rules as they are


def test_a_negative_count_is_refused() -> None:
    with pytest.raises(ValueError, match="negative"):
        choose_golden([], -1)


def test_a_background_example_is_never_picked_for_the_golden_set() -> None:
    """Regression idea: a rear marked "not a front" is reviewed with no boxes, so it looked like
    any other reviewed image, and the exam would have contained pictures with nothing to find."""
    from anpr_core.splits import choose_golden

    real = _rec("real", "dev1/20261209/1871")
    rear = _rec("rear", "dev1/20261209/3762")
    rear.background = True
    assert choose_golden([real, rear], 5) == ["real"]
