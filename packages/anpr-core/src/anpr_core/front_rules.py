"""What a truck-front photo must look like: the plate sits on the truck's front.

The plate detector fires on anything plate-shaped (yellow kerb marks, lights). Knowing where the
truck front is lets us drop those before a person ever sees them.
"""

from __future__ import annotations

from collections.abc import Sequence

from anpr_core.boxes import Box
from anpr_core.labels import Annotation
from anpr_core.tasks import HUB_CLASSES

PLATE = HUB_CLASSES.id_of("plate")
TRUCK_FRONT = HUB_CLASSES.id_of("truck_front")


# What the gate asks of the front detector: its confidence floor and the image size it looks at.
# The edge defaults and the exam scorer both read these, so they cannot drift apart.
VEHICLE_CONF = 0.5
VEHICLE_IMGSZ = 960


# The vehicle we want fills 4% to 26% of the frame (median 16%, measured on 2,500 real frames).
# Trucks far behind it cover 0.4% to 2%, even when the detector is 95% sure of them.
MIN_FRONT_AREA = 0.03


def box_area(box: Box) -> float:
    return box.w * box.h


def centre_inside(inner: Box, outer: Box) -> bool:
    """True when the middle of `inner` lies inside `outer` (a plate may overhang the edge)."""
    return abs(inner.cx - outer.cx) <= outer.w / 2 and abs(inner.cy - outer.cy) <= outer.h / 2


def _confidence(annotation: Annotation) -> float:
    return annotation.confidence if annotation.confidence is not None else 0.0


def keep_nearest_vehicle(
    boxes: Sequence[Annotation], *, min_area: float = MIN_FRONT_AREA
) -> list[Annotation]:
    """Keep only the truck front nearest the camera: the largest one.

    Other trucks are not the vehicle on the weighbridge, so they are dropped. If even the largest
    is smaller than `min_area` of the frame it is too far away to read, and every truck is
    dropped (the image then has no vehicle front). Plates and other boxes are kept as they are.
    """
    trucks = [box for box in boxes if box.class_id == TRUCK_FRONT]
    if not trucks:
        return list(boxes)
    nearest = max(trucks, key=lambda truck: box_area(truck.box))
    keep_nearest = box_area(nearest.box) >= min_area
    return [
        box for box in boxes if box.class_id != TRUCK_FRONT or (keep_nearest and box is nearest)
    ]


def accept_front(
    vehicles: Sequence[Annotation],
    *,
    threshold: float = VEHICLE_CONF,
    min_area: float = MIN_FRONT_AREA,
) -> Annotation | None:
    """The one front a gate keeps from a frame, or None. The exam scorer and the edge share this.

    A box counts when its score is at least `threshold`; then only the largest is kept, and only
    when it fills at least `min_area` of the frame. The edge detector applies its confidence floor
    itself, so the edge passes `threshold=0`.
    """
    confident = [box for box in vehicles if _confidence(box) >= threshold]
    kept = keep_nearest_vehicle(confident, min_area=min_area)
    return next((box for box in kept if box.class_id == TRUCK_FRONT), None)


def plates_on_trucks(
    boxes: Sequence[Annotation], *, best_plate_only: bool = False
) -> list[Annotation]:
    """Drop plate boxes that are not on a truck front. Order is kept.

    With no truck box nothing is dropped: without it we cannot tell where a plate belongs.
    With `best_plate_only`, each truck keeps just its most confident plate (a front has one).
    """
    trucks = [box for box in boxes if box.class_id == TRUCK_FRONT]
    if not trucks:
        return list(boxes)

    on_truck = [
        box
        for box in boxes
        if box.class_id != PLATE or any(centre_inside(box.box, t.box) for t in trucks)
    ]
    if not best_plate_only:
        return on_truck

    winners: set[int] = set()
    for truck in trucks:
        candidates = [
            (index, box)
            for index, box in enumerate(on_truck)
            if box.class_id == PLATE and centre_inside(box.box, truck.box)
        ]
        if candidates:
            winners.add(max(candidates, key=lambda item: _confidence(item[1]))[0])
    return [box for index, box in enumerate(on_truck) if box.class_id != PLATE or index in winners]


def has_truck_front(boxes: Sequence[Annotation]) -> bool:
    """True when the vehicle front was found. Without it the image is of no use here."""
    return any(box.class_id == TRUCK_FRONT for box in boxes)


def is_complete_front(boxes: Sequence[Annotation]) -> bool:
    """True when there is a truck front and a plate on it. Anything else needs a person."""
    trucks = [box for box in boxes if box.class_id == TRUCK_FRONT]
    plates = [box for box in boxes if box.class_id == PLATE]
    return any(centre_inside(p.box, t.box) for p in plates for t in trucks)
