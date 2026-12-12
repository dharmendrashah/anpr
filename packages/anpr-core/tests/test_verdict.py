import pytest
from anpr_core.gate import Metrics
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.ocr import OcrMetrics
from anpr_core.verdict import compare


def _model(
    model_id: str,
    task: str,
    *,
    metrics: Metrics | None = None,
    ocr: OcrMetrics | None = None,
    status: ModelStatus = ModelStatus.CANDIDATE,
) -> ModelRecord:
    return ModelRecord(
        id=model_id,
        task=task,
        parent_id=None,
        dataset_version=None,
        weights_uri="gs://m",
        created_at="t",
        status=status,
        metrics=metrics,
        ocr=ocr,
    )


def _metrics(score: float, plate: float | None = None, golden: str = "g1") -> Metrics:
    return Metrics(
        golden_version=golden,
        images=200,
        map50=0.95,
        map50_95=score,
        per_class_map50_95={"plate": score if plate is None else plate},
    )


def _ocr(exact: float, digits: float | None = None, golden: str = "g1") -> OcrMetrics:
    return OcrMetrics(
        golden_version=golden,
        images=80,
        exact=exact,
        digits_exact=exact if digits is None else digits,
        letters_exact=exact,
        char_accuracy=0.9,
        by_blur={},
        sure_reads=0,
        sure_exact=0.0,
    )


def test_a_finder_that_beats_the_chosen_one_passes_with_the_gain_in_words() -> None:
    base = _model("plate-a", "plate", metrics=_metrics(0.554), status=ModelStatus.CHAMPION)
    verdict = compare(_model("plate-b", "plate", metrics=_metrics(0.575)), base)
    assert verdict.passes
    assert verdict.headline == "Better by 0.021 finder score. No class got worse."
    assert verdict.reasons == []
    assert verdict.images == 200


def test_a_finder_below_the_margin_says_why_and_the_table_marks_the_worse_class() -> None:
    base = _model("plate-a", "plate", metrics=_metrics(0.575), status=ModelStatus.CHAMPION)
    verdict = compare(_model("plate-b", "plate", metrics=_metrics(0.537)), base)
    assert not verdict.passes
    assert verdict.headline.startswith(
        "Not better: finder score gain -0.0380 is below the +0.0050 needed"
    )
    by_label = {m.label: m for m in verdict.measures}
    assert by_label["Score"].worse
    assert by_label["Class plate"].worse
    assert not by_label["Loose score"].worse


def test_a_class_on_one_side_only_is_listed_and_not_marked_worse() -> None:
    base = _model("f-a", "truck_front", metrics=_metrics(0.9), status=ModelStatus.CHAMPION)
    wider = Metrics(
        golden_version="g1",
        images=200,
        map50=0.95,
        map50_95=0.93,
        per_class_map50_95={"plate": 0.93, "rear_side": 0.8},
    )
    verdict = compare(_model("f-b", "truck_front", metrics=wider), base)
    rows = {m.label: m for m in verdict.measures}
    assert rows["Class rear_side"].base is None
    assert not rows["Class rear_side"].worse
    assert not verdict.passes
    assert any("both find the front" in r for r in verdict.reasons)


def test_a_model_with_no_score_cannot_be_compared() -> None:
    verdict = compare(_model("plate-b", "plate"), _model("plate-a", "plate", metrics=_metrics(0.5)))
    assert not verdict.passes
    assert verdict.headline == "No golden-set score. Cannot be compared."
    assert verdict.measures == []
    assert verdict.images is None


def test_models_scored_on_different_golden_sets_are_refused_in_words() -> None:
    base = _model("plate-a", "plate", metrics=_metrics(0.5, golden="g1"))
    verdict = compare(_model("plate-b", "plate", metrics=_metrics(0.6, golden="g2")), base)
    assert not verdict.passes
    assert "scored on different golden sets" in verdict.headline


def test_the_first_reader_has_nothing_to_beat() -> None:
    verdict = compare(_model("ocr-a", "plate_ocr", ocr=_ocr(0.82)), None)
    assert verdict.passes
    assert verdict.headline == "Can be the first chosen reader: 82.0% read exactly."


def test_a_reader_that_beats_the_chosen_one() -> None:
    base = _model("ocr-a", "plate_ocr", ocr=_ocr(0.70), status=ModelStatus.CHAMPION)
    verdict = compare(_model("ocr-b", "plate_ocr", ocr=_ocr(0.82)), base)
    assert verdict.passes
    assert verdict.headline == "Better: 82.0% against 70.0%."
    assert [m.label for m in verdict.measures] == [
        "Whole plates exact",
        "Digits exact",
        "Letters exact",
    ]
    assert all(m.unit == "percent" for m in verdict.measures)


def test_the_digit_reader_shows_digits_only() -> None:
    base = _model("d-a", "plate_digits", ocr=_ocr(0.71), status=ModelStatus.CHAMPION)
    verdict = compare(_model("d-b", "plate_digits", ocr=_ocr(0.80)), base)
    assert [m.label for m in verdict.measures] == ["Digits read exactly"]


def test_a_reader_with_no_gain_says_so_in_percent_words() -> None:
    base = _model("ocr-a", "plate_ocr", ocr=_ocr(0.80), status=ModelStatus.CHAMPION)
    verdict = compare(_model("ocr-b", "plate_ocr", ocr=_ocr(0.80)), base)
    assert not verdict.passes
    assert "whole-plate gain +0.000 is below the +0.010 needed" in verdict.headline


def test_two_types_cannot_be_compared() -> None:
    with pytest.raises(ValueError, match="one type"):
        compare(_model("a", "plate", metrics=_metrics(0.5)), _model("b", "truck_front"))


def test_a_front_finder_that_passes_is_described_by_the_exam_not_by_a_score_gain() -> None:
    from anpr_core.front_exam import ExamItem, score_front_exam

    items = [
        ExamItem(id=f"n{i}", truth="non_front", champion_accepts=True, candidate_accepts=False)
        for i in range(25)
    ]
    items += [
        ExamItem(id=f"f{i}", truth="near_front", champion_accepts=True, candidate_accepts=True)
        for i in range(160)
    ]
    items += [
        ExamItem(
            id=f"r{i}",
            truth="non_front",
            champion_accepts=False,
            candidate_accepts=False,
            source="rejected",
        )
        for i in range(30)
    ]
    front = Metrics(
        golden_version="g1",
        images=200,
        map50=0.9,
        map50_95=0.9,
        per_class_map50_95={"truck_front": 0.9},
    )
    base = _model("f-a", "truck_front", metrics=front, status=ModelStatus.CHAMPION)
    other = _model("f-b", "truck_front", metrics=front).model_copy(
        update={"front_exam": score_front_exam(items), "front_exam_ref": "front-v1 vs f-a"}
    )
    verdict = compare(other, base)
    assert verdict.passes
    assert verdict.headline.startswith("Passed the front exam")
