"""The settings each kind of job accepts. Unknown settings are rejected, not ignored."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class IngestParams(_Params):
    prefix: str = Field(min_length=1)  # for example gs://anpr-hub-lh-jss/images/sohar/


class PrelabelParams(_Params):
    # None means "never auto-accept": every image waits for a person.
    auto_accept_min_confidence: float | None = Field(default=None, gt=0.0, le=1.0)
    audit_fraction: float = Field(default=0.1, ge=0.0, le=1.0)
    limit: int | None = Field(default=None, ge=1)
    redo_proposed: bool = False
    # The plate is small in a 4 MP frame; a larger input finds it more often.
    plate_imgsz: int = Field(default=1280, gt=0)
    device: str = "cpu"
    # Plates not on a truck front are always dropped; this also keeps one plate per truck.
    best_plate_only: bool = True


class TrainOcrParams(_Params):
    epochs: int = Field(default=120, ge=1)
    batch: int = Field(default=32, ge=1)
    val_fraction: float = Field(default=0.15, gt=0.0, lt=1.0)
    device: str = "0"
    augmentation: float = Field(default=1.0, ge=0.0, le=1.0)  # how hard the blur practice gets
    pretrain_epochs: int = Field(default=60, ge=0)  # practice on the device reads first; 0 = none


class TrainDigitsParams(_Params):
    """Fine-tune the chosen digit reader. One epoch is one pass over the typed training plates."""

    epochs: int = Field(default=30, ge=1)
    batch: int = Field(default=32, ge=2)
    val_fraction: float = Field(default=0.15, gt=0.0, lt=1.0)
    device: str = "0"
    seed: int = Field(default=0, ge=0)
    learning_rate: float = Field(default=3e-4, gt=0.0)
    augmentation: float = Field(default=0.9, ge=0.0, le=1.0)  # how hard the blur practice gets
    # The share of each batch taken from plates nobody typed (backend-confirmed digits, or device
    # reads the chosen reader agrees with). 0: typed plates only.
    weak_share: float = Field(default=0.5, ge=0.0, lt=1.0)


class RescoreParams(_Params):
    """Measure versions of one model again on the golden set as it is now. Trains nothing."""

    task: str
    model_ids: list[str] = Field(default_factory=list)  # empty: every version of the task
    device: str = "0"


class TidyParams(_Params):
    """Re-apply the plate rules to what is already stored. No GPU needed."""

    auto_accept_min_confidence: float | None = Field(default=0.7, gt=0.0, le=1.0)
    audit_fraction: float = Field(default=0.1, ge=0.0, le=1.0)
    best_plate_only: bool = True


class TrainJobParams(_Params):
    task: str
    epochs: int = Field(default=50, ge=1)
    batch: int = Field(default=16, ge=1)
    imgsz: int | None = Field(default=None, gt=0)  # None keeps the production size of the task
    val_fraction: float = Field(default=0.15, gt=0.0, lt=1.0)
    device: str = "0"
    seed: int = Field(default=0, ge=0)  # training randomness only; the image split never changes
    # Extra copies of each "not a front" picture in the training set (front task only). 0: none.
    negative_repeat: int = Field(default=0, ge=0, le=5)
    # Choose the new model if it clears the stricter bar. Only the hub sets it.
    auto_promote: bool = False
