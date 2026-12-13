from pathlib import Path

import pytest
import yaml
from anpr_core.boxes import Box
from anpr_core.fakes import MemoryObjectStore
from anpr_core.front_rules import REAR_SIDE
from anpr_core.labels import Annotation
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_core.tasks import PLATE, TRUCK_FRONT
from anpr_ml.dataset import DatasetError, export_dataset, read_manifest

PLATE_ID, FRONT_ID, REAR_ID = 0, 1, 2  # hub class ids


def _ann(class_id: int, cx: float = 0.5) -> Annotation:
    return Annotation(class_id=class_id, box=Box(cx=cx, cy=0.5, w=0.2, h=0.1))


def _rec(
    name: str,
    group: str | None = None,
    annotations: list[Annotation] | None = None,
    status: ReviewStatus = ReviewStatus.REVIEWED,
) -> ImageRecord:
    return ImageRecord(
        id=name,
        uri=f"gs://b/{name}.jpg",
        width=10,
        height=10,
        device="d",
        group=group or name,
        status=status,
        annotations=annotations if annotations is not None else [_ann(PLATE_ID)],
    )


def _world(n: int = 60, **kwargs: object) -> tuple[list[ImageRecord], MemoryObjectStore]:
    records = [_rec(f"i{k:03d}") for k in range(n)]
    store = MemoryObjectStore({r.uri: f"bytes-{r.id}".encode() for r in records})
    return records, store


def test_files_labels_and_yaml_are_written(tmp_path: Path) -> None:
    records, store = _world()
    manifest = export_dataset(records, store, tmp_path / "ds", PLATE)
    out = tmp_path / "ds"
    assert manifest.counts["train"] + manifest.counts["val"] == 60
    assert manifest.counts["golden"] == 0
    some = manifest.image_ids["train"][0]
    assert (out / "images" / "train" / f"{some}.jpg").read_bytes() == f"bytes-{some}".encode()
    assert (
        out / "labels" / "train" / f"{some}.txt"
    ).read_text() == "0 0.500000 0.500000 0.200000 0.100000\n"
    data = yaml.safe_load((out / "data.yaml").read_text())
    assert (data["train"], data["val"], data["names"]) == (
        "images/train",
        "images/val",
        {0: "plate"},
    )
    assert not (out / "golden.yaml").exists()


def test_a_task_keeps_only_its_own_class_renumbered_to_zero(tmp_path: Path) -> None:
    both = _rec("a", annotations=[_ann(PLATE_ID, 0.3), _ann(FRONT_ID, 0.7)])
    records = [both] + [_rec(f"i{k}") for k in range(40)]
    store = MemoryObjectStore({r.uri: b"x" for r in records})
    manifest = export_dataset(records, store, tmp_path / "ds", TRUCK_FRONT)
    split = next(s for s, ids in manifest.image_ids.items() if "a" in ids)
    assert (tmp_path / "ds" / "labels" / split / "a.txt").read_text() == (
        "0 0.700000 0.500000 0.200000 0.100000\n"
    )


def test_the_front_task_also_exports_rear_side_as_class_one_and_the_plate_task_does_not(
    tmp_path: Path,
) -> None:
    rear = _rec("a", annotations=[_ann(REAR_ID, 0.2), _ann(PLATE_ID, 0.4)])
    rear.background = True
    records = [rear] + [_rec(f"i{k}") for k in range(40)]
    store = MemoryObjectStore({r.uri: b"x" for r in records})
    front = export_dataset(records, store, tmp_path / "front", TRUCK_FRONT)
    split = next(s for s, ids in front.image_ids.items() if "a" in ids)
    assert (tmp_path / "front" / "labels" / split / "a.txt").read_text() == (
        "1 0.200000 0.500000 0.200000 0.100000\n"
    )
    assert yaml.safe_load((tmp_path / "front" / "data.yaml").read_text())["names"] == {
        0: "truck_front",
        1: "rear_side",
    }
    plate = export_dataset(records, store, tmp_path / "plate", PLATE)
    assert all(
        "a" not in ids for ids in plate.image_ids.values()
    )  # a rear is no "no plate" example


