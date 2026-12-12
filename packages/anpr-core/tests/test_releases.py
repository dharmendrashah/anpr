import pytest
from anpr_core.fakes import MemoryModelRepository
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.ocr import DIGITS_TASK, OcrMetrics
from anpr_core.registry import champion_of, promote_if_better
from anpr_core.releases import (
    BUNDLE_TASKS,
    Release,
    ReleasedModel,
    ReleaseStatus,
    current_release,
    newest_version,
    version_key,
)
from pydantic import ValidationError

NOW = "2026-12-12T09:00:00Z"


def _models(**changes: ReleasedModel) -> dict[str, ReleasedModel]:
    base = {
        task: ReleasedModel(
            model_id=f"{task}-abc", weights_uri=f"gs://b/{task}.pt", sha256="a" * 64, size_bytes=5
        )
        for task in BUNDLE_TASKS
    }
    return {**base, **changes}


def _release(version: str, status: ReleaseStatus, released_at: str | None = None) -> Release:
    return Release(
        version=version, models=_models(), status=status, created_at="t", released_at=released_at
    )


@pytest.mark.parametrize("version", ["1.0.0", "0.1.2", "10.20.30", "1.0.99"])
def test_versions_have_three_numbers(version: str) -> None:
    assert version_key(version) == tuple(int(p) for p in version.split("."))


@pytest.mark.parametrize(
    "version", ["1.0", "v1.0.0", "1.0.0-beta", "01.0.0", "1.0.0.0", "", "a.b.c", "1.0.0\n"]
)
def test_anything_else_is_not_a_version(version: str) -> None:
    with pytest.raises(ValueError, match="not a version"):
        version_key(version)
    with pytest.raises(ValidationError):
        Release(version=version, models=_models(), created_at="t")


def test_versions_sort_by_number_not_by_text() -> None:
    assert version_key("1.10.0") > version_key("1.9.0")
    assert (
        newest_version(
            [_release("1.9.0", ReleaseStatus.DRAFT), _release("1.10.0", ReleaseStatus.DRAFT)]
        )
        == "1.10.0"
    )
    assert newest_version([]) is None


@pytest.mark.parametrize("missing", BUNDLE_TASKS)
def test_a_release_needs_a_model_for_every_task_and_nothing_more(missing: str) -> None:
    models = _models()
    del models[missing]
    with pytest.raises(ValidationError, match="exactly one model"):
        Release(version="1.0.0", models=models, created_at="t")
    with pytest.raises(ValidationError, match="exactly one model"):
        Release(version="1.0.0", models={**_models(), "extra": _models()["plate"]}, created_at="t")


def test_a_model_file_needs_a_real_checksum_and_size() -> None:
    for bad in ({"sha256": "xyz"}, {"sha256": "A" * 64}, {"size_bytes": 0}):
        with pytest.raises(ValidationError):
            ReleasedModel(
                **{
                    "model_id": "m",
                    "weights_uri": "gs://b/m",
                    "sha256": "a" * 64,
                    "size_bytes": 1,
                    **bad,
                }
            )


def test_the_current_release_is_the_latest_one_released_and_not_withdrawn() -> None:
    releases = [
        _release("1.0.0", ReleaseStatus.RELEASED, "2026-12-01T00:00:00Z"),
        _release("1.1.0", ReleaseStatus.RELEASED, "2026-12-05T00:00:00Z"),
        _release("1.2.0", ReleaseStatus.DRAFT),
    ]
    current = current_release(releases)
    assert current is not None
    assert current.version == "1.1.0"


def test_withdrawing_the_newest_sends_the_gates_back_to_the_one_before() -> None:
    releases = [
        _release("1.0.0", ReleaseStatus.RELEASED, "2026-12-01T00:00:00Z"),
        _release("1.1.0", ReleaseStatus.WITHDRAWN, "2026-12-05T00:00:00Z"),
    ]
    current = current_release(releases)
    assert current is not None
    assert current.version == "1.0.0"


def test_no_release_means_nothing_to_offer() -> None:
    assert current_release([]) is None
    assert current_release([_release("1.0.0", ReleaseStatus.DRAFT)]) is None
    assert (
        current_release([_release("1.0.0", ReleaseStatus.WITHDRAWN, "2026-12-01T00:00:00Z")])
        is None
    )


