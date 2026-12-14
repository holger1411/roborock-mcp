"""Builders for synthetic V1 map bytes and occupancy grids.

Hand-built only — a capture of a real home must never enter the repo
(see CLAUDE.md).
"""

import struct

from roborock_mcp.mapgeom import Grid

MAP_HEADER_LENGTH = 20
IMAGE_BLOCK_TYPE = 2
IMAGE_HEADER_LENGTH = 28

# ASCII legend for grid_from_rows: '.' outside, '#' wall, '~' scanned but
# unassigned; any digit is a room segment id.
LEGEND = {".": 0x00, "#": 0x01, "~": 0xFF}


def room_pixel(segment_id: int) -> int:
    """Pixel byte encoding a room: segment id in the high bits, 0b111 marker."""
    return (segment_id << 3) | 0x07


def cells_from_rows(rows: list[str]) -> tuple[bytes, int, int]:
    """Pack ASCII rows (topmost first) into map pixel bytes (row 0 = bottom)."""
    height = len(rows)
    width = len(rows[0])
    cells = bytearray(width * height)
    for row_index, row in enumerate(rows):
        y = height - 1 - row_index
        for x, char in enumerate(row):
            cells[x + width * y] = LEGEND[char] if char in LEGEND else room_pixel(int(char))
    return bytes(cells), width, height


def grid_from_rows(rows: list[str], *, left: int = 0, top: int = 0) -> Grid:
    cells, width, height = cells_from_rows(rows)
    return Grid(width=width, height=height, left=left, top=top, cells=cells)


def image_block(cells: bytes, *, width: int, height: int, left: int, top: int) -> bytes:
    header = bytearray(IMAGE_HEADER_LENGTH)
    struct.pack_into("<H", header, 0x00, IMAGE_BLOCK_TYPE)
    header[0x02] = IMAGE_HEADER_LENGTH  # block advance, as python-roborock reads it
    struct.pack_into("<I", header, 0x04, len(cells))
    struct.pack_into("<IIII", header, IMAGE_HEADER_LENGTH - 16, top, left, height, width)
    return bytes(header) + cells


def other_block(block_type: int, payload: bytes = b"") -> bytes:
    header = bytearray(8)
    struct.pack_into("<H", header, 0x00, block_type)
    header[0x02] = 8
    struct.pack_into("<I", header, 0x04, len(payload))
    return bytes(header) + payload


def raw_map(*blocks: bytes) -> bytes:
    header = bytearray(MAP_HEADER_LENGTH)
    header[0:2] = b"rr"
    struct.pack_into("<H", header, 0x02, MAP_HEADER_LENGTH)
    return bytes(header) + b"".join(blocks)


def raw_map_from_rows(rows: list[str], *, left: int = 0, top: int = 0) -> bytes:
    cells, width, height = cells_from_rows(rows)
    return raw_map(image_block(cells, width=width, height=height, left=left, top=top))
