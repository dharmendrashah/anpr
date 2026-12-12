"""The four models the hub knows, with one name each. Every page and rule reads this list."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class ModelType(BaseModel):
    model_config = ConfigDict(frozen=True)

    task: str  # the code name; it is also the `task` of every model record
    label: str  # the name on every page
    does: str  # what it does, in a sentence
    kind: Literal["finder", "reader"]
    # the hub job that trains it; None: not trained here
    train_job: Literal["train", "train_ocr", "train_digits"] | None
    in_bundle: bool  # does a release hold it, so that the gates run it?
    auto_train: bool  # may the hub start a run of it by itself?
    auto_promote: bool  # may a run put its own result in use? (the switch is separate)
    score_label: str  # what its score means, in words


# The order is the order a vehicle goes through them. The last one is a trial: no gate runs it.
MODEL_TYPES: tuple[ModelType, ...] = (
    ModelType(
        task="truck_front",
        label="Vehicle front finder",
        does="Finds the front of the vehicle at the gate.",
        kind="finder",
        train_job="train",
        in_bundle=True,
        auto_train=True,
        auto_promote=False,  # the front exam is the real test, and a person runs it
        score_label="Finder score",
    ),
    ModelType(
        task="plate",
        label="Plate finder",
        does="Finds the plate on the front of the vehicle.",
        kind="finder",
        train_job="train",
        in_bundle=True,
        auto_train=True,
        auto_promote=True,
        score_label="Finder score",
    ),
    ModelType(
        task="plate_digits",
        label="Digit reader",
        does="Reads the digits of the plate. The gates run it.",
        kind="reader",
        train_job="train_digits",
        in_bundle=True,
        auto_train=False,
        auto_promote=False,
        score_label="Digits read exactly",
    ),
    ModelType(
        task="plate_ocr",
        label="Digit and letter reader",
        does="Reads the digits and the letters of the plate. A trial.",
        kind="reader",
        train_job="train_ocr",
        in_bundle=False,
        auto_train=False,
        auto_promote=False,
        score_label="Whole plates read exactly",
    ),
)

_BY_TASK = {model_type.task: model_type for model_type in MODEL_TYPES}


def model_type(task: str) -> ModelType:
    try:
        return _BY_TASK[task]
    except KeyError as error:
        raise KeyError(f"unknown model type {task!r}; known: {sorted(_BY_TASK)}") from error


def known_task(task: str) -> bool:
    return task in _BY_TASK
