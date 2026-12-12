from typing import Any

import pytest
from anpr_core.boxes import Box
from anpr_core.fakes import (
    FakeUrlSigner,
    MemoryJobRepository,
    MemoryModelRepository,
    MemoryRecordRepository,
)
from anpr_core.gate import Metrics
from anpr_core.jobs import JobKind, JobRecord, JobStatus
from anpr_core.labels import Annotation
from anpr_core.models import ModelRecord, ModelStatus
from anpr_core.ocr import OcrMetrics
from anpr_core.records import ImageRecord, ReviewStatus
from anpr_gcp.compute import LaunchError
from anpr_hub.api import MAX_PAGE, Hub, HubDeps
from hub_support import NOW, TOKEN, World, build_hub


@pytest.fixture
def world() -> World:
    return build_hub()


def _image(
    image_id: str, status: ReviewStatus = ReviewStatus.NEW, **changes: object
) -> ImageRecord:
    record = ImageRecord(
        id=image_id,
        uri=f"gs://hub/images/{image_id}.jpg",
        width=100,
        height=50,
        device="d",
        group=image_id,
        status=status,
    )
    return record.model_copy(update=changes)


def _proposal(confidence: float) -> Annotation:
    return Annotation(
        class_id=0, box=Box(cx=0.5, cy=0.5, w=0.2, h=0.1), confidence=confidence, origin="ai"
    )


TRUCK_BOX = {"class_id": 1, "box": {"cx": 0.5, "cy": 0.4, "w": 0.5, "h": 0.6}}
PLATE_BOX = {"class_id": 0, "box": {"cx": 0.5, "cy": 0.5, "w": 0.2, "h": 0.1}}
REVIEW_BODY = {"annotations": [TRUCK_BOX, PLATE_BOX], "plate_text": "1871"}


# --- auth and routing ------------------------------------------------------------------


def test_health_needs_no_token(world: World) -> None:
    assert world.call("GET", "/api/health", token=None).status == 200


@pytest.mark.parametrize("token", [None, "", "wrong", TOKEN[:-1], TOKEN + "x"])
def test_every_other_route_needs_the_exact_token(world: World, token: str | None) -> None:
    for path in ("/api/stats", "/api/images", "/api/jobs", "/api/models"):
        assert world.call("GET", path, token=token).status == 401


def test_unknown_paths_and_wrong_methods(world: World) -> None:
    assert world.call("GET", "/api/nothing").status == 404
    assert world.call("DELETE", "/api/images").status == 405
    assert world.call("GET", "/api/images/bad id!").status == 404


def test_a_short_token_is_refused_at_start_up() -> None:
    deps = HubDeps(
        records=MemoryRecordRepository(),
        models=MemoryModelRepository(),
        jobs=MemoryJobRepository(),
        signer=FakeUrlSigner(),
        launch=lambda job: "z",
        vm_exists=lambda job: True,
        clock=lambda: NOW,
        new_id=lambda: "x",
        token="short",
    )
    with pytest.raises(ValueError, match="at least"):
        Hub(deps)


# --- images ----------------------------------------------------------------------------


def test_images_are_listed_with_signed_links_and_the_total(world: World) -> None:
    world.records.save(_image("a"))
    world.records.save(_image("b"))
    response = world.call("GET", "/api/images")
    assert response.status == 200
    body = response.body
    assert isinstance(body, dict)
    assert body["total"] == 2
    first = body["items"][0]
    assert first["url"] == "https://signed.example/hub/images/a.jpg"


def test_a_page_keeps_its_order_when_the_links_are_signed_side_by_side(world: World) -> None:
    for n in range(30):
        world.records.save(_image(f"i{n:02d}"))
    response = world.call("GET", "/api/images", query={"limit": "30"})
    ids = [i["id"] for i in response.body["items"]]  # type: ignore[index]
    assert ids == [f"i{n:02d}" for n in range(30)]
    assert all(i["url"].endswith(f"{i['id']}.jpg") for i in response.body["items"])  # type: ignore[index]


def test_the_review_queue_shows_the_least_confident_images_first(world: World) -> None:
    world.records.save(_image("sure", ReviewStatus.PROPOSED, proposals=[_proposal(0.99)]))
    world.records.save(_image("unsure", ReviewStatus.PROPOSED, proposals=[_proposal(0.30)]))
    world.records.save(_image("empty", ReviewStatus.PROPOSED))
    response = world.call("GET", "/api/images", query={"status": "proposed"})
    assert [i["id"] for i in response.body["items"]] == ["unsure", "empty", "sure"]  # type: ignore[index]


def test_the_audit_queue_only_holds_auto_accepted_images_flagged_for_a_check(world: World) -> None:
    world.records.save(_image("flagged", ReviewStatus.AUTO_ACCEPTED, audit_pending=True))
    world.records.save(_image("plain", ReviewStatus.AUTO_ACCEPTED))
    response = world.call("GET", "/api/images", query={"status": "audit"})
    assert [i["id"] for i in response.body["items"]] == ["flagged"]  # type: ignore[index]


def test_paging(world: World) -> None:
    for n in range(5):
        world.records.save(_image(f"i{n}"))
    response = world.call("GET", "/api/images", query={"limit": "2", "offset": "2"})
    assert [i["id"] for i in response.body["items"]] == ["i2", "i3"]  # type: ignore[index]
    assert response.body["total"] == 5  # type: ignore[index]


