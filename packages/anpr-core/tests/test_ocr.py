import pytest
from anpr_core.boxes import Box
from anpr_core.fakes import MemoryModelRepository, MemoryObjectStore
from anpr_core.labels import Annotation
from anpr_core.models import ModelStatus
from anpr_core.ocr import (
    ALPHABET,
    OCR_TASK,
    OcrBucket,
    OcrMetrics,
    Read,
    assign_ocr_splits,
    blur_bucket,
    decide_ocr,
    decode,
    edit_distance,
    encode,
    is_readable_sample,
    score_reads,
    split_plate,
)
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.registry import promote_if_better, register_ocr_model

NOW = "2026-12-12T09:00:00Z"


def test_text_survives_encoding_and_the_blank_is_skipped() -> None:
    assert decode(encode("625AK")) == "625AK"
    assert encode("0A") == [1, 11]  # 0 is the blank, so every real character is shifted by one
    assert (
        decode([0, 7, 0, 0, 7, 11]) == "6" + "6" + "A"
    )  # blanks and repeats are the decoder's job
    assert len(ALPHABET) == 36


def test_characters_outside_the_alphabet_are_refused() -> None:
    with pytest.raises(ValueError, match="outside"):
        encode("12-34")


@pytest.mark.parametrize(
    ("text", "parts"),
    [
        ("625AK", ("625", "AK")),
        ("1871", ("1871", "")),
        ("1234567AK", ("1234567", "AK")),
        ("AK625", ("", "")),
        ("", ("", "")),
    ],
)
def test_a_plate_splits_into_digits_and_letters(text: str, parts: tuple[str, str]) -> None:
    assert split_plate(text) == parts


@pytest.mark.parametrize(
    ("a", "b", "d"),
    [("", "", 0), ("abc", "abc", 0), ("625AK", "626AK", 1), ("12", "123", 1), ("AK", "", 2)],
)
def test_edit_distance(a: str, b: str, d: int) -> None:
    assert edit_distance(a, b) == d


@pytest.mark.parametrize(
    ("edge", "bucket"),
    [(2.0, "sharp"), (1.3, "sharp"), (1.0, "medium"), (0.8, "medium"), (0.5, "blurry")],
)
def test_blur_buckets(edge: float, bucket: str) -> None:
    assert blur_bucket(edge) == bucket


def _read(truth: str, text: str, confidence: float = 0.95, edge: float = 2.0) -> Read:
    return Read(truth=truth, text=text, confidence=confidence, edge_strength=edge)


def test_scoring_separates_digits_letters_and_the_whole_plate() -> None:
    reads = [
        _read("625AK", "625AK"),  # all right
        _read("1871WA", "1871MA"),  # digits right, letters wrong
        _read("3404YD", "3401YD"),  # a digit wrong, letters right
        _read("5280WK", "5263MR"),  # both wrong
    ]
    m = score_reads(reads, "g1")
    assert (m.images, m.exact, m.digits_exact, m.letters_exact) == (4, 0.25, 0.5, 0.5)
    assert 0.7 < m.char_accuracy < 1.0


def test_scoring_reports_each_blur_level_and_how_far_confidence_can_be_trusted() -> None:
    reads = [
        _read("1111", "1111", edge=2.0),
        _read("2222", "2222", edge=2.0),
        _read("3333", "3335", edge=1.0, confidence=0.97),  # medium blur, confidently wrong
        _read("4444", "9999", edge=0.5, confidence=0.4),  # smeared
    ]
    m = score_reads(reads, "g1")
    assert {k: (v.images, v.exact) for k, v in m.by_blur.items()} == {
        "sharp": (2, 1.0),
        "medium": (1, 0.0),
        "blurry": (1, 0.0),
    }
    assert (m.sure_reads, m.sure_exact) == (3, 2 / 3)


def test_scoring_nothing_is_an_error() -> None:
    with pytest.raises(ValueError, match="no reads"):
        score_reads([], "g")


def _record(
    name: str,
    text: str | None,
    *,
    golden: bool = False,
    status: ReviewStatus = ReviewStatus.REVIEWED,
    unreadable: bool = False,
    plate_box: bool = True,
) -> ImageRecord:
    box = Annotation(class_id=0, box=Box(cx=0.5, cy=0.5, w=0.2, h=0.1))
    return ImageRecord(
        id=name,
        uri=f"gs://b/{name}.jpg",
        width=100,
        height=50,
        device="d",
        group=name,
        status=status,
        annotations=[box] if plate_box else [],
        plate_text=text,
        plate_unreadable=unreadable,
        golden=golden,
    )


def test_only_reviewed_typed_plates_with_a_box_can_teach_the_reader() -> None:
    assert is_readable_sample(_record("a", "1871"))
    assert not is_readable_sample(_record("a", None))
    assert not is_readable_sample(_record("a", None, unreadable=True))
    assert not is_readable_sample(_record("a", "1871", status=ReviewStatus.AUTO_ACCEPTED))
    assert not is_readable_sample(_record("a", "1871", plate_box=False))


def test_every_photo_of_one_plate_goes_to_the_same_side() -> None:
    records = [_record(f"p{n}-{k}", f"{1000 + n}") for n in range(40) for k in range(3)]
    splits = assign_ocr_splits(records)
    by_text: dict[str, set[str]] = {}
    for r in records:
        by_text.setdefault(str(r.plate_text), set()).add(splits[r.id])
    assert all(len(sides) == 1 for sides in by_text.values())
    assert {"train", "val"} <= {next(iter(s)) for s in by_text.values()}


