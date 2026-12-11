"""Pins what each review queue holds and in what order, so the query module can replace the code."""

from anpr_core.boxes import Box
from anpr_core.labels import Annotation
from anpr_core.records import ImageRecord, ReviewStatus
from hub_support import World, build_hub

REAR_BOX = {"class_id": 2, "box": {"cx": 0.5, "cy": 0.4, "w": 0.5, "h": 0.6}}


def image(image_id: str, status: ReviewStatus = ReviewStatus.NEW, **changes: object) -> ImageRecord:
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


def proposal(confidence: float) -> Annotation:
    return Annotation(
        class_id=1, box=Box(cx=0.5, cy=0.5, w=0.2, h=0.1), confidence=confidence, origin="ai"
    )


def ids(world: World, status: str | None = None, **query: str) -> list[str]:
    wanted = {"status": status, **query} if status else dict(query)
    response = world.call("GET", "/api/images", query={"limit": "50", **wanted})
    assert response.status == 200
    return [item["id"] for item in response.body["items"]]  # type: ignore[index]


def seeded() -> World:
    world = build_hub()
    save = world.records.save
    save(image("n2"))
    save(image("n1"))
    save(image("p-sure", ReviewStatus.PROPOSED, proposals=[proposal(0.95)]))
    save(image("p-unsure", ReviewStatus.PROPOSED, proposals=[proposal(0.3)]))
    save(image("p-none", ReviewStatus.PROPOSED))
    save(image("r-old", ReviewStatus.REVIEWED, reviewed_at="2026-12-01T00:00:00Z", plate_text="1"))
    save(image("r-new", ReviewStatus.REVIEWED, reviewed_at="2026-12-03T00:00:00Z", plate_text="2"))
    save(image("m-plain", ReviewStatus.REVIEWED, reviewed_at="2026-12-02T00:00:00Z"))
    save(image("z-golden", ReviewStatus.REVIEWED, golden=True))
    save(image("u-old", ReviewStatus.UNUSABLE, reviewed_at="2026-12-01T00:00:00Z"))
    save(image("u-new", ReviewStatus.UNUSABLE, reviewed_at="2026-12-02T00:00:00Z"))
    save(image("a2", ReviewStatus.AUTO_ACCEPTED))
    save(image("a1", ReviewStatus.AUTO_ACCEPTED, audit_pending=True))
    return world


def test_each_queue_holds_these_images_in_this_order() -> None:
    world = seeded()
    assert ids(world, "new") == ["n1", "n2"]
    assert ids(world, "proposed") == ["p-unsure", "p-none", "p-sure"]
    assert ids(world, "reviewed") == ["r-new", "m-plain", "r-old", "z-golden"]
    assert ids(world, "unusable") == ["u-new", "u-old"]
    assert ids(world, "auto_accepted") == ["a1", "a2"]
    assert ids(world, "audit") == ["a1"]
    assert ids(world, "golden") == ["z-golden"]
    assert ids(world, "needs_plate") == ["z-golden", "m-plain"]


def test_no_status_lists_every_image_by_id() -> None:
    world = seeded()
    everything = ids(world)
    assert everything == sorted(everything)
    assert len(everything) == 13


def test_an_unknown_status_is_refused() -> None:
    assert build_hub().call("GET", "/api/images", query={"status": "nonsense"}).status == 422


def test_stats_count_images_the_way_the_overview_page_reads_them() -> None:
    body = seeded().call("GET", "/api/stats").body
    images = body["images"]  # type: ignore[index]
    assert images["total"] == 13
    assert images["by_status"] == {
        "new": 2,
        "proposed": 3,
        "reviewed": 4,
        "unusable": 2,
        "auto_accepted": 2,
    }
    assert images["golden"] == 1
    assert images["audit_pending"] == 1
    assert images["plates_typed"] == 2


def test_a_rear_only_save_marks_the_image_background_and_stores_no_plate() -> None:
    world = build_hub()
    world.records.save(image("a", ReviewStatus.PROPOSED))
    response = world.call("PUT", "/api/images/a/review", {"annotations": [REAR_BOX]})
    assert response.status == 200
    saved = world.records.get("a")
    assert saved is not None
    assert (saved.background, saved.plate_text, saved.plate_unreadable) == (True, None, False)


def test_a_reopen_always_returns_the_image_to_proposed_and_keeps_the_plate() -> None:
    world = build_hub()
    world.records.save(
        image("a", ReviewStatus.REVIEWED, plate_text="1871", background=True, golden=True)
    )
    assert world.call("PUT", "/api/images/a/reopen").status == 200
    back = world.records.get("a")
    assert back is not None
    assert (back.status, back.annotations, back.golden) == (ReviewStatus.PROPOSED, [], False)
    assert (back.plate_text, back.background) == ("1871", True)