@pytest.mark.parametrize(
    "query",
    [
        {"limit": "0"},
        {"limit": str(MAX_PAGE + 1)},
        {"limit": "x"},
        {"offset": "-1"},
        {"status": "nonsense"},
    ],
)
def test_bad_list_queries_are_rejected(world: World, query: dict[str, str]) -> None:
    assert world.call("GET", "/api/images", query=query).status == 422


def test_one_image_can_be_fetched_or_is_not_found(world: World) -> None:
    world.records.save(_image("a"))
    assert world.call("GET", "/api/images/a").status == 200
    assert world.call("GET", "/api/images/zzz").status == 404


def test_a_review_stores_human_annotations_and_clears_the_audit_flag(world: World) -> None:
    world.records.save(_image("a", ReviewStatus.AUTO_ACCEPTED, audit_pending=True))
    response = world.call("PUT", "/api/images/a/review", REVIEW_BODY)
    assert response.status == 200
    saved = world.records.get("a")
    assert saved is not None
    assert saved.status is ReviewStatus.REVIEWED
    assert saved.audit_pending is False
    assert [(a.class_id, a.origin) for a in saved.annotations] == [(1, "human"), (0, "human")]


def test_an_image_without_a_truck_front_cannot_be_accepted(world: World) -> None:
    """The vehicle front is what the whole system reads the plate from."""
    world.records.save(_image("a", ReviewStatus.PROPOSED))
    only_plate = {"annotations": [PLATE_BOX], "plate_text": "1871"}
    response = world.call("PUT", "/api/images/a/review", only_plate)
    assert response.status == 422
    assert "truck front" in response.body["error"]  # type: ignore[index]
    saved = world.records.get("a")
    assert saved is not None
    assert saved.status is ReviewStatus.PROPOSED
    assert (
        world.call(
            "PUT", "/api/images/a/review", {"annotations": [], "plate_unreadable": True}
        ).status
        == 422
    )


REAR_BOX = {"class_id": 2, "box": {"cx": 0.5, "cy": 0.4, "w": 0.6, "h": 0.6}}


def test_an_image_showing_only_a_rear_is_accepted_as_a_vehicle_to_ignore(world: World) -> None:
    world.records.save(_image("a", ReviewStatus.PROPOSED))
    response = world.call("PUT", "/api/images/a/review", {"annotations": [REAR_BOX]})
    assert response.status == 200
    saved = world.records.get("a")
    assert saved is not None
    assert (saved.status, saved.background) == (ReviewStatus.REVIEWED, True)
    assert [a.class_id for a in saved.annotations] == [2]
    assert (saved.plate_text, saved.plate_unreadable) == (None, False)


def test_a_rear_has_no_plate_to_type(world: World) -> None:
    world.records.save(_image("a", ReviewStatus.PROPOSED))
    body = {"annotations": [REAR_BOX], "plate_text": "1871"}
    assert world.call("PUT", "/api/images/a/review", body).status == 422


def test_a_rear_box_on_the_front_is_refused_and_changes_nothing(world: World) -> None:
    world.records.save(_image("a", ReviewStatus.PROPOSED))
    body = {"annotations": [TRUCK_BOX, REAR_BOX, PLATE_BOX], "plate_text": "1871"}
    response = world.call("PUT", "/api/images/a/review", body)
    assert response.status == 422
    assert "one or the other" in response.body["error"]  # type: ignore[index]
    saved = world.records.get("a")
    assert saved is not None
    assert (saved.status, saved.annotations) == (ReviewStatus.PROPOSED, [])


def test_a_rear_of_another_vehicle_may_sit_beside_the_front(world: World) -> None:
    world.records.save(_image("a", ReviewStatus.PROPOSED))
    beside = {"class_id": 2, "box": {"cx": 0.9, "cy": 0.2, "w": 0.1, "h": 0.2}}
    small_front = {"class_id": 1, "box": {"cx": 0.3, "cy": 0.4, "w": 0.4, "h": 0.6}}
    body = {"annotations": [small_front, beside, PLATE_BOX], "plate_text": "1871"}
    assert world.call("PUT", "/api/images/a/review", body).status == 200
    saved = world.records.get("a")
    assert saved is not None
    assert saved.background is False


def test_only_the_vehicle_nearest_the_camera_may_be_marked(world: World) -> None:
    world.records.save(_image("a", ReviewStatus.PROPOSED))
    second = {"class_id": 1, "box": {"cx": 0.2, "cy": 0.3, "w": 0.1, "h": 0.1}}
    response = world.call(
        "PUT",
        "/api/images/a/review",
        {"annotations": [TRUCK_BOX, second, PLATE_BOX], "plate_text": "1871"},
    )
    assert response.status == 422
    assert "nearest the camera" in response.body["error"]  # type: ignore[index]
    saved = world.records.get("a")
    assert saved is not None
    assert saved.status is ReviewStatus.PROPOSED


def test_a_review_records_when_the_decision_was_made(world: World) -> None:
    world.records.save(_image("a", ReviewStatus.PROPOSED))
    world.call("PUT", "/api/images/a/review", REVIEW_BODY)
    saved = world.records.get("a")
    assert saved is not None
    assert saved.reviewed_at == NOW


