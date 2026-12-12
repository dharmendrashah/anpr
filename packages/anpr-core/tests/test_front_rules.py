from anpr_core.boxes import Box
from anpr_core.front_rules import (
    MIN_FRONT_AREA,
    PLATE,
    REAR_SIDE,
    TRUCK_FRONT,
    accept_front,
    centre_inside,
    has_truck_front,
    is_complete_front,
    keep_nearest_vehicle,
    plates_on_trucks,
)
from anpr_core.labels import Annotation


def _ann(class_id: int, cx: float, cy: float, w: float, h: float, conf: float = 0.9) -> Annotation:
    return Annotation(
        class_id=class_id, box=Box(cx=cx, cy=cy, w=w, h=h), confidence=conf, origin="ai"
    )


TRUCK = _ann(TRUCK_FRONT, 0.48, 0.22, 0.34, 0.42)
REAL_PLATE = _ann(PLATE, 0.54, 0.35, 0.08, 0.05)
KERB_MARK = _ann(PLATE, 0.75, 0.37, 0.06, 0.05, 0.6)  # the real mistake seen in the first review


def test_a_box_is_inside_when_its_centre_is() -> None:
    assert centre_inside(REAL_PLATE.box, TRUCK.box)
    assert not centre_inside(KERB_MARK.box, TRUCK.box)


def test_a_plate_that_sticks_out_of_the_truck_is_still_on_it_if_its_centre_is_inside() -> None:
    edge = _ann(PLATE, 0.64, 0.30, 0.08, 0.05)  # centre inside, right edge outside
    assert centre_inside(edge.box, TRUCK.box)


def test_plates_off_the_truck_are_dropped() -> None:
    kept = plates_on_trucks([TRUCK, REAL_PLATE, KERB_MARK])
    assert kept == [TRUCK, REAL_PLATE]


def test_order_and_other_boxes_are_kept() -> None:
    other = _ann(5, 0.9, 0.9, 0.05, 0.05)
    assert plates_on_trucks([REAL_PLATE, other, TRUCK]) == [REAL_PLATE, other, TRUCK]


def test_without_a_truck_nothing_is_dropped_because_position_cannot_be_judged() -> None:
    assert plates_on_trucks([REAL_PLATE, KERB_MARK]) == [REAL_PLATE, KERB_MARK]


def test_a_plate_on_any_of_several_trucks_is_kept() -> None:
    second = _ann(TRUCK_FRONT, 0.9, 0.75, 0.15, 0.2)
    near_second = _ann(PLATE, 0.9, 0.8, 0.05, 0.04)
    assert plates_on_trucks([TRUCK, second, near_second, KERB_MARK]) == [TRUCK, second, near_second]


def test_the_best_plate_only_option_keeps_one_plate_per_truck() -> None:
    weak = _ann(PLATE, 0.5, 0.2, 0.05, 0.04, 0.4)  # a light on the truck, not off it
    kept = plates_on_trucks([TRUCK, weak, REAL_PLATE], best_plate_only=True)
    assert kept == [TRUCK, REAL_PLATE]


def test_best_plate_only_chooses_per_truck_not_globally() -> None:
    second = _ann(TRUCK_FRONT, 0.9, 0.75, 0.15, 0.2)
    near_second = _ann(PLATE, 0.9, 0.8, 0.05, 0.04, 0.5)
    kept = plates_on_trucks([TRUCK, second, REAL_PLATE, near_second], best_plate_only=True)
    assert kept == [TRUCK, second, REAL_PLATE, near_second]


def test_a_complete_front_has_a_truck_and_a_plate_on_it() -> None:
    assert is_complete_front([TRUCK, REAL_PLATE])
    assert not is_complete_front([TRUCK])
    assert not is_complete_front([REAL_PLATE])
    assert not is_complete_front([])
    assert not is_complete_front([TRUCK, KERB_MARK])


def test_the_vehicle_front_is_found_or_not() -> None:
    assert has_truck_front([TRUCK])
    assert has_truck_front([REAL_PLATE, TRUCK])
    assert not has_truck_front([REAL_PLATE])
    assert not has_truck_front([])