def test_a_golden_plate_is_never_seen_in_training() -> None:
    records = [
        _record("g", "1871", golden=True),
        _record("same-plate-other-day", "1871"),
        _record("other", "2222"),
    ]
    splits = assign_ocr_splits(records)
    assert splits["g"] == "golden"
    assert splits["same-plate-other-day"] == "excluded"
    assert splits["other"] in ("train", "val")


def test_untyped_or_unreadable_images_are_not_in_any_split() -> None:
    records = [_record("a", None), _record("b", None, unreadable=True), _record("c", "1871")]
    assert set(assign_ocr_splits(records)) == {"c"}


def test_splitting_is_stable_when_images_are_added() -> None:
    records = [_record(f"i{n}", f"{2000 + n}") for n in range(30)]
    before = assign_ocr_splits(records)
    after = assign_ocr_splits([*records, _record("new", "9999")])
    assert all(after[k] == v for k, v in before.items())


def _metrics(
    exact: float, digits: float = 0.9, letters: float = 0.8, images: int = 100, gv: str = "g1"
) -> OcrMetrics:
    return OcrMetrics(
        golden_version=gv,
        images=images,
        exact=exact,
        digits_exact=digits,
        letters_exact=letters,
        char_accuracy=0.9,
        by_blur={},
        sure_reads=0,
        sure_exact=0.0,
    )


def test_a_reader_that_reads_almost_nothing_is_never_promoted() -> None:
    """Regression: four readers scoring 0% were promotable as the first champion (L28)."""
    refused = decide_ocr(_metrics(0.0, images=150), None)
    assert not refused.promote
    assert "minimum to be chosen is 50%" in refused.reasons[0]
    assert not decide_ocr(_metrics(0.0, images=150), _metrics(0.0, images=150)).promote


def test_the_first_reader_needs_a_big_enough_test_and_a_real_score() -> None:
    assert decide_ocr(_metrics(0.6), None).promote
    refused = decide_ocr(_metrics(0.9, images=20), None)
    assert not refused.promote
    assert "at least 50" in refused.reasons[0]


def test_a_better_reader_replaces_the_champion_a_worse_one_does_not() -> None:
    champion = _metrics(0.60)
    assert decide_ocr(_metrics(0.70), champion).promote
    assert not decide_ocr(_metrics(0.605), champion).promote  # gain too small
    assert not decide_ocr(_metrics(0.70, letters=0.7), champion).promote  # letters got worse
    other_set = decide_ocr(_metrics(0.70, gv="g2"), champion)
    assert "different golden sets" in other_set.reasons[0]


def _by_group(metrics: OcrMetrics, **groups: tuple[int, float]) -> OcrMetrics:
    return metrics.model_copy(
        update={"by_group": {k: OcrBucket(images=n, exact=e) for k, (n, e) in groups.items()}}
    )


def test_a_reader_that_gains_overall_but_loses_a_kind_of_plate_is_not_promoted() -> None:
    champion = _by_group(_metrics(0.60), red=(120, 0.9), green=(30, 0.5))
    worse_on_green = _by_group(_metrics(0.70), red=(120, 0.95), green=(30, 0.3))
    refused = decide_ocr(worse_on_green, champion)
    assert not refused.promote
    assert refused.reasons == (
        "it reads 30% of the green plates exactly, the chosen reader reads 50%",
    )
    assert decide_ocr(
        _by_group(_metrics(0.70), red=(120, 0.95), green=(30, 0.45)), champion
    ).promote


def test_a_kind_of_plate_with_too_few_test_plates_is_not_held_against_a_reader() -> None:
    champion = _by_group(_metrics(0.60), green=(3, 1.0))
    assert decide_ocr(_by_group(_metrics(0.70), green=(3, 0.0)), champion).promote
    assert decide_ocr(_metrics(0.70), champion).promote  # not measured: nothing to compare


def test_registering_and_promoting_a_plate_reader_through_the_registry() -> None:
    models, store = MemoryModelRepository(), MemoryObjectStore()
    first = register_ocr_model(
        models,
        store,
        weights=b"reader-1",
        models_prefix="gs://hub/models",
        created_at="2026-12-01T00:00:00Z",
        ocr=_metrics(0.6),
    )
    assert first.task == OCR_TASK
    assert first.status is ModelStatus.CANDIDATE
    assert store.read_bytes(first.weights_uri) == b"reader-1"
    assert promote_if_better(models, first.id, now=NOW, by="person").promote  # nothing to beat yet
    assert models.get(first.id).status is ModelStatus.CHAMPION  # type: ignore[union-attr]

    second = register_ocr_model(
        models,
        store,
        weights=b"reader-2",
        models_prefix="gs://hub/models",
        created_at="2026-12-01T00:00:00Z",
        ocr=_metrics(0.7),
        parent_id=first.id,
    )
    assert promote_if_better(models, second.id, now="2026-12-12T09:00:01Z", by="person").promote
    assert models.get(first.id).status is ModelStatus.RETIRED  # type: ignore[union-attr]
    third = register_ocr_model(
        models, store, weights=b"reader-3", models_prefix="gs://hub/models", created_at="t"
    )
    assert promote_if_better(models, third.id, now=NOW, by="person").reasons == (
        "the reader needs a golden-set score",
    )