def test_a_wrong_decision_can_be_taken_back_to_the_review_queue(world: World) -> None:
    proposal = Annotation(
        class_id=1, box=Box(cx=0.5, cy=0.4, w=0.5, h=0.6), confidence=0.9, origin="ai"
    )
    for status in (ReviewStatus.REVIEWED, ReviewStatus.AUTO_ACCEPTED, ReviewStatus.UNUSABLE):
        world.records.save(
            _image(
                "a",
                status,
                proposals=[proposal],
                annotations=[proposal],
                golden=status is ReviewStatus.REVIEWED,
                audit_pending=status is ReviewStatus.AUTO_ACCEPTED,
            )
        )
        assert world.call("PUT", "/api/images/a/reopen").status == 200
        back = world.records.get("a")
        assert back is not None
        assert (back.status, back.annotations, back.golden, back.audit_pending) == (
            ReviewStatus.PROPOSED,
            [],
            False,
            False,
        )
        assert back.proposals == [proposal]  # the AI's suggestions are still there to start from
    assert world.call("PUT", "/api/images/ghost/reopen").status == 404


def test_reviewed_images_are_listed_newest_decision_first(world: World) -> None:
    for name, when in (
        ("old", "2026-12-01T10:00:00Z"),
        ("new", "2026-12-05T10:00:00Z"),
        ("mid", "2026-12-03T10:00:00Z"),
    ):
        world.records.save(_image(name, ReviewStatus.REVIEWED, reviewed_at=when))
    response = world.call("GET", "/api/images", query={"status": "reviewed"})
    assert [i["id"] for i in response.body["items"]] == ["new", "mid", "old"]  # type: ignore[index]


def test_the_golden_queue_holds_only_golden_images(world: World) -> None:
    world.records.save(_image("g", ReviewStatus.REVIEWED, golden=True))
    world.records.save(_image("r", ReviewStatus.REVIEWED))
    response = world.call("GET", "/api/images", query={"status": "golden"})
    assert [i["id"] for i in response.body["items"]] == ["g"]  # type: ignore[index]


def test_the_golden_set_is_created_from_reviewed_images_one_per_vehicle(world: World) -> None:
    for n in range(30):
        world.records.save(_image(f"r{n}", ReviewStatus.REVIEWED, group=f"g{n}"))
    world.records.save(_image("auto", ReviewStatus.AUTO_ACCEPTED, group="ga"))
    response = world.call("POST", "/api/golden/sample", {"count": 20})
    assert response.body == {"added": 20, "golden_total": 20}
    golden = [r for r in world.records.list() if r.golden]
    assert len(golden) == 20
    assert all(r.status is ReviewStatus.REVIEWED for r in golden)
    # asking again changes nothing, and a bigger target only tops it up
    assert world.call("POST", "/api/golden/sample", {"count": 20}).body == {
        "added": 0,
        "golden_total": 20,
    }
    assert world.call("POST", "/api/golden/sample", {"count": 25}).body == {
        "added": 5,
        "golden_total": 25,
    }


@pytest.mark.parametrize("body", [{"count": 5}, {"count": 5000}, {"count": "many"}, {"size": 30}])
def test_a_silly_golden_size_is_refused(world: World, body: object) -> None:
    assert world.call("POST", "/api/golden/sample", body).status == 422


def _run(job_id: str, started: str | None, status: JobStatus = JobStatus.SUCCEEDED) -> JobRecord:
    return JobRecord(
        id=job_id,
        kind=JobKind.TRAIN,
        status=status,
        created_at="2026-12-01T00:00:00Z",
        started_at=started,
    )


def test_a_top_up_takes_only_checks_made_after_the_newest_runs_start(world: World) -> None:
    world.records.save(_image("old", ReviewStatus.REVIEWED, reviewed_at="2026-12-01T00:00:00Z"))
    world.records.save(_image("new", ReviewStatus.REVIEWED, reviewed_at="2026-12-03T00:00:00Z"))
    world.jobs.save(_run("j", "2026-12-02T00:00:00Z"))
    assert world.call("POST", "/api/golden/sample", {"count": 20}).body == {
        "added": 1,
        "golden_total": 1,
    }
    assert [r.id for r in world.records.list() if r.golden] == ["new"]


def test_a_top_up_waits_while_a_running_job_has_no_start_time(world: World) -> None:
    world.jobs.save(_run("j", None, JobStatus.RUNNING))
    assert world.call("POST", "/api/golden/sample", {"count": 20}).status == 409
    assert world.call("POST", "/api/exam/sample", {}).status == 409


def test_golden_pictures_are_refused_while_a_plate_reader_is_in_use(world: World) -> None:
    world.models.save(_reader("r1", ModelStatus.CHAMPION, 0.65))
    world.records.save(_image("a", ReviewStatus.REVIEWED))
    assert world.call("POST", "/api/golden/sample", {"count": 20}).status == 409
    assert world.call("PUT", "/api/images/a/golden", {"golden": True}).status == 409
    assert not world.records.get("a").golden  # type: ignore[union-attr]  # saved above


