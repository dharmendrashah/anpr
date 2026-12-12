import pytest
from anpr_core.boxes import Box
from anpr_core.labels import Annotation
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.splits import (
    AUTO_ACCEPTED_IN_VAL,
    TOUCHES_GOLDEN,
    assign_splits,
    choose_front_exam,
    choose_golden,
    place_records,
)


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


def _seen(
    rec_id: str,
    group: str,
    *,
    digits: str | None = None,
    status: ReviewStatus = ReviewStatus.REVIEWED,
    device: str = "d",
    captured: str | None = None,
) -> ImageRecord:
    return _rec(rec_id, group, status).model_copy(
        update={"plate_text": digits, "device": device, "captured_at": captured}
    )


def test_one_truck_on_two_days_and_two_gates_gets_one_split() -> None:
    records = []
    for n in range(40):
        digits = str(1000 + n)
        records += [
            _seen(f"{n}-mon", f"gate-a/20261201/{digits}", digits=digits),
            _seen(f"{n}-tue", f"gate-a/20261202/{digits}", digits=digits),
            _seen(f"{n}-other-gate", f"gate-b/20261203/{digits}", digits=digits),
        ]
    result = assign_splits(records)
    for n in range(40):
        assert len({result[f"{n}-mon"], result[f"{n}-tue"], result[f"{n}-other-gate"]}) == 1
    assert {"train", "val"} <= set(result.values())


def test_pictures_without_digits_keep_their_own_group() -> None:
    records = [_seen(f"{n}", f"g{n}") for n in range(200)]
    assert assign_splits(records) == assign_splits(records[::-1])
    assert sum(s == "val" for s in assign_splits(records).values()) > 0


def test_a_picture_of_a_golden_truck_on_another_day_is_left_out() -> None:
    records = [
        _seen("gold", "d/20261201/5555", digits="5555"),
        _seen("same-plate", "d/20261209/5555", digits="5555"),
        _seen("stranger", "d/20261209/7777", digits="7777"),
    ]
    placed = place_records(records, golden_ids=["gold"])
    assert placed["gold"].split == "golden"
    assert placed["same-plate"] == ("excluded", TOUCHES_GOLDEN)
    assert placed["stranger"].split in ("train", "val")


def test_a_picture_at_the_same_gate_within_ten_minutes_of_golden_is_left_out() -> None:
    records = [
        _seen("gold", "d/a", captured="2026-12-01T10:00:00+00:00"),
        _seen("near", "d/b", captured="2026-12-01T10:05:00+00:00"),
        _seen("later", "d/c", captured="2026-12-01T10:30:00+00:00"),
        _seen("elsewhere", "e/d", device="e", captured="2026-12-01T10:01:00+00:00"),
    ]
    placed = place_records(records, golden_ids=["gold"])
    assert placed["near"].reason == TOUCHES_GOLDEN
    assert placed["later"].reason == ""
    assert placed["elsewhere"].reason == ""


def test_validation_never_holds_an_auto_accepted_picture() -> None:
    records = []
    for n in range(300):
        records.append(_seen(f"h{n}", f"v{n}"))
        records.append(_seen(f"a{n}", f"v{n}", digits=None, status=ReviewStatus.AUTO_ACCEPTED))
    placed = place_records(records)
    assert not [i for i, p in placed.items() if p.split == "val" and i.startswith("a")]
    left_out = [i for i, p in placed.items() if p.reason == AUTO_ACCEPTED_IN_VAL]
    assert left_out
    assert all(i.startswith("a") for i in left_out)
    assert {placed[i].split for i in left_out} == {"excluded"}


def test_a_vehicle_with_only_auto_accepted_pictures_trains() -> None:
    records = [_seen(f"a{n}", f"v{n}", status=ReviewStatus.AUTO_ACCEPTED) for n in range(300)]
    placed = place_records(records)
    assert {p.split for p in placed.values()} == {"train"}


