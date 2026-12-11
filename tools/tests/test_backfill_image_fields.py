import backfill_image_fields as tool
import pytest


def test_a_window_under_a_day_is_refused_before_anything_is_read(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert tool.main(["--days", "0"]) == 2
    assert "at least 1" in capsys.readouterr().err
