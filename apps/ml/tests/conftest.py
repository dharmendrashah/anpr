import io
from collections.abc import Callable

import pytest
from PIL import Image


@pytest.fixture
def jpeg() -> Callable[[int, int], bytes]:
    """Build a tiny real JPEG of the given width and height."""

    def build(width: int = 64, height: int = 48) -> bytes:
        buffer = io.BytesIO()
        Image.new("RGB", (width, height), (120, 130, 140)).save(buffer, format="JPEG")
        return buffer.getvalue()

    return build
