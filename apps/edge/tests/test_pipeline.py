import pytest
from anpr_core.front_rules import PLATE, REAR_SIDE, TRUCK_FRONT
from anpr_core.labels import Annotation
from anpr_edge.pipeline import FramePipeline
from anpr_edge.types import Frame, PlateRead, StageTimes
from edge_support import (
    FAR_TRUCK,
    ITS_PLATE,
    KERB_MARK,
    NEAR_TRUCK,
    FakeDetector,
    FakeReader,
    FakeTimer,
    at,
    box,
    frame,
    picture,
)


def _pipeline(
    vehicles: list[Annotation], plates: list[Annotation], reader: FakeReader | None = None
) -> FramePipeline:
    return FramePipeline(
        FakeDetector(*vehicles),
        FakeDetector(*plates),
        reader or FakeReader(PlateRead("1871", 0.93)),
        timer=FakeTimer(),
    )


def test_nothing_in_view_is_nothing_to_report() -> None:
    assert _pipeline([], []).observe(frame()) is None


def test_a_vehicle_front_with_its_plate_is_read() -> None:
    observation = _pipeline([NEAR_TRUCK], [ITS_PLATE]).observe(frame())
    assert observation is not None
    assert [d.class_id for d in observation.detections] == [TRUCK_FRONT, PLATE]
    assert observation.read == PlateRead("1871", 0.93)
    assert observation.plate_seen is True
    assert observation.vehicle_area == pytest.approx(0.25)
    assert observation.other_vehicles == 0
    assert observation.plate_sharpness is not None
    assert observation.stages == StageTimes(vehicle_ms=25, plate_ms=25, ocr_ms=25)
    assert observation.processing_ms == 125  # five ticks of the fake clock, 25 ms each


def test_only_the_vehicle_nearest_the_camera_counts() -> None:
    observation = _pipeline([FAR_TRUCK, NEAR_TRUCK], [ITS_PLATE]).observe(frame())
    assert observation is not None
    assert [d for d in observation.detections if d.class_id == TRUCK_FRONT] == [NEAR_TRUCK]
    assert observation.other_vehicles == 1


def test_the_back_of_a_vehicle_vetoes_the_pass_and_nothing_else_runs() -> None:
    rear = box(REAR_SIDE, 0.55, 0.46, 0.5, 0.5, 0.6)  # lies on the box the "front" finder drew
    plates, reader = FakeDetector(ITS_PLATE), FakeReader(PlateRead("1871", 0.93))
    pipeline = FramePipeline(FakeDetector(NEAR_TRUCK, rear), plates, reader, timer=FakeTimer())
    assert pipeline.observe(frame()) is None
    assert (plates.calls, reader.calls) == (0, 0)


def test_the_back_of_another_vehicle_does_not_veto_the_front_at_the_gate() -> None:
    other = box(REAR_SIDE, 0.12, 0.2, 0.1, 0.15, 0.9)
    observation = _pipeline([NEAR_TRUCK, other], [ITS_PLATE]).observe(frame())
    assert observation is not None
    assert observation.read == PlateRead("1871", 0.93)


def test_a_vehicle_too_far_away_is_not_a_vehicle_at_the_gate() -> None:
    assert _pipeline([FAR_TRUCK], [ITS_PLATE]).observe(frame()) is None


def test_a_front_under_a_tenth_of_the_frame_is_too_far_to_read_and_nothing_runs() -> None:
    middling = box(TRUCK_FRONT, 0.5, 0.5, 0.25, 0.3)  # 7.5% of the frame
    plates, reader = FakeDetector(ITS_PLATE), FakeReader(PlateRead("1871", 0.93))
    pipeline = FramePipeline(FakeDetector(middling), plates, reader, timer=FakeTimer())
    assert pipeline.observe(frame()) is None
    assert plates.calls == 0
    assert reader.calls == 0


def test_the_minimum_front_size_can_be_lowered_for_one_gate() -> None:
    middling = box(TRUCK_FRONT, 0.5, 0.5, 0.25, 0.3)
    pipeline = FramePipeline(
        FakeDetector(middling),
        FakeDetector(ITS_PLATE),
        FakeReader(PlateRead("1871", 0.93)),
        timer=FakeTimer(),
        min_front_area=0.03,
    )
    assert pipeline.observe(frame()) is not None


def test_plate_shaped_things_off_the_truck_are_ignored_and_never_read() -> None:
    reader = FakeReader(PlateRead("0000", 0.99))
    observation = _pipeline([NEAR_TRUCK], [KERB_MARK], reader).observe(frame())
    assert observation is not None
    assert observation.plate_seen is False
    assert observation.read is None
    assert reader.calls == 0