def test_reviewed_images_without_the_class_become_background(tmp_path: Path) -> None:
    only_plate = [_rec(f"i{k}") for k in range(40)]
    store = MemoryObjectStore({r.uri: b"x" for r in only_plate})
    manifest = export_dataset(only_plate, store, tmp_path / "ds", TRUCK_FRONT)
    any_id = manifest.image_ids["train"][0]
    assert (tmp_path / "ds" / "labels" / "train" / f"{any_id}.txt").read_text() == ""


def test_untrusted_images_are_left_out(tmp_path: Path) -> None:
    records, store = _world(40)
    records.append(_rec("pending", status=ReviewStatus.PROPOSED))
    store.write_bytes("gs://b/pending.jpg", b"x")
    manifest = export_dataset(records, store, tmp_path / "ds", PLATE)
    assert all("pending" not in ids for ids in manifest.image_ids.values())


def test_golden_images_get_their_own_folder_and_yaml(tmp_path: Path) -> None:
    records, store = _world(40)
    manifest = export_dataset(records, store, tmp_path / "ds", PLATE, golden_ids=["i000", "i001"])
    assert manifest.image_ids["golden"] == ["i000", "i001"]
    assert (tmp_path / "ds" / "images" / "golden" / "i000.jpg").exists()
    assert yaml.safe_load((tmp_path / "ds" / "golden.yaml").read_text())["val"] == "images/golden"


def test_a_picture_of_a_golden_vehicle_may_train_but_the_golden_picture_never_does(
    tmp_path: Path,
) -> None:
    records = [_rec(f"i{k}", group=f"g{k}") for k in range(40)]
    records.append(_rec("sibling", group="g0"))  # same vehicle as the golden image i0
    store = MemoryObjectStore({r.uri: b"x" for r in records})
    manifest = export_dataset(records, store, tmp_path / "ds", PLATE, golden_ids=["i0"])
    assert "sibling" in manifest.image_ids["train"] + manifest.image_ids["val"]
    assert manifest.image_ids["golden"] == ["i0"]
    assert "i0" not in manifest.image_ids["train"] + manifest.image_ids["val"]


def test_version_is_stable_for_the_same_data_and_changes_with_a_label(tmp_path: Path) -> None:
    records, store = _world(40)
    first = export_dataset(records, store, tmp_path / "a", PLATE)
    again = export_dataset(list(reversed(records)), store, tmp_path / "b", PLATE)
    assert first.version == again.version
    changed = [r.model_copy(deep=True) for r in records]
    changed[0].annotations = [_ann(PLATE_ID, 0.4)]
    assert export_dataset(changed, store, tmp_path / "c", PLATE).version != first.version


def test_tasks_have_different_versions(tmp_path: Path) -> None:
    records, store = _world(40)
    plate = export_dataset(records, store, tmp_path / "a", PLATE)
    front = export_dataset(records, store, tmp_path / "b", TRUCK_FRONT)
    assert plate.version != front.version


def test_a_dataset_needs_train_and_validation_images(tmp_path: Path) -> None:
    records, store = _world(1)
    with pytest.raises(DatasetError, match="at least one train"):
        export_dataset(records, store, tmp_path / "ds", PLATE)
    with pytest.raises(DatasetError, match="at least one train"):
        export_dataset([], store, tmp_path / "ds2", PLATE)


def test_an_existing_non_empty_folder_is_refused(tmp_path: Path) -> None:
    records, store = _world(40)
    target = tmp_path / "ds"
    target.mkdir()
    (target / "old.txt").write_text("stale")
    with pytest.raises(DatasetError, match="not empty"):
        export_dataset(records, store, target, PLATE)


def test_the_manifest_can_be_read_back(tmp_path: Path) -> None:
    records, store = _world(40)
    manifest = export_dataset(records, store, tmp_path / "ds", PLATE)
    assert read_manifest(tmp_path / "ds") == manifest


