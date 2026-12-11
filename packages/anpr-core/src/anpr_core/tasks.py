"""The detectors we train. Each is a single-class model fine-tuned from its own previous model."""

from __future__ import annotations

from anpr_core.records import ClassMap
from pydantic import BaseModel, ConfigDict, Field

# One class list for every image in the hub. A task trains on one of these classes.
# New classes go at the end: the ids of the older ones are stored in every image and model.
HUB_CLASSES = ClassMap(names=("plate", "truck_front", "rear_side"))


class Task(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    class_name: str  # the hub class this model exists to find
    imgsz: int = Field(gt=0)  # input size the production model uses
    also: tuple[str, ...] = ()  # other hub classes the same model learns, to tell them apart

    @property
    def class_names(self) -> tuple[str, ...]:
        """Every class the model outputs, in the model's own order (its class id is the index)."""
        return (self.class_name, *self.also)

    @property
    def model_classes(self) -> dict[int, int]:
        """The model's class ids mapped to hub class ids."""
        return {index: HUB_CLASSES.id_of(name) for index, name in enumerate(self.class_names)}


PLATE = Task(name="plate", class_name="plate", imgsz=640)
# The front finder also learns the rear and side of vehicles. A box of that class vetoes a pass
# (see `front_rules.accept_front`): the model is told what a false front looks like.
TRUCK_FRONT = Task(name="truck_front", class_name="truck_front", imgsz=960, also=("rear_side",))

TASKS: dict[str, Task] = {task.name: task for task in (PLATE, TRUCK_FRONT)}


def get_task(name: str) -> Task:
    try:
        return TASKS[name]
    except KeyError as error:
        raise KeyError(f"unknown task {name!r}; known tasks: {sorted(TASKS)}") from error
