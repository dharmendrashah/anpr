from anpr_core.boxes import Box
from anpr_core.exam import ExamKeys, leaks_exam, negative_pool
from anpr_core.labels import Annotation
from anpr_core.ocr import assign_ocr_splits
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.splits import assign_splits, choose_exam, choose_golden


def _rec(
    name: str,
    *,
    group: str | None = None,
    exam: bool = False,
    text: str | None = None,
    backend: str | None = None,
    event: str | None = None,
    background: bool = False,
    near: bool | None = None,
) -> ImageRecord:
    return ImageRecord(
        id=name,
        uri=f"gs://b/{name}.jpg",
        width=100,
        height=100,
        device="d",
        group=group or name,
        status=ReviewStatus.REVIEWED,
        annotations=[Annotation(class_id=0, box=Box(cx=0.5, cy=0.5, w=0.2, h=0.1))],
        exam=exam,
        plate_text=text,
        backend_digits=backend,
        event_id=event or f"ev-{name}",
        background=background,
        near_enough=near,
    )


def test_an_exam_image_its_truck_and_its_plate_are_all_kept_away() -> None:
    records = [
        _rec("exam", group="truck-1", exam=True, text="4471AK"),
        _rec("same-truck", group="truck-1"),
        _rec("same-plate-typed", text="4471TH"),
        _rec("same-plate-backend", backend="4471"),
        _rec("other", text="9000AK"),
    ]
    keys = ExamKeys(records)
    assert [r.id for r in records if keys.touches(r)] == [
        "exam",
        "same-truck",
        "same-plate-typed",
        "same-plate-backend",
    ]


def test_an_exam_image_with_only_a_backend_read_still_guards_its_plate() -> None:
    records = [_rec("exam", exam=True, backend="5566"), _rec("again", text="5566AK")]
    assert leaks_exam(records, ["again", "exam"]) == ["again", "exam"]


def test_nothing_is_flagged_when_there_is_no_exam() -> None:
    records = [_rec(f"r{k}", text=f"{1000 + k}AK") for k in range(5)]
    assert leaks_exam(records, [r.id for r in records]) == []


def test_the_detector_split_excludes_the_exam() -> None:
    records = [_rec(f"i{k}") for k in range(60)]
    records[7] = _rec("i007", exam=True)
    records.append(_rec("sibling", group="i007"))
    result = assign_splits(records)
    assert result["i007"] == "excluded"
    assert result["sibling"] == "excluded"
    assert sum(v != "excluded" for v in result.values()) == 59


def test_an_exam_image_can_never_be_golden_or_trained_on() -> None:
    records = [_rec(f"i{k}") for k in range(30)]
    records[3] = records[3].model_copy(update={"exam": True, "golden": True})
    assert assign_splits(records, golden_ids=["i3"])["i3"] == "excluded"


def test_the_reading_split_excludes_the_exam_and_its_plate_number() -> None:
    records = [_rec(f"p{k}", text=f"{1000 + k}AK") for k in range(40)]
    records[4] = _rec("p4", exam=True, text="1004AK")
    records.append(_rec("again", text="1004WA"))
    result = assign_ocr_splits(records)
    assert result["p4"] == "excluded"
    assert result["again"] == "excluded"
    assert all(v != "excluded" for k, v in result.items() if k not in ("p4", "again"))


def _checked(non_fronts: int, fronts: int) -> list[ImageRecord]:
    return [
        *[_rec(f"nf{k}", background=True) for k in range(non_fronts)],
        *[_rec(f"f{k}", near=True) for k in range(fronts)],
        *[_rec(f"far{k}", near=False) for k in range(10)],
    ]


def test_the_exam_takes_the_wanted_numbers_of_non_fronts_and_near_fronts() -> None:
    records = _checked(40, 200)
    chosen = set(choose_exam(records, non_fronts=25, fronts=160))
    assert sum(i.startswith("nf") for i in chosen) == 25
    assert sum(i.startswith("f") and not i.startswith("far") for i in chosen) == 160
    assert not any(i.startswith("far") for i in chosen)  # too far to read is not an exam front


def test_choosing_the_exam_twice_gives_the_same_images_and_a_top_up_adds_only_the_gap() -> None:
    records = _checked(40, 50)
    first = choose_exam(records, non_fronts=10, fronts=20)
    assert first == choose_exam(list(reversed(records)), non_fronts=10, fronts=20)
    marked = [r.model_copy(update={"exam": r.id in first}) for r in records]
    assert choose_exam(marked, non_fronts=10, fronts=20) == []
    more = choose_exam(marked, non_fronts=12, fronts=20)
    assert len(more) == 2
    assert set(more).isdisjoint(first)


def test_golden_unchecked_imported_and_already_taken_trucks_are_never_chosen() -> None:
    records = [
        _rec("golden", near=True).model_copy(update={"golden": True}),
        _rec("import", near=True).model_copy(update={"event_id": None}),
        _rec("unchecked", near=True).model_copy(update={"status": ReviewStatus.NEW}),
        _rec("in-exam", group="truck", near=True).model_copy(update={"exam": True}),
        _rec("same-truck", group="truck", near=True),
        _rec("ok", near=True),
    ]
    assert choose_exam(records, non_fronts=0, fronts=10) == ["ok"]


def test_one_truck_gives_one_exam_image() -> None:
    records = [_rec(f"x{k}", group="one-truck", near=True) for k in range(5)]
    assert len(choose_exam(records, non_fronts=0, fronts=5)) == 1


def test_the_golden_sample_never_takes_an_exam_image() -> None:
    records = [_rec(f"g{k}") for k in range(10)]
    records[0] = records[0].model_copy(update={"exam": True})
    assert "g0" not in choose_golden(records, 10)


def test_the_negative_pool_counts_not_fronts_that_do_not_touch_the_exam() -> None:
    records = [
        _rec("exam_rear", exam=True, background=True, group="t1"),
        _rec("same_truck_rear", background=True, group="t1"),
        _rec("rear_a", background=True),
        _rec("rear_b", background=True),
        _rec("a_front", near=True),
    ]
    assert negative_pool(records) == 2
    assert negative_pool([]) == 0