def test_a_rear_only_save_clears_the_golden_flag() -> None:
    world = build_hub()
    world.records.save(image("a", ReviewStatus.REVIEWED, golden=True, plate_text="1871"))
    assert world.call("PUT", "/api/images/a/review", {"annotations": [REAR_BOX]}).status == 200
    saved = world.records.get("a")
    assert saved is not None
    assert saved.golden is False  # L57: a golden background image


def test_a_background_image_cannot_be_made_golden() -> None:
    world = build_hub()
    world.records.save(image("a", ReviewStatus.REVIEWED, background=True))
    response = world.call("PUT", "/api/images/a/golden", {"golden": True})
    assert response.status == 409
    saved = world.records.get("a")
    assert saved is not None
    assert saved.golden is False
    assert world.call("PUT", "/api/images/a/golden", {"golden": False}).status == 200


def test_filters_reach_the_list_and_the_counts() -> None:
    world = seeded()
    world.records.save(image("x1", ReviewStatus.PROPOSED, device="other"))
    assert ids(world, "proposed", device="other") == ["x1"]
    assert ids(world, "proposed", device="nobody") == []
    counts = world.call("GET", "/api/image-counts", query={"device": "other"}).body
    assert counts["queues"]["proposed"] == 1  # type: ignore[index]
    assert counts["devices"] == ["d", "other"]  # type: ignore[index]


def test_a_search_never_finds_an_exam_or_audit_plate() -> None:
    world = build_hub()
    world.records.save(image("e", ReviewStatus.REVIEWED, exam=True, plate_text="1871"))
    world.records.save(image("p", ReviewStatus.REVIEWED, plate_text="1871"))
    assert ids(world, q="1871") == ["p"]


def test_rear_means_a_box_a_person_drew() -> None:
    world = build_hub()
    human = Annotation(class_id=2, box=Box(cx=0.5, cy=0.5, w=0.2, h=0.2), origin="human")
    world.records.save(image("h", ReviewStatus.REVIEWED, annotations=[human]))
    world.records.save(image("n", ReviewStatus.REVIEWED))
    assert ids(world, rear="true") == ["h"]


def test_bad_filter_values_are_refused() -> None:
    world = build_hub()
    for query in ({"rear": "false"}, {"rear": "1"}, {"status": "nonsense"}):
        assert world.call("GET", "/api/images", query=query).status == 422
        assert world.call("GET", "/api/image-counts", query=query).status == 422


def test_counts_equal_list_totals_for_every_queue() -> None:
    world = seeded()
    queues = world.call("GET", "/api/image-counts").body["queues"]  # type: ignore[index]
    for name, count in queues.items():
        body = world.call("GET", "/api/images", query={"status": name, "limit": "1"}).body
        assert body["total"] == count, name  # type: ignore[index]


def test_image_counts_is_not_read_as_an_image_id() -> None:
    assert build_hub().call("GET", "/api/image-counts").status == 200


def test_paging_is_stable_whatever_order_the_store_returns() -> None:
    world = build_hub()
    for n in (5, 1, 4, 2, 3):
        world.records.save(image(f"i{n}"))
    pages = [
        ids(world, "new", limit="2", offset=str(o))  # limit and offset ride along
        for o in (0, 2, 4)
    ]
    assert [i for page in pages for i in page] == ["i1", "i2", "i3", "i4", "i5"]


def test_a_detail_without_filters_has_no_neighbours_and_is_in_the_list() -> None:
    world = seeded()
    body = world.call("GET", "/api/images/n1").body
    assert (body["previous_id"], body["next_id"], body["in_list"]) == (None, None, True)  # type: ignore[index]


def test_a_detail_with_a_queue_names_the_images_either_side() -> None:
    world = seeded()
    middle = world.call("GET", "/api/images/p-none", query={"status": "proposed"}).body
    assert (middle["previous_id"], middle["next_id"]) == ("p-unsure", "p-sure")  # type: ignore[index]
    first = world.call("GET", "/api/images/p-unsure", query={"status": "proposed"}).body
    assert (first["previous_id"], first["next_id"]) == (None, "p-none")  # type: ignore[index]


def test_an_image_outside_the_list_is_not_in_the_list() -> None:
    world = seeded()
    body = world.call("GET", "/api/images/n1", query={"status": "proposed"}).body
    assert (body["previous_id"], body["next_id"], body["in_list"]) == (None, None, False)  # type: ignore[index]
