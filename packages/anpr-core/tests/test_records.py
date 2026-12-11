import pytest
from anpr_core.boxes import Box
from anpr_core.labels import Annotation
from anpr_core.records import (
    ClassMap,
    ImageRecord,
    ReviewStatus,
    group_key,
    image_id_for,
    normalize_plate,
    suggest_plate,
)


def _record(status: ReviewStatus, with_box: bool) -> ImageRecord:
    box = Annotation(class_id=0, box=Box(cx=0.5, cy=0.5, w=0.2, h=0.1))
    return ImageRecord(
        id="a",
        uri="gs://b/a.jpg",
        width=100,
        height=50,
        device="wb1-right",
        group="g",
        status=status,
        annotations=[box] if with_box else [],
    )


@pytest.mark.parametrize(
    ("status", "trusted"),
    [
        (ReviewStatus.NEW, False),
        (ReviewStatus.PROPOSED, False),
        (ReviewStatus.UNUSABLE, False),
        (ReviewStatus.REVIEWED, True),
        (ReviewStatus.AUTO_ACCEPTED, True),
    ],
)
def test_only_reviewed_or_auto_accepted_images_are_trusted(
    status: ReviewStatus, trusted: bool
) -> None:
    assert (_record(status, with_box=True).training_labels() is not None) is trusted


def test_a_reviewed_image_with_no_objects_is_valid_background() -> None:
    assert _record(ReviewStatus.REVIEWED, with_box=False).training_labels() == []


def test_class_map_ids_and_names() -> None:
    classes = ClassMap(names=("plate", "truck_front"))
    assert classes.id_of("truck_front") == 1
    assert classes.name_of(0) == "plate"
    with pytest.raises(KeyError):
        classes.id_of("bus")
    with pytest.raises(KeyError):
        classes.name_of(2)


@pytest.mark.parametrize("names", [(), ("a", "a"), ("a", " ")])
def test_class_map_rejects_bad_names(names: tuple[str, ...]) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        ClassMap(names=names)


def test_image_id_is_stable_and_distinguishes_uris() -> None:
    assert image_id_for("gs://b/a.jpg") == image_id_for("gs://b/a.jpg")
    assert image_id_for("gs://b/a.jpg") != image_id_for("gs://b/b.jpg")
    assert len(image_id_for("x")) == 16


def test_crop_and_frame_of_one_detection_share_a_group() -> None:
    plate = group_key("wb1-right", "20260922_095730_241424_1858_plate.jpg")
    vehicle = group_key("wb1-right", "20260922_095730_241424_1858_vehicle.jpg")
    assert plate == vehicle == "wb1-right/20260922/1858"


def test_same_plate_on_the_same_day_shares_a_group_but_other_days_do_not() -> None:
    morning = group_key("wb1-right", "20260922_095730_241424_3404YD_plate.jpg")
    evening = group_key("wb1-right", "20260922_181530_100000_3404YD_plate.jpg")
    next_day = group_key("wb1-right", "20260923_095730_241424_3404YD_plate.jpg")
    assert morning == evening
    assert morning != next_day


def test_unrecognised_names_fall_back_to_the_file_stem() -> None:
    assert group_key("wb2-right", "frame_0001.jpg") == "wb2-right/frame_0001"


def test_records_are_not_golden_by_default() -> None:
    assert _record(ReviewStatus.REVIEWED, with_box=True).golden is False


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("1871", "1871"),
        (" 283 th ", "283TH"),
        ("625-ak", "625AK"),
        ("33173", "33173"),
        ("8392YR", "8392YR"),
    ],
)
def test_a_typed_plate_is_tidied(typed: str, expected: str) -> None:
    assert normalize_plate(typed) == expected


@pytest.mark.parametrize("bad", ["", "ABC", "AK625", "12 345 678 9", "1871!", "١٨٧١", "625AKXY"])
def test_text_that_cannot_be_a_plate_is_refused(bad: str) -> None:
    with pytest.raises(ValueError, match="digits followed by letters"):
        normalize_plate(bad)


@pytest.mark.parametrize(
    ("uri", "expected"),
    [
        (
            "gs://b/images/sohar/wb1-right/2026-12-04/20261128_061953_947445_1568MH_vehicle.jpg",
            "1568MH",
        ),
        ("gs://b/20261013_161540_393130_1871_vehicle.jpg", "1871"),
        ("gs://b/20261013_161540_393130_xx-yy_vehicle.jpg", None),
        ("gs://b/random-photo.jpg", None),
        ("gs://b/20261013_161540_vehicle.jpg", None),
    ],
)
def test_the_devices_read_is_taken_from_the_file_name_as_a_suggestion(
    uri: str, expected: str | None
) -> None:
    assert suggest_plate(uri) == expected


def test_seven_digit_plates_are_valid_everywhere_a_plate_is_checked() -> None:
    assert normalize_plate("1234567AK") == "1234567AK"
    with pytest.raises(ValueError, match="plate"):
        normalize_plate("12345678")
    record = _record(ReviewStatus.REVIEWED, True).model_copy(update={"backend_digits": "1234567"})
    assert ImageRecord.model_validate(record.model_dump()).backend_digits == "1234567"
    for bad in ("12", "12345678"):
        with pytest.raises(ValueError, match="backend_digits"):
            ImageRecord.model_validate({**record.model_dump(), "backend_digits": bad})
