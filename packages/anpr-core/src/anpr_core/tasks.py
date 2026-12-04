"""The detectors we train. Each is a single-class model fine-tuned from its own previous model."""

from __future__ import annotations

from anpr_core.records import ClassMap
from pydantic import BaseModel, ConfigDict, Field

# One class list for every image in the hub. A task trains on one of these classes.
HUB_CLASSES = ClassMap(names=("plate", "truck_front"))


class Task(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    class_name: str  # which hub class this model detects
    imgsz: int = Field(gt=0)  # input size the production model uses


PLATE = Task(name="plate", class_name="plate", imgsz=640)
TRUCK_FRONT = Task(name="truck_front", class_name="truck_front", imgsz=960)

TASKS: dict[str, Task] = {task.name: task for task in (PLATE, TRUCK_FRONT)}


def get_task(name: str) -> Task:
    try:
        return TASKS[name]
    except KeyError as error:
        raise KeyError(f"unknown task {name!r}; known tasks: {sorted(TASKS)}") from error