def test_only_the_best_plate_on_the_truck_is_read() -> None:
    weak = box(PLATE, 0.40, 0.35, 0.05, 0.03, 0.4)  # a light on the truck
    reader = FakeReader(PlateRead("1871", 0.9))
    observation = _pipeline([NEAR_TRUCK], [weak, ITS_PLATE], reader).observe(frame())
    assert observation is not None
    assert reader.calls == 1
    assert [d for d in observation.detections if d.class_id == PLATE] == [ITS_PLATE]


def test_a_plate_too_small_to_cut_out_is_seen_but_not_read() -> None:
    tiny = box(PLATE, 0.55, 0.60, 0.004, 0.003, 0.9)
    reader = FakeReader(PlateRead("1871", 0.9))
    observation = _pipeline([NEAR_TRUCK], [tiny], reader).observe(frame())
    assert observation is not None
    assert (observation.plate_seen, observation.read, observation.plate_sharpness) == (
        True,
        None,
        None,
    )
    assert reader.calls == 0


def test_a_reader_that_reads_nothing_leaves_the_plate_unread() -> None:
    observation = _pipeline([NEAR_TRUCK], [ITS_PLATE], FakeReader(None)).observe(frame())
    assert observation is not None
    assert observation.read is None
    assert observation.plate_sharpness is not None  # the plate was still measured


def test_the_frame_itself_travels_with_the_observation_for_the_picture() -> None:
    source = Frame(camera_id="cam-9", image=picture(320, 240), captured_at=at(3))
    observation = _pipeline([NEAR_TRUCK], [ITS_PLATE]).observe(source)
    assert observation is not None
    assert observation.frame is source.image
    assert (observation.camera_id, observation.captured_at) == ("cam-9", at(3))


def test_a_frame_scores_higher_for_a_confident_read_of_a_sharp_plate() -> None:
    good = _pipeline([NEAR_TRUCK], [ITS_PLATE], FakeReader(PlateRead("1871", 0.95))).observe(
        frame()
    )
    weak = _pipeline([NEAR_TRUCK], [ITS_PLATE], FakeReader(PlateRead("1871", 0.30))).observe(
        frame()
    )
    unread = _pipeline([NEAR_TRUCK], [ITS_PLATE], FakeReader(None)).observe(frame())
    assert good is not None and weak is not None and unread is not None  # noqa: PT018
    assert good.score > weak.score > unread.score


def test_the_reading_step_is_not_timed_when_there_was_no_plate_to_read() -> None:
    observation = _pipeline([NEAR_TRUCK], []).observe(frame())
    assert observation is not None
    assert observation.stages == StageTimes(vehicle_ms=25, plate_ms=25, ocr_ms=None)
    assert observation.processing_ms == 75


def test_the_reading_step_is_timed_even_when_the_reader_finds_nothing() -> None:
    observation = _pipeline([NEAR_TRUCK], [ITS_PLATE], FakeReader(None)).observe(frame())
    assert observation is not None
    assert observation.stages.ocr_ms == 25


def test_warming_up_runs_every_model_once_and_reports_nothing() -> None:
    vehicles, plates, reader = FakeDetector(NEAR_TRUCK), FakeDetector(ITS_PLATE), FakeReader(None)
    pipeline = FramePipeline(vehicles, plates, reader, timer=FakeTimer())
    pipeline.warm_up()
    assert (vehicles.calls, plates.calls, reader.calls) == (1, 1, 1)


def test_the_plate_finder_and_the_reader_never_run_when_no_front_is_kept() -> None:
    plates, reader = FakeDetector(ITS_PLATE), FakeReader(PlateRead("1871", 0.93))
    for vehicles in ([], [FAR_TRUCK]):
        pipeline = FramePipeline(FakeDetector(*vehicles), plates, reader, timer=FakeTimer())
        assert pipeline.observe(frame()) is None
    assert (plates.calls, reader.calls) == (0, 0)


def test_the_plate_finder_runs_once_for_a_kept_front() -> None:
    plates = FakeDetector(ITS_PLATE)
    pipeline = FramePipeline(
        FakeDetector(NEAR_TRUCK), plates, FakeReader(PlateRead("1871", 0.93)), timer=FakeTimer()
    )
    assert pipeline.observe(frame()) is not None
    assert plates.calls == 1


def test_the_edge_and_the_exam_scorer_keep_the_same_front() -> None:
    from anpr_core.front_rules import accept_front

    for vehicles in ([], [FAR_TRUCK], [NEAR_TRUCK], [FAR_TRUCK, NEAR_TRUCK]):
        expected = accept_front(vehicles, threshold=0.0)
        observation = _pipeline(vehicles, [ITS_PLATE]).observe(frame())
        assert (observation is not None) == (expected is not None)
        if observation is not None:
            kept = [d for d in observation.detections if d.class_id == TRUCK_FRONT]
            assert kept == [expected]