def test_golden_version_only_depends_on_the_golden_images_and_their_labels(tmp_path: Path) -> None:
    records, store = _world(60)
    first = export_dataset(records, store, tmp_path / "a", PLATE, golden_ids=["i000", "i001"])
    # a different training image changes the dataset version but not the golden version
    changed = [r.model_copy(deep=True) for r in records]
    changed[10].annotations = [_ann(PLATE_ID, 0.4)]
    second = export_dataset(changed, store, tmp_path / "b", PLATE, golden_ids=["i000", "i001"])
    assert second.version != first.version
    assert second.golden_version == first.golden_version
    # a changed golden label does change it
    changed[0].annotations = [_ann(PLATE_ID, 0.4)]
    third = export_dataset(changed, store, tmp_path / "c", PLATE, golden_ids=["i000", "i001"])
    assert third.golden_version != first.golden_version


def test_there_is_no_golden_version_without_golden_images(tmp_path: Path) -> None:
    records, store = _world(40)
    assert export_dataset(records, store, tmp_path / "ds", PLATE).golden_version is None


def test_a_background_example_is_exported_for_the_front_finder_as_a_picture_with_no_labels(
    tmp_path: Path,
) -> None:
    rear = _rec("rear", annotations=[])
    rear.background = True
    records = [*_world()[0], rear]
    store = MemoryObjectStore({r.uri: b"x" for r in records})
    manifest = export_dataset(records, store, tmp_path / "ds", TRUCK_FRONT, golden_ids=[])
    split = next(s for s, ids in manifest.image_ids.items() if "rear" in ids)
    assert split in ("train", "val")
    assert (tmp_path / "ds" / "labels" / split / "rear.txt").read_text() == ""
    assert (tmp_path / "ds" / "images" / split / "rear.jpg").exists()


def test_the_exam_and_its_truck_never_go_into_a_detector_data_set(tmp_path: Path) -> None:
    records = [_rec(f"i{k}", group=f"g{k}") for k in range(40)]
    records[5] = records[5].model_copy(update={"exam": True})
    records.append(_rec("sibling", group="g5"))
    store = MemoryObjectStore({r.uri: b"x" for r in records})
    manifest = export_dataset(records, store, tmp_path / "ds", PLATE)
    everywhere = [i for ids in manifest.image_ids.values() for i in ids]
    assert "i5" not in everywhere
    assert "sibling" not in everywhere


def test_a_rejected_rear_teaches_the_front_finder_but_not_the_plate_finder(tmp_path: Path) -> None:
    records = [_rec(f"i{k}") for k in range(40)]
    rear = _rec("rear", annotations=[]).model_copy(update={"background": True})
    records.append(rear)
    store = MemoryObjectStore({r.uri: b"x" for r in records})
    front = export_dataset(records, store, tmp_path / "front", TRUCK_FRONT)
    plate = export_dataset(records, store, tmp_path / "plate", PLATE)
    assert any("rear" in ids for ids in front.image_ids.values())
    assert all("rear" not in ids for ids in plate.image_ids.values())


def _with_rears(n_rears: int = 20) -> tuple[list[ImageRecord], MemoryObjectStore]:
    records, _ = _world()
    for k in range(n_rears):
        rear = _rec(f"rear{k:02d}", annotations=[])
        rear.background = True
        records.append(rear)
    return records, MemoryObjectStore({r.uri: f"bytes-{r.id}".encode() for r in records})


def test_negative_repeat_adds_copies_of_training_rears_only_for_the_front_finder(
    tmp_path: Path,
) -> None:
    records, store = _with_rears()
    manifest = export_dataset(
        records, store, tmp_path / "ds", TRUCK_FRONT, golden_ids=[], negative_repeat=3
    )
    rears = [i for i in manifest.image_ids["train"] if i.startswith("rear")]
    assert manifest.negative_copies == 3 * len(rears) > 0
    train = tmp_path / "ds" / "images" / "train"
    for rear in rears:
        assert (train / f"{rear}__r3.jpg").read_bytes() == f"bytes-{rear}".encode()
        assert (tmp_path / "ds" / "labels" / "train" / f"{rear}__r3.txt").read_text() == ""
        assert not (train / f"{rear}__r4.jpg").exists()
    assert not list((tmp_path / "ds" / "images" / "val").glob("*__r*"))
    assert len(list(train.glob("*__r*"))) == manifest.negative_copies
    assert manifest.counts["train"] == len(manifest.image_ids["train"])  # copies are not counted


