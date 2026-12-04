import pytest
from anpr_core.boxes import Box
from anpr_core.labels import Annotation
from anpr_core.records import ClassMap, ImageRecord, ReviewStatus, group_key, image_id_for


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