def test_with_a_reader_in_use_golden_can_still_be_turned_off_and_the_exam_topped_up(
    world: World,
) -> None:
    world.models.save(_reader("r1", ModelStatus.CHAMPION, 0.65))
    world.records.save(_image("g", ReviewStatus.REVIEWED, golden=True))
    world.records.save(_image("f", ReviewStatus.REVIEWED, event_id="e", near_enough=True))
    assert world.call("PUT", "/api/images/g/golden", {"golden": False}).status == 200
    assert world.call("POST", "/api/exam/sample", {"fronts": 5}).body == {
        "added": 1,
        "exam_total": 1,
    }


def test_the_plate_text_is_tidied_and_stored_with_the_review(world: World) -> None:
    world.records.save(_image("a", ReviewStatus.PROPOSED))
    body = {"annotations": [TRUCK_BOX, PLATE_BOX], "plate_text": " 283 th "}
    assert world.call("PUT", "/api/images/a/review", body).status == 200
    saved = world.records.get("a")
    assert saved is not None
    assert (saved.plate_text, saved.plate_unreadable) == ("283TH", False)


def test_an_unreadable_plate_is_stored_as_such_without_text(world: World) -> None:
    world.records.save(_image("a", ReviewStatus.PROPOSED))
    body = {"annotations": [TRUCK_BOX, PLATE_BOX], "plate_unreadable": True}
    assert world.call("PUT", "/api/images/a/review", body).status == 200
    saved = world.records.get("a")
    assert saved is not None
    assert (saved.plate_text, saved.plate_unreadable) == (None, True)


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"plate_text": "ABC"},
        {"plate_text": ""},
        {"plate_text": "1871", "plate_unreadable": True},
    ],
)
def test_an_accepted_image_needs_a_valid_plate_number_or_the_unreadable_tick(
    world: World, extra: dict[str, object]
) -> None:
    world.records.save(_image("a", ReviewStatus.PROPOSED))
    body = {"annotations": [TRUCK_BOX, PLATE_BOX], **extra}
    assert world.call("PUT", "/api/images/a/review", body).status == 422
    saved = world.records.get("a")
    assert saved is not None
    assert saved.status is ReviewStatus.PROPOSED


def test_rejecting_an_image_needs_no_plate_and_clears_any_typed_one(world: World) -> None:
    world.records.save(_image("a", ReviewStatus.REVIEWED, plate_text="1871"))
    assert (
        world.call("PUT", "/api/images/a/review", {"annotations": [], "unusable": True}).status
        == 200
    )
    saved = world.records.get("a")
    assert saved is not None
    assert (saved.plate_text, saved.plate_unreadable) == (None, False)


def test_the_device_read_is_offered_as_a_suggestion_from_the_file_name(world: World) -> None:
    named = _image("a").model_copy(
        update={"uri": "gs://hub/images/20261128_061953_947445_1568MH_vehicle.jpg"}
    )
    world.records.save(named)
    view = world.call("GET", "/api/images/a").body
    assert view["suggested_plate"] == "1568MH"  # type: ignore[index]
    assert view["plate_text"] is None  # type: ignore[index]


def test_images_that_still_need_a_plate_number_have_their_own_queue(world: World) -> None:
    world.records.save(_image("needs", ReviewStatus.REVIEWED))
    world.records.save(_image("typed", ReviewStatus.REVIEWED, plate_text="1871"))
    world.records.save(_image("blurred", ReviewStatus.REVIEWED, plate_unreadable=True))
    world.records.save(_image("waiting", ReviewStatus.PROPOSED))
    response = world.call("GET", "/api/images", query={"status": "needs_plate"})
    assert [i["id"] for i in response.body["items"]] == ["needs"]  # type: ignore[index]


def test_the_missing_plate_queue_puts_golden_images_first(world: World) -> None:
    world.records.save(_image("a-plain", ReviewStatus.REVIEWED))
    world.records.save(_image("z-golden", ReviewStatus.REVIEWED, golden=True))
    world.records.save(_image("m-plain", ReviewStatus.REVIEWED))
    response = world.call("GET", "/api/images", query={"status": "needs_plate"})
    assert [i["id"] for i in response.body["items"]] == ["z-golden", "a-plain", "m-plain"]  # type: ignore[index]


def test_stats_count_the_typed_and_unreadable_plates(world: World) -> None:
    world.records.save(_image("a", ReviewStatus.REVIEWED, plate_text="1871"))
    world.records.save(_image("b", ReviewStatus.REVIEWED, plate_unreadable=True))
    world.records.save(_image("c", ReviewStatus.REVIEWED))
    images = world.call("GET", "/api/stats").body["images"]  # type: ignore[index]
    assert (images["plates_typed"], images["plates_unreadable"]) == (1, 1)


def test_an_image_can_always_be_rejected_and_a_rejected_one_can_be_restored(world: World) -> None:
    world.records.save(_image("a", ReviewStatus.UNUSABLE))
    assert world.call("PUT", "/api/images/a/review", REVIEW_BODY).status == 200
    restored = world.records.get("a")
    assert restored is not None
    assert restored.status is ReviewStatus.REVIEWED
    assert (
        world.call("PUT", "/api/images/a/review", {"annotations": [], "unusable": True}).status
        == 200
    )


