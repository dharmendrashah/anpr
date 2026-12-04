import pytest
from anpr_core.job_params import IngestParams, PrelabelParams, TrainJobParams
from pydantic import ValidationError


def test_defaults_are_the_safe_choices() -> None:
    prelabel = PrelabelParams()
    assert prelabel.auto_accept_min_confidence is None  # nothing is auto-accepted unless asked
    assert (prelabel.audit_fraction, prelabel.plate_imgsz, prelabel.redo_proposed) == (
        0.1,
        1280,
        False,
    )
    train = TrainJobParams(task="plate")
    assert (train.epochs, train.imgsz, train.device) == (50, None, "0")


@pytest.mark.parametrize(
    ("model", "values"),
    [
        (IngestParams, {}),
        (IngestParams, {"prefix": ""}),
        (IngestParams, {"prefix": "gs://b/", "extra": 1}),
        (PrelabelParams, {"auto_accept_min_confidence": 0}),
        (PrelabelParams, {"auto_accept_min_confidence": 1.5}),
        (PrelabelParams, {"audit_fraction": 2}),
        (PrelabelParams, {"limit": 0}),
        (PrelabelParams, {"surprise": True}),
        (TrainJobParams, {}),
        (TrainJobParams, {"task": "plate", "epochs": 0}),
        (TrainJobParams, {"task": "plate", "val_fraction": 1.0}),
        (TrainJobParams, {"task": "plate", "imgsz": -5}),
    ],
)
def test_invalid_settings_are_rejected(model: type, values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        model(**values)


def test_settings_are_immutable() -> None:
    params = IngestParams(prefix="gs://b/")
    with pytest.raises(ValidationError):
        params.prefix = "other"  # type: ignore[misc]  # frozen model: this must fail
