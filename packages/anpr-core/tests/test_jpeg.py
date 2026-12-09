import io

import pytest
from anpr_core.jpeg import jpeg_size
from PIL import Image


def _jpeg(width: int, height: int, **options: object) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (120, 130, 140)).save(buffer, format="JPEG", **options)
    return buffer.getvalue()


@pytest.mark.parametrize(("width", "height"), [(640, 480), (2688, 1520), (1, 1), (65000, 8)])
def test_the_size_matches_what_an_image_library_reads(width: int, height: int) -> None:
    data = _jpeg(width, height)
    assert jpeg_size(data) == (width, height) == Image.open(io.BytesIO(data)).size


def test_progressive_and_metadata_heavy_files_are_read_too() -> None:
    assert jpeg_size(_jpeg(320, 200, progressive=True)) == (320, 200)
    assert jpeg_size(_jpeg(320, 200, exif=b"Exif\x00\x00" + b"x" * 5000, quality=95)) == (320, 200)


@pytest.mark.parametrize(
    "data",
    [b"", b"GIF89a....", b"\xff\xd8", b"\xff\xd8\x00\x00\x00\x00", b"\xff\xd8\xff\xe0\x00\x01"],
)
def test_anything_that_is_not_a_complete_jpeg_header_is_refused(data: bytes) -> None:
    with pytest.raises(ValueError, match=r"JPEG|size"):
        jpeg_size(data)


def test_a_file_cut_off_before_its_size_is_refused() -> None:
    with pytest.raises(ValueError, match="no size found"):
        jpeg_size(_jpeg(640, 480)[:12])


def test_a_png_is_not_mistaken_for_a_jpeg() -> None:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buffer, format="PNG")
    with pytest.raises(ValueError, match="not a JPEG"):
        jpeg_size(buffer.getvalue())
