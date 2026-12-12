import pytest
from anpr_core.auto_train import AUTO_TRAIN_TASKS
from anpr_core.model_types import MODEL_TYPES, known_task, model_type
from anpr_core.ocr import READER_TASKS
from anpr_core.releases import BUNDLE_TASKS
from anpr_core.tasks import TASKS


def test_there_are_four_models_in_the_order_a_vehicle_goes_through_them() -> None:
    assert [t.task for t in MODEL_TYPES] == ["truck_front", "plate", "plate_digits", "plate_ocr"]


def test_every_model_has_its_own_label() -> None:
    labels = [t.label for t in MODEL_TYPES]
    assert len(set(labels)) == 4


def test_the_release_bundle_is_the_three_models_a_gate_runs() -> None:
    assert BUNDLE_TASKS == ("truck_front", "plate", "plate_digits")
    assert not model_type("plate_ocr").in_bundle


def test_the_finders_are_the_detector_tasks() -> None:
    assert {t.task for t in MODEL_TYPES if t.kind == "finder"} == set(TASKS)


def test_the_readers_match_the_reader_tasks() -> None:
    assert {t.task for t in MODEL_TYPES if t.kind == "reader"} == set(READER_TASKS)


def test_the_finders_and_the_digit_reader_start_a_run_by_themselves() -> None:
    assert AUTO_TRAIN_TASKS == ("truck_front", "plate", "plate_digits")


def test_each_trained_model_names_the_job_that_trains_it() -> None:
    assert model_type("plate_digits").train_job == "train_digits"
    assert model_type("plate").train_job == "train"
    assert model_type("plate_ocr").train_job == "train_ocr"


def test_only_the_plate_finder_may_promote_itself() -> None:
    assert [t.task for t in MODEL_TYPES if t.auto_promote] == ["plate"]


def test_an_unknown_model_type_is_refused() -> None:
    assert not known_task("rear_side")
    with pytest.raises(KeyError, match="unknown model type"):
        model_type("rear_side")