# The frame from the review screen: a big truck on the weighbridge and a sweeper far behind it.
NEAR = _ann(TRUCK_FRONT, 0.70, 0.37, 0.25, 0.47, 0.96)
FAR = _ann(TRUCK_FRONT, 0.29, 0.40, 0.06, 0.14, 0.88)  # confident, but small


def test_only_the_truck_nearest_the_camera_is_kept() -> None:
    assert keep_nearest_vehicle([FAR, NEAR]) == [NEAR]
    assert keep_nearest_vehicle([NEAR, FAR]) == [NEAR]


def test_the_choice_is_by_size_not_by_confidence() -> None:
    sure_but_far = _ann(TRUCK_FRONT, 0.3, 0.4, 0.07, 0.15, 0.99)
    unsure_but_near = _ann(TRUCK_FRONT, 0.7, 0.4, 0.25, 0.45, 0.4)
    assert keep_nearest_vehicle([sure_but_far, unsure_but_near]) == [unsure_but_near]


def test_plates_and_other_boxes_are_left_alone() -> None:
    plate = _ann(PLATE, 0.7, 0.5, 0.08, 0.05)
    assert keep_nearest_vehicle([FAR, plate, NEAR]) == [plate, NEAR]


def test_a_vehicle_that_is_too_far_away_counts_as_no_vehicle() -> None:
    assert FAR.box.w * FAR.box.h < MIN_FRONT_AREA
    plate = _ann(PLATE, 0.3, 0.45, 0.02, 0.015)
    assert keep_nearest_vehicle([FAR, plate]) == [plate]


def test_without_any_truck_nothing_changes() -> None:
    assert keep_nearest_vehicle([REAL_PLATE]) == [REAL_PLATE]
    assert keep_nearest_vehicle([]) == []


def test_the_whole_chain_on_the_weighbridge_frame() -> None:
    near_plate = _ann(PLATE, 0.7, 0.55, 0.07, 0.04, 0.78)
    far_plate = _ann(PLATE, 0.29, 0.5, 0.02, 0.012, 0.6)
    kept = plates_on_trucks(keep_nearest_vehicle([FAR, NEAR, near_plate, far_plate]))
    assert kept == [NEAR, near_plate]


def test_a_rear_box_on_the_kept_front_vetoes_the_pass_whatever_the_scores() -> None:
    rear = _ann(REAR_SIDE, 0.48, 0.24, 0.34, 0.42, conf=0.55)
    sure_front = _ann(TRUCK_FRONT, 0.48, 0.22, 0.34, 0.42, conf=0.99)
    assert accept_front([sure_front, rear], threshold=0.0) is None
    assert accept_front([sure_front], threshold=0.0) is sure_front


def test_a_rear_box_that_barely_touches_the_front_does_not_veto() -> None:
    elsewhere = _ann(REAR_SIDE, 0.85, 0.22, 0.2, 0.3)  # another vehicle, to the side
    assert accept_front([TRUCK, elsewhere], threshold=0.0) is TRUCK


def test_a_rear_box_below_the_threshold_does_not_count() -> None:
    weak_rear = _ann(REAR_SIDE, 0.48, 0.22, 0.34, 0.42, conf=0.3)
    assert accept_front([TRUCK, weak_rear], threshold=0.5) is TRUCK
    assert accept_front([TRUCK, weak_rear], threshold=0.0) is None


def test_a_front_under_a_twentieth_of_the_frame_is_too_far_to_read() -> None:
    middling = _ann(TRUCK_FRONT, 0.5, 0.5, 0.2, 0.2)  # 4%
    assert accept_front([middling], threshold=0.0) is None
    assert accept_front([middling], threshold=0.0, min_area=0.03) is middling
    assert keep_nearest_vehicle([middling]) == [middling]  # labelling still keeps it


def test_a_rear_alone_is_no_front() -> None:
    assert accept_front([_ann(REAR_SIDE, 0.5, 0.5, 0.4, 0.4)], threshold=0.0) is None


def test_a_rear_on_a_far_vehicle_does_not_veto_the_near_front() -> None:
    far_rear = _ann(REAR_SIDE, 0.9, 0.1, 0.1, 0.1)
    assert accept_front([TRUCK, far_rear], threshold=0.0) is TRUCK
