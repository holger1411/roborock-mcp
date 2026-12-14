"""Floor-plan geometry from a Roborock V1 map.

python-roborock renders the map to a PNG; for a 3D model we need vectors, so
this module works on the raw map bytes instead. The V1 map is a sequence of
typed blocks; block type 2 is an occupancy grid of one byte per 50 mm pixel:

    0x00                outside the mapped area
    0x01                wall
    0x07                scanned, not yet assigned to a room
    0xFF                inside
    (n << 3) | 0b111    floor belonging to room segment n
    x & 0b111 == 0b000  wall (grey)
    x & 0b111 == 0b001  wall (v2)

Room outlines are traced as rectilinear rings on the pixel lattice: every
boundary edge of the segment mask survives, every shared edge cancels, and the
leftover edges are walked into closed loops. Rings come out exact (no contour
approximation) and carry their orientation — counter-clockwise for an outline,
clockwise for a hole.

Everything here is pure: bytes in, geometry out, no I/O and no device calls.
"""

import struct
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

PIXEL_SIZE_MM = 50
"""Edge length of one map pixel in Roborock map units (millimetres)."""

PIXEL_SIZE_M = PIXEL_SIZE_MM / 1000
"""Edge length of one map pixel in metres."""

_MAP_HEADER_OFFSET = 0x02
_IMAGE_BLOCK_TYPE = 2
_PIXEL_OUTSIDE = 0x00
_PIXEL_WALL = 0x01
_PIXEL_SCAN = 0x07
_PIXEL_INSIDE = 0xFF
_SEGMENT_MARKER = 0b111

Point = tuple[float, float]
PixelRing = tuple[tuple[int, int], ...]


class MapBlockError(Exception):
    """The raw map bytes do not contain a usable occupancy grid."""


@dataclass(frozen=True)
class Grid:
    """Occupancy grid of a V1 map. Row 0 is the bottom row of the map."""

    width: int
    height: int
    left: int
    """Column 0 sits this many pixels right of the map-coordinate origin."""
    top: int
    """Row 0 sits this many pixels above the map-coordinate origin."""
    cells: bytes

    def pixel_at(self, x: int, y: int) -> int:
        return self.cells[x + self.width * y]

    def segment_at(self, x: int, y: int) -> int:
        """Room segment id of a pixel, or 0 when it belongs to no room."""
        pixel = self.pixel_at(x, y)
        if pixel in (_PIXEL_OUTSIDE, _PIXEL_WALL, _PIXEL_SCAN, _PIXEL_INSIDE):
            return 0
        return pixel >> 3 if pixel & _SEGMENT_MARKER == _SEGMENT_MARKER else 0

    def is_wall(self, x: int, y: int) -> bool:
        pixel = self.pixel_at(x, y)
        if pixel in (_PIXEL_OUTSIDE, _PIXEL_SCAN, _PIXEL_INSIDE):
            return False
        return pixel == _PIXEL_WALL or pixel & _SEGMENT_MARKER in (0b000, 0b001)

    def to_metres(self, x: float, y: float) -> Point:
        """Convert a pixel-lattice coordinate to metres in map coordinates."""
        return ((x + self.left) * PIXEL_SIZE_M, (y + self.top) * PIXEL_SIZE_M)


@dataclass(frozen=True)
class Ring:
    """A closed rectilinear outline in metres. Positive area = outline, negative = hole."""

    points: tuple[Point, ...]
    area_m2: float


@dataclass(frozen=True)
class RoomGeometry:
    """One room segment as a polygon with holes."""

    segment_id: int
    name: str
    area_m2: float
    centroid_m: Point
    rings: tuple[Ring, ...]


def parse_image_block(raw: bytes) -> Grid:
    """Extract the occupancy grid from raw (already decompressed) V1 map bytes."""
    if len(raw) < 4:
        raise MapBlockError("Map data is too short to contain a header.")
    position = struct.unpack_from("<H", raw, _MAP_HEADER_OFFSET)[0]

    while position + 8 <= len(raw):
        header_length = struct.unpack_from("<H", raw, position + 0x02)[0]
        header = raw[position : position + header_length]
        if len(header) < 8:
            break
        block_type = struct.unpack_from("<H", header, 0x00)[0]
        data_length = struct.unpack_from("<I", header, 0x04)[0]

        if block_type == _IMAGE_BLOCK_TYPE:
            if header_length < 16:
                raise MapBlockError("Image block header is truncated.")
            top, left, height, width = struct.unpack_from("<IIII", header, header_length - 16)
            start = position + header_length
            cells = raw[start : start + data_length]
            if len(cells) != width * height:
                raise MapBlockError(f"Image block holds {len(cells)} bytes, expected {width * height}.")
            return Grid(width=width, height=height, left=left, top=top, cells=cells)

        advance = data_length + header[0x02]
        if advance <= 0:
            break
        position += advance

    raise MapBlockError("Map data contains no image block.")


def polygon_area(points: Iterable[tuple[float, float]]) -> float:
    """Signed area of a closed polygon (shoelace); positive when counter-clockwise."""
    points = list(points)
    total = 0.0
    for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1], strict=True):
        total += x0 * y1 - x1 * y0
    return total / 2


