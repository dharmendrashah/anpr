from anpr_core.model_versions import version_numbers
from anpr_core.models import ModelRecord


def _model(model_id: str, task: str, created_at: str) -> ModelRecord:
    return ModelRecord(
        id=model_id,
        task=task,
        parent_id=None,
        dataset_version=None,
        weights_uri=f"gs://m/{model_id}",
        created_at=created_at,
    )


def test_each_type_counts_from_one_by_time() -> None:
    numbers = version_numbers(
        [
            _model("plate-b", "plate", "2026-12-05"),
            _model("plate-a", "plate", "2026-12-04"),
            _model("front-a", "truck_front", "2026-12-06"),
        ]
    )
    assert numbers == {"plate-a": 1, "plate-b": 2, "front-a": 1}


def test_a_tie_in_time_goes_by_id_so_the_order_is_stable() -> None:
    one = [_model("plate-b", "plate", "t"), _model("plate-a", "plate", "t")]
    assert (
        version_numbers(one) == version_numbers(list(reversed(one))) == {"plate-a": 1, "plate-b": 2}
    )


def test_no_models_gives_no_numbers() -> None:
    assert version_numbers([]) == {}
