import pytest
import sample_live_golden as tool
from anpr_core.boxes import Box
from anpr_core.labels import Annotation
from anpr_core.records import ImageRecord, ReviewStatus


def _boxes() -> list[Annotation]:
    box = Box(cx=0.5, cy=0.5, w=0.2, h=0.2)
    return [Annotation(class_id=0, box=box), Annotation(class_id=1, box=box)]


def _rec(
    name: str,
    device: str = "gate-a",
    hour_utc: int = 8,  # 12:00 in Oman, daytime
    **changes: object,
) -> ImageRecord:
    record = ImageRecord(
        id=name,
        uri=f"gs://b/{name}.jpg",
        width=10,
        height=10,
        device=device,
        group=name,
        status=ReviewStatus.REVIEWED,
        event_id=f"e-{name}",
        captured_at=f"2026-12-10T{hour_utc:02d}:00:00Z",
        annotations=_boxes(),
    )
    return record.model_copy(update=changes)


def test_it_takes_the_same_number_for_each_gate_and_period() -> None:
    records = [
        _rec(f"{device}-{when}-{n}", device, hour)
        for device in ("gate-a", "gate-b")
        for when, hour in (("day", 8), ("night", 20))
        for n in range(6)
    ]
    chosen = tool.pick_live_golden(records, 3)
    assert {cell: len(ids) for cell, ids in chosen.items()} == {
        ("gate-a", "day"): 3,
        ("gate-a", "night"): 3,
        ("gate-b", "day"): 3,
        ("gate-b", "night"): 3,
    }


def test_the_choice_does_not_depend_on_the_order() -> None:
    records = [_rec(f"p{n}", hour_utc=n) for n in range(20)]
    assert tool.pick_live_golden(records, 4) == tool.pick_live_golden(records[::-1], 4)


@pytest.mark.parametrize(
    "changes",
    [
        {"status": ReviewStatus.AUTO_ACCEPTED},
        {"status": ReviewStatus.PROPOSED},
        {"event_id": None},
        {"golden": True},
        {"exam": True},
        {"background": True},
        {"annotations": []},
    ],
)
def test_a_picture_that_is_not_a_checked_live_capture_with_both_boxes_is_not_taken(
    changes: dict[str, object],
) -> None:
    assert tool.pick_live_golden([_rec("x").model_copy(update=changes)], 5) == {}


def test_one_picture_per_vehicle() -> None:
    records = [_rec(f"x{n}").model_copy(update={"group": "truck-1"}) for n in range(5)]
    chosen = tool.pick_live_golden(records, 5)
    assert sum(len(ids) for ids in chosen.values()) == 1


def test_a_picture_with_no_time_is_not_taken() -> None:
    record = _rec("x").model_copy(update={"captured_at": None})
    assert tool.pick_live_golden([record], 5) == {}


def test_a_count_below_one_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    assert tool.main(["--per-cell", "0"]) == 2
    assert "at least 1" in capsys.readouterr().err