def trace_rings(mask: set[tuple[int, int]]) -> tuple[PixelRing, ...]:
    """Trace the boundary of a set of pixels into closed rings on the pixel lattice.

    Returns one ring per outline and per hole, ordered by descending signed
    area, with collinear vertices merged.
    """
    boundary: set[tuple[tuple[int, int], tuple[int, int]]] = set()
    for x, y in mask:
        # Counter-clockwise around the pixel, so the interior stays on the left.
        for edge in (
            ((x, y), (x + 1, y)),
            ((x + 1, y), (x + 1, y + 1)),
            ((x + 1, y + 1), (x, y + 1)),
            ((x, y + 1), (x, y)),
        ):
            shared = (edge[1], edge[0])
            if shared in boundary:
                boundary.remove(shared)  # interior edge between two mask pixels
            else:
                boundary.add(edge)

    outgoing: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    for start, end in boundary:
        outgoing[start].append(end)

    rings: list[PixelRing] = []
    for start in sorted(outgoing):
        while outgoing[start]:
            ring = _walk_ring(start, outgoing)
            if len(ring) >= 4:
                rings.append(_merge_collinear(ring))

    rings.sort(key=lambda ring: (-polygon_area(ring), ring[0]))
    return tuple(rings)


def _walk_ring(start: tuple[int, int], outgoing: dict) -> list[tuple[int, int]]:
    """Follow boundary edges from `start` back to `start`, consuming them."""
    ring = [start]
    current = start
    direction = (0, 0)
    while True:
        candidates = outgoing[current]
        nxt = _pick_next(current, direction, candidates)
        candidates.remove(nxt)
        direction = (nxt[0] - current[0], nxt[1] - current[1])
        current = nxt
        if current == start:
            return ring
        ring.append(current)


def _pick_next(current, direction, candidates):
    """At a pinch point, turn as far right as possible so rings stay simple."""
    if len(candidates) == 1 or direction == (0, 0):
        return candidates[0]
    dx, dy = direction
    preference = [(dy, -dx), (dx, dy), (-dy, dx), (-dx, -dy)]  # right, straight, left, back
    for step in preference:
        candidate = (current[0] + step[0], current[1] + step[1])
        if candidate in candidates:
            return candidate
    return candidates[0]


def _merge_collinear(ring: list[tuple[int, int]]) -> PixelRing:
    merged: list[tuple[int, int]] = []
    count = len(ring)
    for index, point in enumerate(ring):
        previous = ring[index - 1]
        following = ring[(index + 1) % count]
        before = (point[0] - previous[0], point[1] - previous[1])
        after = (following[0] - point[0], following[1] - point[1])
        if before[0] * after[1] != before[1] * after[0]:  # cross product: a real corner
            merged.append(point)
    return tuple(merged)


def _rings_in_metres(mask: set[tuple[int, int]], grid: Grid, min_area_m2: float) -> tuple[Ring, ...]:
    rings = []
    for pixel_ring in trace_rings(mask):
        points = tuple(grid.to_metres(x, y) for x, y in pixel_ring)
        area = polygon_area(points)
        if abs(area) >= min_area_m2:
            rings.append(Ring(points=points, area_m2=area))
    return tuple(rings)


def _centroid(rings: tuple[Ring, ...]) -> Point:
    area = sum(ring.area_m2 for ring in rings)
    if not area:
        points = [point for ring in rings for point in ring.points]
        if not points:
            return (0.0, 0.0)
        return (sum(x for x, _ in points) / len(points), sum(y for _, y in points) / len(points))

    cx = cy = 0.0
    for ring in rings:
        points = list(ring.points)
        for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1], strict=True):
            cross = x0 * y1 - x1 * y0
            cx += (x0 + x1) * cross
            cy += (y0 + y1) * cross
    return (cx / (6 * area), cy / (6 * area))


def _masks_by_segment(grid: Grid) -> dict[int, set[tuple[int, int]]]:
    masks: dict[int, set[tuple[int, int]]] = defaultdict(set)
    for y in range(grid.height):
        for x in range(grid.width):
            segment = grid.segment_at(x, y)
            if segment:
                masks[segment].add((x, y))
    return masks


def extract_rooms(
    grid: Grid,
    names: Mapping[int, str] | None = None,
    min_area_m2: float = 0.0,
) -> tuple[RoomGeometry, ...]:
    """Polygon geometry per room segment, ordered by segment id.

    Rings smaller than `min_area_m2` are dropped as scanning speckle; a segment
    left without rings is dropped entirely.
    """
    names = names or {}
    rooms = []
    for segment_id, mask in sorted(_masks_by_segment(grid).items()):
        rings = _rings_in_metres(mask, grid, min_area_m2)
        if not rings:
            continue
        rooms.append(
            RoomGeometry(
                segment_id=segment_id,
                name=names.get(segment_id, f"Room {segment_id}"),
                area_m2=sum(ring.area_m2 for ring in rings),
                centroid_m=_centroid(rings),
                rings=rings,
            )
        )
    return tuple(rooms)


def extract_walls(grid: Grid, min_area_m2: float = 0.0) -> tuple[Ring, ...]:
    """Polygon geometry of everything the vacuum mapped as a wall or obstacle."""
    mask = {
        (x, y) for y in range(grid.height) for x in range(grid.width) if grid.is_wall(x, y)
    }
    return _rings_in_metres(mask, grid, min_area_m2)