def test_marking_an_image_unusable_also_removes_it_from_the_golden_set(world: World) -> None:
    world.records.save(_image("a", ReviewStatus.REVIEWED, golden=True))
    world.call("PUT", "/api/images/a/review", {"annotations": [], "unusable": True})
    saved = world.records.get("a")
    assert saved is not None
    assert (saved.status, saved.golden) == (ReviewStatus.UNUSABLE, False)


@pytest.mark.parametrize(
    "body",
    [
        None,
        {},
        {"annotations": [TRUCK_BOX, {"class_id": 9, "box": PLATE_BOX["box"]}]},
        {
            "annotations": [
                TRUCK_BOX,
                {"class_id": 0, "box": {"cx": 0.99, "cy": 0.5, "w": 0.2, "h": 0.1}},
            ]
        },
        {"annotations": [], "unknown": 1},
    ],
)
def test_invalid_review_bodies_are_rejected_and_change_nothing(world: World, body: object) -> None:
    world.records.save(_image("a", ReviewStatus.PROPOSED))
    assert world.call("PUT", "/api/images/a/review", body).status == 422
    saved = world.records.get("a")
    assert saved is not None
    assert saved.status is ReviewStatus.PROPOSED


def test_reviewing_an_unknown_image_is_a_404(world: World) -> None:
    assert world.call("PUT", "/api/images/nope/review", REVIEW_BODY).status == 404


def test_only_reviewed_images_can_join_the_golden_set(world: World) -> None:
    world.records.save(_image("auto", ReviewStatus.AUTO_ACCEPTED))
    world.records.save(_image("human", ReviewStatus.REVIEWED))
    assert world.call("PUT", "/api/images/auto/golden", {"golden": True}).status == 409
    assert world.call("PUT", "/api/images/human/golden", {"golden": True}).status == 200
    human = world.records.get("human")
    assert human is not None
    assert human.golden is True
    assert world.call("PUT", "/api/images/human/golden", {"golden": False}).status == 200


# --- jobs ------------------------------------------------------------------------------


def test_creating_a_job_validates_saves_and_launches_a_worker(world: World) -> None:
    response = world.call(
        "POST", "/api/jobs", {"kind": "train", "params": {"task": "plate", "epochs": 5}}
    )
    assert response.status == 201
    assert world.launched == ["job1"]
    saved = world.jobs.get("job1")
    assert saved is not None
    assert (saved.kind, saved.status, saved.created_at) == (JobKind.TRAIN, JobStatus.QUEUED, NOW)
    assert saved.params["epochs"] == 5
    assert saved.params["device"] == "0"  # defaults are written down explicitly
    assert response.body["worker"] == "g2-standard-4 in asia-south1-b"  # type: ignore[index]


@pytest.mark.parametrize(
    "body",
    [
        {"kind": "mine"},
        {"kind": "train", "params": {}},
        {"kind": "train", "params": {"task": "plate", "epochs": 0}},
        {"kind": "train", "params": {"task": "plate_digits"}},
        {"kind": "train", "params": {"task": "plate_ocr"}},
        {"kind": "train", "params": {"task": "nonsense"}},
        {"kind": "ingest", "params": {"prefix": "gs://b/", "extra": 1}},
        {"params": {}},
        None,
    ],
)
def test_bad_job_requests_start_nothing(world: World, body: object) -> None:
    assert world.call("POST", "/api/jobs", body).status == 422
    assert world.launched == []
    assert world.jobs.list() == []


def test_only_one_job_may_be_active_at_a_time(world: World) -> None:
    ingest = {"kind": "ingest", "params": {"prefix": "gs://b/"}}
    assert world.call("POST", "/api/jobs", ingest).status == 201
    blocked = world.call("POST", "/api/jobs", ingest)
    assert blocked.status == 409
    assert "job1" in blocked.body["error"]  # type: ignore[index]
    assert world.launched == ["job1"]


def test_training_jobs_for_different_models_may_run_together(world: World) -> None:
    plate = {"kind": "train", "params": {"task": "plate"}}
    front = {"kind": "train", "params": {"task": "truck_front"}}
    reader = {"kind": "train_ocr"}
    assert world.call("POST", "/api/jobs", plate).status == 201
    assert world.call("POST", "/api/jobs", front).status == 201
    assert world.call("POST", "/api/jobs", reader).status == 201
    assert world.call("POST", "/api/jobs", plate).status == 409  # the same model twice
    assert world.call("POST", "/api/jobs", reader).status == 409
    assert world.call("POST", "/api/jobs", {"kind": "tidy"}).status == 409  # data work is alone
    assert world.launched == ["job1", "job2", "job3"]


def test_a_data_job_blocks_training(world: World) -> None:
    assert world.call("POST", "/api/jobs", {"kind": "tidy"}).status == 201
    assert world.call("POST", "/api/jobs", {"kind": "train_ocr"}).status == 409


def test_a_tidy_job_needs_no_settings_and_rejects_unknown_ones(world: World) -> None:
    assert world.call("POST", "/api/jobs", {"kind": "tidy"}).status == 201
    saved = world.jobs.get("job1")
    assert saved is not None
    assert saved.params == {
        "auto_accept_min_confidence": 0.7,
        "audit_fraction": 0.1,
        "best_plate_only": True,
    }
    world.jobs.save(saved.model_copy(update={"status": JobStatus.SUCCEEDED}))
    bad = {"kind": "tidy", "params": {"surprise": 1}}
    assert world.call("POST", "/api/jobs", bad).status == 422


