"""The size of a JPEG from its header, without an image library.

The hub does not carry Pillow, and a capture's picture is always a JPEG made by the gate.
"""

from __future__ import annotations

_START_OF_FRAME = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
_NO_LENGTH = {0x01, *range(0xD0, 0xDA)}  # markers that carry no data after them


def jpeg_size(data: bytes) -> tuple[int, int]:
    """(width, height). Raises ValueError when the bytes are not a readable JPEG."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    position, end = 2, len(data)
    while position + 4 <= end:
        if data[position] != 0xFF:
            raise ValueError("damaged JPEG: marker expected")
        marker = data[position + 1]
        if marker == 0xFF:  # padding before a marker
            position += 1
            continue
        if marker in _NO_LENGTH:
            position += 2
            continue
        length = int.from_bytes(data[position + 2 : position + 4], "big")
        if length < 2:
            raise ValueError("damaged JPEG: bad segment length")
        if marker in _START_OF_FRAME:
            if position + 9 > end:
                break
            height = int.from_bytes(data[position + 5 : position + 7], "big")
            width = int.from_bytes(data[position + 7 : position + 9], "big")
            if width == 0 or height == 0:
                raise ValueError("damaged JPEG: empty size")
            return width, height
        if marker == 0xDA:  # start of scan: the picture data begins, no size seen
            break
        position += 2 + length
    raise ValueError("no size found in the JPEG")