def test_no_copies_are_made_by_default_or_for_the_plate_finder(tmp_path: Path) -> None:
    records, store = _with_rears()
    plain = export_dataset(records, store, tmp_path / "a", TRUCK_FRONT, golden_ids=[])
    plate = export_dataset(records, store, tmp_path / "b", PLATE, golden_ids=[], negative_repeat=3)
    assert (plain.negative_copies, plate.negative_copies) == (0, 0)
    assert not list((tmp_path / "a").rglob("*__r*"))
    assert not list((tmp_path / "b").rglob("*__r*"))


def test_the_manifest_reports_the_epoch_size_and_the_share_that_is_repeated_negatives(
    tmp_path: Path,
) -> None:
    records, store = _with_rears()
    manifest = export_dataset(
        records, store, tmp_path / "ds", TRUCK_FRONT, golden_ids=[], negative_repeat=2
    )
    assert manifest.training_size == manifest.counts["train"] + manifest.negative_copies
    assert manifest.negative_share == manifest.negative_copies / manifest.training_size > 0
    empty = export_dataset(records, store, tmp_path / "e", TRUCK_FRONT, golden_ids=[])
    assert empty.negative_share == 0


def test_a_twin_of_a_golden_picture_trains_and_unchecked_pictures_are_counted_as_left_out(
    tmp_path: Path,
) -> None:
    records, store = _world()
    gold = records[0]
    twin = records[1].model_copy(update={"plate_text": "5555"})
    records[1] = twin
    records[0] = gold.model_copy(update={"golden": True, "plate_text": "5555"})
    records.append(_rec("new", status=ReviewStatus.NEW, annotations=[]))
    manifest = export_dataset(records, store, tmp_path / "ds", PLATE, golden_ids=[gold.id])
    assert twin.id in manifest.image_ids["train"] + manifest.image_ids["val"]
    assert gold.id in manifest.image_ids["golden"]
    assert "touches_golden" not in manifest.left_out


def test_the_plate_finder_leaves_out_a_loose_plate_box_but_the_front_finder_keeps_it(
    tmp_path: Path,
) -> None:
    records, store = _world()
    loose = [r.model_copy(update={"plate_box_loose": True}) for r in records[:10]]
    records = loose + records[10:]
    plate = export_dataset(records, store, tmp_path / "plate", PLATE)
    front = export_dataset(records, store, tmp_path / "front", TRUCK_FRONT)
    loose_ids = {r.id for r in loose}
    plate_used = set(plate.image_ids["train"] + plate.image_ids["val"])
    front_used = set(front.image_ids["train"] + front.image_ids["val"])
    assert not loose_ids & plate_used
    assert plate.left_out["loose_plate_box"] == 10
    assert loose_ids <= front_used
    assert "loose_plate_box" not in front.left_out


def test_a_golden_picture_is_not_left_out_for_a_loose_plate_box(tmp_path: Path) -> None:
    records, store = _world()
    gold = records[0].model_copy(update={"golden": True, "plate_box_loose": True})
    records[0] = gold
    manifest = export_dataset(records, store, tmp_path / "ds", PLATE, golden_ids=[gold.id])
    assert gold.id in manifest.image_ids["golden"]
    assert "loose_plate_box" not in manifest.left_out


def _verified(record: ImageRecord) -> ImageRecord:
    update = {"backend_digits": "1871", "backend_plate": Box(cx=0.3, cy=0.4, w=0.1, h=0.05)}
    return record.model_copy(update=update)


def test_the_plate_finder_does_not_train_on_pictures_only_the_ai_accepted(tmp_path: Path) -> None:
    records, store = _world()
    auto = [r.model_copy(update={"status": ReviewStatus.AUTO_ACCEPTED}) for r in records[:20]]
    records = auto + records[20:]
    manifest = export_dataset(records, store, tmp_path / "ds", PLATE)
    used = set(manifest.image_ids["train"] + manifest.image_ids["val"])
    assert not {r.id for r in auto} & used
    assert manifest.left_out == {"ai_only": 20}