def _running_job(world: World, *, started: str = NOW) -> JobRecord:
    job = JobRecord(
        id="lost1",
        kind=JobKind.TRAIN,
        params={"task": "plate"},
        status=JobStatus.RUNNING,
        created_at=started,
        started_at=started,
        launched_at=started,
    )
    world.jobs.save(job)
    return job


def test_a_job_whose_machine_was_reclaimed_is_started_again(world: World) -> None:
    """Regression: a spot machine was reclaimed mid-training and the job stayed "running" (L24)."""
    _running_job(world)
    world.lost.add("lost1")
    world.now = "2026-12-04T20:10:00Z"
    response = world.call("GET", "/api/jobs")
    assert response.status == 200
    job = world.jobs.get("lost1")
    assert job is not None
    assert (job.status, job.attempts, job.started_at, job.launched_at) == (
        JobStatus.QUEUED,
        2,
        None,
        "2026-12-04T20:10:00Z",
    )
    assert "restarted (attempt 2)" in job.message
    assert world.launched == ["lost1"]  # the same job, on a new machine


def test_a_lost_job_is_given_up_after_three_attempts_with_a_clear_reason(world: World) -> None:
    job = _running_job(world).model_copy(update={"attempts": 3})
    world.jobs.save(job)
    world.lost.add("lost1")
    world.now = "2026-12-04T20:10:00Z"
    world.call("GET", "/api/jobs")
    failed = world.jobs.get("lost1")
    assert failed is not None
    assert failed.status is JobStatus.FAILED
    assert "lost 3 times" in failed.message
    assert world.launched == []
    # and it no longer blocks a new job
    world.lost.clear()
    assert (
        world.call("POST", "/api/jobs", {"kind": "ingest", "params": {"prefix": "gs://b/"}}).status
        == 201
    )


def test_a_machine_that_is_still_there_is_left_alone(world: World) -> None:
    _running_job(world)
    world.now = "2026-12-04T20:30:00Z"
    world.call("GET", "/api/jobs")
    job = world.jobs.get("lost1")
    assert job is not None
    assert (job.status, job.attempts) == (JobStatus.RUNNING, 1)


def test_a_new_machine_gets_a_few_minutes_before_it_counts_as_lost(world: World) -> None:
    _running_job(world)
    world.lost.add("lost1")
    world.now = "2026-12-04T20:03:00Z"  # three minutes after the machine was asked for
    world.call("GET", "/api/jobs")
    job = world.jobs.get("lost1")
    assert job is not None
    assert job.status is JobStatus.RUNNING


def test_when_google_cannot_say_whether_the_machine_exists_nothing_is_changed(world: World) -> None:
    _running_job(world)
    world.lost.add("lost1")
    world.check_error = LaunchError("HTTP 503 while looking for anpr-job-lost1")
    world.now = "2026-12-04T20:30:00Z"
    world.call("GET", "/api/jobs")
    job = world.jobs.get("lost1")
    assert job is not None
    assert (job.status, job.attempts) == (JobStatus.RUNNING, 1)


def test_finished_jobs_are_never_checked(world: World) -> None:
    done = _running_job(world).model_copy(update={"status": JobStatus.SUCCEEDED})
    world.jobs.save(done)
    world.lost.add("lost1")  # of course its machine is gone: it deleted itself
    world.now = "2026-12-04T20:30:00Z"
    world.call("GET", "/api/jobs")
    after = world.jobs.get("lost1")
    assert after is not None
    assert after.status is JobStatus.SUCCEEDED


def test_a_restart_that_cannot_launch_fails_the_job_with_the_reason(world: World) -> None:
    _running_job(world)
    world.lost.add("lost1")
    world.launch_error = LaunchError("no capacity anywhere")
    world.now = "2026-12-04T20:10:00Z"
    world.call("GET", "/api/jobs")
    job = world.jobs.get("lost1")
    assert job is not None
    assert job.status is JobStatus.FAILED
    assert "no capacity anywhere" in job.message


def test_a_plate_reader_training_job_takes_its_own_settings(world: World) -> None:
    response = world.call("POST", "/api/jobs", {"kind": "train_ocr", "params": {"epochs": 80}})
    assert response.status == 201
    saved = world.jobs.get("job1")
    assert saved is not None
    assert saved.kind is JobKind.TRAIN_OCR
    assert (saved.params["epochs"], saved.params["batch"], saved.params["device"]) == (80, 32, "0")
    world.jobs.save(saved.model_copy(update={"status": JobStatus.SUCCEEDED}))
    for bad in ({"epochs": 0}, {"task": "plate"}, {"val_fraction": 1.2}):
        assert world.call("POST", "/api/jobs", {"kind": "train_ocr", "params": bad}).status == 422


def test_a_finished_job_no_longer_blocks_new_ones(world: World) -> None:
    ingest = {"kind": "ingest", "params": {"prefix": "gs://b/"}}
    world.call("POST", "/api/jobs", ingest)
    first = world.jobs.get("job1")
    assert first is not None
    world.jobs.save(first.model_copy(update={"status": JobStatus.SUCCEEDED}))
    assert world.call("POST", "/api/jobs", ingest).status == 201