def test_an_old_version_released_later_is_the_current_one() -> None:
    """A re-release is judged by when it was released, not by its number."""
    releases = [
        _release("1.1.0", ReleaseStatus.RELEASED, "2026-12-05T00:00:00Z"),
        _release("1.0.1", ReleaseStatus.RELEASED, "2026-12-06T00:00:00Z"),
    ]
    current = current_release(releases)
    assert current is not None
    assert current.version == "1.0.1"


# --- the digit reader takes part in the same promotion gate as the plate reader ----------------


def _reader(
    model_id: str, exact: float, status: ModelStatus, live: float | None = 0.95
) -> ModelRecord:
    metrics = OcrMetrics(
        golden_version="g1",
        images=150,
        exact=exact,
        digits_exact=exact,
        letters_exact=0.0,
        char_accuracy=0.0,
        by_blur={},
        sure_reads=0,
        sure_exact=0.0,
        live_version="l1" if live is not None else None,
        live_images=60 if live is not None else 0,
        live_exact=live,
    )
    return ModelRecord(
        id=model_id,
        task=DIGITS_TASK,
        parent_id=None,
        dataset_version=None,
        weights_uri=f"gs://b/{model_id}",
        created_at="2026-12-01T00:00:00Z",
        status=status,
        ocr=metrics,
    )


def test_a_better_digit_reader_replaces_the_champion_through_the_gate() -> None:
    models = MemoryModelRepository()
    models.save(_reader("old", 0.71, ModelStatus.CHAMPION))
    models.save(_reader("tuned", 0.80, ModelStatus.CANDIDATE))
    assert promote_if_better(models, "tuned", now=NOW, by="person").promote is True
    champion = champion_of(models, DIGITS_TASK)
    assert champion is not None
    assert champion.id == "tuned"
    retired = models.get("old")
    assert retired is not None
    assert retired.status is ModelStatus.RETIRED


def test_a_digit_reader_that_reads_the_recent_passes_worse_is_not_promoted() -> None:
    models = MemoryModelRepository()
    models.save(_reader("old", 0.71, ModelStatus.CHAMPION, live=1.0))
    models.save(_reader("tuned", 0.80, ModelStatus.CANDIDATE, live=0.9))
    refused = promote_if_better(models, "tuned", now=NOW, by="person")
    assert not refused.promote
    assert "90% of the recent passes" in refused.reasons[0]


def test_a_digit_reader_needs_enough_recent_passes_and_the_same_ones_as_the_chosen() -> None:
    models = MemoryModelRepository()
    models.save(_reader("old", 0.71, ModelStatus.CHAMPION, live=None))
    models.save(_reader("tuned", 0.80, ModelStatus.CANDIDATE))
    assert (
        "different recent passes"
        in promote_if_better(models, "tuned", now=NOW, by="person").reasons[0]
    )
    models.save(_reader("bare", 0.90, ModelStatus.CANDIDATE, live=None))
    assert (
        "only 0 recent passes" in promote_if_better(models, "bare", now=NOW, by="person").reasons[0]
    )


def test_a_digit_reader_that_is_not_better_is_not_promoted() -> None:
    models = MemoryModelRepository()
    models.save(_reader("old", 0.71, ModelStatus.CHAMPION))
    models.save(_reader("same", 0.71, ModelStatus.CANDIDATE))
    decision = promote_if_better(models, "same", now=NOW, by="person")
    assert decision.promote is False
    champion = champion_of(models, DIGITS_TASK)
    assert champion is not None
    assert champion.id == "old"


def test_a_reader_in_use_can_be_registered_as_champion_and_other_tasks_are_refused() -> None:
    from anpr_core.fakes import MemoryObjectStore
    from anpr_core.registry import register_ocr_model

    models, store = MemoryModelRepository(), MemoryObjectStore()
    kept = register_ocr_model(
        models,
        store,
        weights=b"in-use",
        models_prefix="gs://b/models",
        created_at="t",
        task_name=DIGITS_TASK,
        status=ModelStatus.CHAMPION,
    )
    assert (kept.task, kept.status) == (DIGITS_TASK, ModelStatus.CHAMPION)
    assert kept.weights_uri == f"gs://b/models/{DIGITS_TASK}/{kept.id}/best.pt"
    again = register_ocr_model(
        models,
        store,
        weights=b"in-use",
        models_prefix="gs://b/models",
        created_at="later",
        task_name=DIGITS_TASK,
    )
    assert again == kept  # the same weights are never registered twice
    with pytest.raises(ValueError, match="not a reader task"):
        register_ocr_model(
            models,
            store,
            weights=b"x",
            models_prefix="gs://b/models",
            created_at="t",
            task_name="plate",
        )