def test_an_auto_accepted_picture_of_a_human_checked_truck_follows_the_truck() -> None:
    records = [
        _seen("human", "d/20261201/4444", digits="4444"),
        _seen("auto", "d/20261202/4444", status=ReviewStatus.AUTO_ACCEPTED).model_copy(
            update={"backend_digits": "4444"}
        ),
    ]
    placed = place_records(records)
    assert placed["human"].split in ("train", "val")
    assert placed["auto"].split in (placed["human"].split, "excluded")


def _front_rec(
    rec_id: str, *, background: bool = False, near: bool | None = None, exam: bool = False
) -> ImageRecord:
    return _rec(rec_id, rec_id).model_copy(
        update={
            "event_id": f"e-{rec_id}",
            "background": background,
            "near_enough": near,
            "exam": exam,
        }
    )


def test_a_front_exam_is_picked_by_what_the_chosen_finder_decides_and_is_repeatable() -> None:
    records = (
        [_front_rec(f"f{i}", background=True) for i in range(6)]
        + [_front_rec(f"r{i}", background=True) for i in range(6)]
        + [_front_rec(f"n{i}", near=True) for i in range(6)]
        + [_front_rec("far", near=False), _front_rec("unseen", background=True)]
    )
    kept = {r.id: not r.id.startswith("r") for r in records if r.id != "unseen"}
    pick = choose_front_exam(records, kept, false_fronts=3, rejected=2, near_fronts=4)
    assert len(pick.false_fronts) == 3
    assert all(i.startswith("f") for i in pick.false_fronts)
    assert len(pick.rejected) == 2
    assert all(i.startswith("r") for i in pick.rejected)
    assert len(pick.near_fronts) == 4
    assert all(i.startswith("n") for i in pick.near_fronts)
    assert (
        choose_front_exam(list(reversed(records)), kept, false_fronts=3, rejected=2, near_fronts=4)
        == pick
    )


def test_a_front_exam_counts_the_pictures_already_in_it_and_skips_golden_and_unreviewed() -> None:
    records = [_front_rec(f"f{i}", background=True) for i in range(4)]
    records.append(_front_rec("old", background=True, exam=True))
    records.append(_front_rec("gold", background=True).model_copy(update={"golden": True}))
    records.append(
        _front_rec("wait", background=True).model_copy(update={"status": ReviewStatus.PROPOSED})
    )
    kept = {r.id: True for r in records}
    pick = choose_front_exam(records, kept, false_fronts=3, rejected=0, near_fronts=0)
    assert len(pick.false_fronts) == 2
    assert not {"old", "gold", "wait"} & set(pick.false_fronts)


def test_a_front_exam_takes_one_picture_per_truck() -> None:
    twin = _front_rec("b", background=True).model_copy(update={"group": "a"})
    records = [_front_rec("a", background=True), twin]
    pick = choose_front_exam(
        records, {"a": True, "b": True}, false_fronts=2, rejected=0, near_fronts=0
    )
    assert len(pick.false_fronts) == 1


def test_a_front_exam_refuses_a_negative_count() -> None:
    with pytest.raises(ValueError, match="negative"):
        choose_front_exam([], {}, false_fronts=-1)


def test_a_golden_picture_stays_golden_when_its_truck_is_also_in_the_exam() -> None:
    golden = _rec("g", "truck")
    exam = _rec("x", "truck").model_copy(update={"exam": True})
    other = _rec("o", "truck")
    placed = place_records([golden, exam, other], golden_ids=["g"])
    assert placed["g"].split == "golden"
    assert placed["x"].split == "excluded"
    assert placed["o"].split == "excluded"


def test_the_front_exam_may_share_a_truck_with_a_golden_picture() -> None:
    golden = _front_rec("g", background=True).model_copy(update={"golden": True, "group": "t"})
    twin = _front_rec("a", background=True).model_copy(update={"group": "t"})
    pick = choose_front_exam(
        [golden, twin], {"g": True, "a": True}, false_fronts=2, rejected=0, near_fronts=0
    )
    assert pick.false_fronts == ["a"]