def test_a_job_whose_worker_died_stops_blocking_after_six_hours(world: World) -> None:
    ingest = {"kind": "ingest", "params": {"prefix": "gs://b/"}}
    world.call("POST", "/api/jobs", ingest)
    world.now = "2026-12-05T02:00:01Z"  # six hours and a second later
    assert world.call("POST", "/api/jobs", ingest).status == 201


def test_a_launch_failure_marks_the_job_failed_and_says_why(world: World) -> None:
    world.launch_error = LaunchError("no zone has capacity")
    response = world.call("POST", "/api/jobs", {"kind": "ingest", "params": {"prefix": "gs://b/"}})
    assert response.status == 502
    saved = world.jobs.get("job1")
    assert saved is not None
    assert saved.status is JobStatus.FAILED
    assert "no zone has capacity" in saved.message
    # a failed launch must not block the next attempt
    world.launch_error = None
    assert (
        world.call("POST", "/api/jobs", {"kind": "ingest", "params": {"prefix": "gs://b/"}}).status
        == 201
    )


def test_jobs_can_be_listed_and_fetched(world: World) -> None:
    world.call("POST", "/api/jobs", {"kind": "ingest", "params": {"prefix": "gs://b/"}})
    assert [j["id"] for j in world.call("GET", "/api/jobs").body["items"]] == ["job1"]  # type: ignore[index]
    assert world.call("GET", "/api/jobs/job1").status == 200
    assert world.call("GET", "/api/jobs/zzz").status == 404


# --- models and stats ------------------------------------------------------------------


def _model(model_id: str, status: ModelStatus, quality: float | None) -> ModelRecord:
    metrics = (
        None
        if quality is None
        else Metrics(
            golden_version="g1",
            images=200,
            map50=0.9,
            map50_95=quality,
            per_class_map50_95={"plate": quality},
        )
    )
    return ModelRecord(
        id=model_id,
        task="plate",
        parent_id=None,
        dataset_version=None,
        weights_uri=f"gs://hub/{model_id}.pt",
        created_at=NOW,
        status=status,
        metrics=metrics,
    )


def _listed(world: World) -> dict[str, Any]:
    body: Any = world.call("GET", "/api/models").body
    return {item["id"]: item for item in body["items"]}


def test_the_models_list_gives_each_candidate_the_answer_promote_would_give(world: World) -> None:
    world.models.save(_model("old", ModelStatus.CHAMPION, 0.60))
    world.models.save(_model("good", ModelStatus.CANDIDATE, 0.70))
    world.models.save(_model("weak", ModelStatus.CANDIDATE, 0.55))
    listed = _listed(world)
    assert listed["old"]["promotion"] is None
    assert listed["good"]["promotion"] == {"promoted": True, "reasons": []}
    refused: Any = world.call("POST", "/api/models/weak/promote").body
    assert listed["weak"]["promotion"] == {"promoted": False, "reasons": refused["reasons"]}
    assert _listed(world)["weak"]["status"] == "candidate"


def test_a_better_candidate_is_promoted_through_the_gate(world: World) -> None:
    world.models.save(_model("old", ModelStatus.CHAMPION, 0.60))
    world.models.save(_model("new", ModelStatus.CANDIDATE, 0.70))
    response = world.call("POST", "/api/models/new/promote")
    assert response.body == {"promoted": True, "reasons": []}
    champion = world.models.get("new")
    assert champion is not None
    assert champion.status is ModelStatus.CHAMPION


def test_a_candidate_without_metrics_is_refused_with_reasons(world: World) -> None:
    world.models.save(_model("old", ModelStatus.CHAMPION, 0.60))
    world.models.save(_model("new", ModelStatus.CANDIDATE, None))
    response = world.call("POST", "/api/models/new/promote")
    assert response.status == 200
    assert response.body["promoted"] is False  # type: ignore[index]
    assert "golden-set score" in response.body["reasons"][0]  # type: ignore[index]


def test_promotion_errors(world: World) -> None:
    world.models.save(_model("old", ModelStatus.CHAMPION, 0.60))
    assert world.call("POST", "/api/models/ghost/promote").status == 404
    world.models.save(_model("gone", ModelStatus.RETIRED, 0.50))
    refused = world.call("POST", "/api/models/gone/promote")
    assert refused.status == 409
    assert "put it back in use" in refused.body["error"]  # type: ignore[index]


def test_choosing_the_model_that_is_already_chosen_is_not_an_error(world: World) -> None:
    world.models.save(_model("old", ModelStatus.CHAMPION, 0.60))
    response = world.call("POST", "/api/models/old/promote")
    assert response.status == 200
    assert response.body == {"promoted": True, "reasons": []}


def test_models_can_be_listed_by_task(world: World) -> None:
    world.models.save(_model("old", ModelStatus.CHAMPION, 0.60))
    assert len(world.call("GET", "/api/models", query={"task": "plate"}).body["items"]) == 1  # type: ignore[index]
    assert world.call("GET", "/api/models", query={"task": "truck_front"}).body["items"] == []  # type: ignore[index]