def test_a_picture_the_backend_confirmed_trains_the_plate_finder_with_the_box_that_read_it(
    tmp_path: Path,
) -> None:
    records, store = _world()
    waiting = _verified(_rec("seen", status=ReviewStatus.PROPOSED, annotations=[]))
    records.append(waiting)
    store.write_bytes(waiting.uri, b"bytes-seen")
    manifest = export_dataset(records, store, tmp_path / "ds", PLATE)
    assert "seen" in manifest.image_ids["train"]
    label = (tmp_path / "ds" / "labels" / "train" / "seen.txt").read_text()
    assert label == "0 0.300000 0.400000 0.100000 0.050000\n"
    assert "seen" not in manifest.image_ids["val"]  # people's work only checks the model


def test_a_confirmed_picture_trains_the_front_finder_with_the_front_the_gate_found(
    tmp_path: Path,
) -> None:
    records, store = _world()
    waiting = _verified(_rec("seen", status=ReviewStatus.PROPOSED, annotations=[]))
    waiting = waiting.model_copy(update={"backend_front": Box(cx=0.5, cy=0.5, w=0.6, h=0.7)})
    records.append(waiting)
    store.write_bytes(waiting.uri, b"bytes-seen")
    manifest = export_dataset(records, store, tmp_path / "ds", TRUCK_FRONT)
    assert "seen" in manifest.image_ids["train"]
    label = (tmp_path / "ds" / "labels" / "train" / "seen.txt").read_text()
    assert label == "0 0.500000 0.500000 0.600000 0.700000\n"


def test_a_rear_waiting_for_confirmation_never_trains_as_a_front(tmp_path: Path) -> None:
    # Regression: its backend digits and stored front would make a rear train as a front.
    records, store = _world()
    rear = _verified(_rec("rear", status=ReviewStatus.PROPOSED, annotations=[]))
    rear = rear.model_copy(
        update={
            "background": True,
            "backend_front": Box(cx=0.5, cy=0.5, w=0.6, h=0.7),
            "proposals": [Annotation(class_id=REAR_SIDE, box=Box(cx=0.5, cy=0.5, w=0.6, h=0.7))],
        }
    )
    records.append(rear)
    store.write_bytes(rear.uri, b"bytes-rear")
    manifest = export_dataset(records, store, tmp_path / "ds", TRUCK_FRONT)
    assert "rear" not in manifest.image_ids["train"] + manifest.image_ids["val"]


def test_a_confirmed_picture_without_a_stored_front_does_not_train_the_front_finder(
    tmp_path: Path,
) -> None:
    records, store = _world()
    waiting = _verified(_rec("seen", status=ReviewStatus.PROPOSED, annotations=[]))
    records.append(waiting)
    store.write_bytes(waiting.uri, b"bytes-seen")
    manifest = export_dataset(records, store, tmp_path / "ds", TRUCK_FRONT)
    assert "seen" not in manifest.image_ids["train"] + manifest.image_ids["val"]


def test_the_front_finder_still_trains_on_pictures_the_ai_accepted(tmp_path: Path) -> None:
    records, store = _world()
    auto = [r.model_copy(update={"status": ReviewStatus.AUTO_ACCEPTED}) for r in records[:20]]
    manifest = export_dataset(auto + records[20:], store, tmp_path / "ds", TRUCK_FRONT)
    assert "ai_only" not in manifest.left_out
    assert {r.id for r in auto} & set(manifest.image_ids["train"])


def test_a_rejected_picture_is_not_brought_back_by_the_backend(tmp_path: Path) -> None:
    records, store = _world()
    rejected = _verified(_rec("no", status=ReviewStatus.UNUSABLE, annotations=[]))
    records.append(rejected)
    store.write_bytes(rejected.uri, b"bytes-no")
    manifest = export_dataset(records, store, tmp_path / "ds", PLATE)
    assert "no" not in manifest.image_ids["train"] + manifest.image_ids["val"]


def test_a_picture_the_ai_accepted_and_the_backend_confirmed_still_trains_the_plate_finder(
    tmp_path: Path,
) -> None:
    records, store = _world()
    both = _verified(_rec("both", status=ReviewStatus.AUTO_ACCEPTED))
    records.append(both)
    store.write_bytes(both.uri, b"bytes-both")
    manifest = export_dataset(records, store, tmp_path / "ds", PLATE)
    assert "both" in manifest.image_ids["train"]
    assert "ai_only" not in manifest.left_out
