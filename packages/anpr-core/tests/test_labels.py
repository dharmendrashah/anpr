import pytest
from anpr_core.boxes import Box
from anpr_core.labels import Annotation, LabelFormatError, format_yolo, parse_yolo


def _ann(
    class_id: int, cx: float = 0.5, cy: float = 0.5, w: float = 0.2, h: float = 0.1
) -> Annotation:
    return Annotation(class_id=class_id, box=Box(cx=cx, cy=cy, w=w, h=h))


def test_format_writes_one_line_per_object() -> None:
    text = format_yolo([_ann(0), _ann(1, cx=0.25)])
    assert text == "0 0.500000 0.500000 0.200000 0.100000\n1 0.250000 0.500000 0.200000 0.100000\n"


def test_no_objects_gives_an_empty_file() -> None:
    assert format_yolo([]) == ""


def test_round_trip_keeps_the_boxes() -> None:
    original = [_ann(0), _ann(2, cx=0.3, cy=0.7, w=0.4, h=0.2)]
    parsed = parse_yolo(format_yolo(original))
    assert [(a.class_id, a.box) for a in parsed] == [(a.class_id, a.box) for a in original]


def test_a_box_touching_the_image_edge_survives_rounding() -> None:
    edge = _ann(0, cx=0.9, w=0.2)  # right edge is exactly 1.0
    assert parse_yolo(format_yolo([edge]))[0].box.cx == pytest.approx(0.9)


def test_blank_lines_are_ignored_and_origin_is_applied() -> None:
    parsed = parse_yolo("\n0 0.5 0.5 0.2 0.1\n   \n", origin="ai")
    assert len(parsed) == 1
    assert parsed[0].origin == "ai"


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("0 0.5 0.5 0.2", "line 1: expected 5 values"),
        ("0 0.5 0.5 0.2 0.1\nx 0.5 0.5 0.2 0.1", "line 2"),
        ("0 0.5 0.5 abc 0.1", "line 1"),
        ("0 0.95 0.5 0.2 0.1", "line 1"),  # box leaves the image
        ("-1 0.5 0.5 0.2 0.1", "line 1"),  # negative class
    ],
)
def test_bad_lines_report_their_line_number(text: str, fragment: str) -> None:
    with pytest.raises(LabelFormatError, match=fragment):
        parse_yolo(text)


def test_confidence_must_be_a_probability() -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - pydantic wraps a ValueError subclass
        Annotation(class_id=0, box=Box(cx=0.5, cy=0.5, w=0.2, h=0.1), confidence=1.5)
