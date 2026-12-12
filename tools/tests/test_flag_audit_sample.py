import flag_audit_sample as tool
import pytest
from anpr_core.records import ImageRecord, ReviewStatus


def _rec(name: str, status: ReviewStatus, pending: bool = False) -> ImageRecord:
    return ImageRecord(
        id=name,
        uri=f"gs://b/{name}.jpg",
        width=10,
        height=10,
        device="d",
        group=name,
        status=status,
        audit_pending=pending,
    )


def test_it_picks_the_same_auto_accepted_pictures_whatever_the_order() -> None:
    records = [_rec(f"a{n}", ReviewStatus.AUTO_ACCEPTED) for n in range(50)]
    records += [_rec(f"r{n}", ReviewStatus.REVIEWED) for n in range(20)]
    first = tool.pick_sample(records, 10)
    assert first == tool.pick_sample(records[::-1], 10)
    assert len(first) == len(set(first)) == 10
    assert all(i.startswith("a") for i in first)


def test_pictures_already_waiting_count_toward_the_total() -> None:
    records = [_rec(f"a{n}", ReviewStatus.AUTO_ACCEPTED, pending=n < 4) for n in range(30)]
    chosen = tool.pick_sample(records, 10)
    assert len(chosen) == 6
    assert not {f"a{n}" for n in range(4)} & set(chosen)
    assert tool.pick_sample(records, 3) == []


def test_asking_for_more_than_exist_takes_them_all() -> None:
    records = [_rec(f"a{n}", ReviewStatus.AUTO_ACCEPTED) for n in range(5)]
    assert len(tool.pick_sample(records, 150)) == 5


def test_a_count_below_one_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    assert tool.main(["--count", "0"]) == 2
    assert "at least 1" in capsys.readouterr().err
