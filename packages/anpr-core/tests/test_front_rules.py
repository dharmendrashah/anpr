from anpr_core.boxes import Box
from anpr_core.front_rules import (
    PLATE,
    TRUCK_FRONT,
    centre_inside,
    has_truck_front,
    is_complete_front,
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