def test_stats_summarise_images_champions_and_jobs(world: World) -> None:
    world.records.save(_image("a", ReviewStatus.REVIEWED, golden=True))
    world.records.save(_image("b", ReviewStatus.AUTO_ACCEPTED, audit_pending=True))
    world.models.save(_model("old", ModelStatus.CHAMPION, 0.60))
    body = world.call("GET", "/api/stats").body
    assert isinstance(body, dict)
    assert body["images"] == {
        "total": 2,
        "by_status": {"reviewed": 1, "auto_accepted": 1},
        "golden": 1,
        "audit_pending": 1,
        "plates_typed": 0,
        "plates_unreadable": 0,
    }
    assert body["champions"] == {
        "plate": {"id": "old", "map50_95": 0.60, "exact": None},
        "truck_front": None,
        "plate_digits": None,
        "plate_ocr": None,
    }


def test_a_token_from_secret_manager_with_a_trailing_newline_still_works() -> None:
    """Regression: the deployed hub rejected the right token (secret ended in a newline)."""
    world = build_hub(token=TOKEN + "\n")
    assert world.call("GET", "/api/stats").status == 200


def _reader(model_id: str, status: ModelStatus, exact: float | None) -> ModelRecord:
    metrics = (
        None
        if exact is None
        else OcrMetrics(
            golden_version="g1",
            images=80,
            exact=exact,
            digits_exact=0.9,
            letters_exact=0.8,
            char_accuracy=0.9,
            by_blur={},
            sure_reads=0,
            sure_exact=0.0,
        )
    )
    return ModelRecord(
        id=model_id,
        task="plate_ocr",
        parent_id=None,
        dataset_version=None,
        weights_uri=f"gs://hub/{model_id}.pt",
        created_at=NOW,
        status=status,
        ocr=metrics,
    )


def test_the_first_plate_reader_can_be_promoted_and_then_shows_in_the_summary(world: World) -> None:
    world.models.save(_reader("r1", ModelStatus.CANDIDATE, 0.65))
    assert world.call("POST", "/api/models/r1/promote").body == {"promoted": True, "reasons": []}
    stats = world.call("GET", "/api/stats").body["champions"]  # type: ignore[index]
    assert stats["plate_ocr"] == {"id": "r1", "map50_95": None, "exact": 0.65}


def test_a_plate_reader_that_is_not_better_is_refused_with_the_reason(world: World) -> None:
    world.models.save(_reader("old", ModelStatus.CHAMPION, 0.60))
    world.models.save(_reader("worse", ModelStatus.CANDIDATE, 0.58))
    response = world.call("POST", "/api/models/worse/promote")
    assert response.body["promoted"] is False  # type: ignore[index]
    assert "gain" in response.body["reasons"][0]  # type: ignore[index]


def test_a_reader_without_golden_metrics_cannot_be_promoted(world: World) -> None:
    world.models.save(_reader("blind", ModelStatus.CANDIDATE, None))
    response = world.call("POST", "/api/models/blind/promote")
    assert response.body == {"promoted": False, "reasons": ["the reader needs a golden-set score"]}


def test_an_image_can_be_put_in_the_exam_only_when_reviewed_and_not_golden(world: World) -> None:
    world.records.save(_image("r", ReviewStatus.REVIEWED))
    world.records.save(_image("new", ReviewStatus.NEW))
    world.records.save(_image("g", ReviewStatus.REVIEWED, golden=True))
    assert world.call("PUT", "/api/images/r/exam", {"exam": True}).body["exam"] is True  # type: ignore[index]
    assert world.call("PUT", "/api/images/new/exam", {"exam": True}).status == 409
    assert world.call("PUT", "/api/images/g/exam", {"exam": True}).status == 409
    assert world.call("PUT", "/api/images/r/golden", {"golden": True}).status == 409
    assert world.call("PUT", "/api/images/r/exam", {"exam": False}).body["exam"] is False  # type: ignore[index]
    assert world.call("PUT", "/api/images/r/exam", {"exam": "maybe"}).status == 422


def test_reopening_an_exam_image_is_refused_and_it_stays_in_the_exam(world: World) -> None:
    world.records.save(_image("a", ReviewStatus.REVIEWED, exam=True))
    assert world.call("PUT", "/api/images/a/reopen").status == 409
    kept = world.records.get("a")
    assert kept is not None
    assert kept.exam is True


def test_the_exam_sample_tops_up_from_checked_captures_and_a_repeat_adds_nothing(
    world: World,
) -> None:
    for n in range(6):
        world.records.save(
            _image(f"nf{n}", ReviewStatus.REVIEWED, event_id=f"e-nf{n}", background=True)
        )
        world.records.save(
            _image(f"f{n}", ReviewStatus.REVIEWED, event_id=f"e-f{n}", near_enough=True)
        )
    world.records.save(_image("import", ReviewStatus.REVIEWED, near_enough=True))
    sized = {"non_fronts": 3, "fronts": 4}
    assert world.call("POST", "/api/exam/sample", sized).body == {"added": 7, "exam_total": 7}
    assert world.call("POST", "/api/exam/sample", sized).body == {"added": 0, "exam_total": 7}
    assert not world.records.get("import").exam  # type: ignore[union-attr]
    assert world.call("POST", "/api/exam/sample", {"fronts": -1}).status == 422
