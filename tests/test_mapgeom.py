"""Unit tests for the pure map-geometry layer.

All fixtures are synthetic: hand-built map blocks and pixel grids, never a
capture of a real home (see CLAUDE.md).
"""

import pytest

from roborock_mcp.mapgeom import (
    PIXEL_SIZE_M,
    Grid,
    MapBlockError,
    extract_rooms,
    extract_walls,
    parse_image_block,
    polygon_area,
    trace_rings,
)
from tests.mapfixtures import grid_from_rows, image_block, other_block, raw_map

# --- parse_image_block --------------------------------------------------------


def test_parse_image_block_reads_dimensions_and_offsets():
    raw = raw_map(image_block(bytes(6), width=3, height=2, left=224, top=378))

    grid = parse_image_block(raw)

    assert (grid.width, grid.height) == (3, 2)
    assert (grid.left, grid.top) == (224, 378)


def test_parse_image_block_skips_other_blocks():
    raw = raw_map(
        other_block(1, b"\x00" * 12),
        image_block(bytes(4), width=2, height=2, left=1, top=2),
        other_block(1024, b"\x00" * 20),
    )

    assert parse_image_block(raw).left == 1


def test_parse_image_block_rejects_a_map_without_an_image():
    raw = raw_map(other_block(1, b"\x00" * 12))

    with pytest.raises(MapBlockError):
        parse_image_block(raw)


def test_parse_image_block_rejects_truncated_pixel_data():
    raw = raw_map(image_block(bytes(5), width=3, height=2, left=0, top=0))

    with pytest.raises(MapBlockError):
        parse_image_block(raw)


# --- pixel classification -----------------------------------------------------


def test_grid_reports_segment_ids_for_room_pixels():
    grid = grid_from_rows(["12"])

    assert [grid.segment_at(x, 0) for x in range(2)] == [1, 2]


def test_grid_row_zero_is_the_bottom_row():
    grid = grid_from_rows(["11", "22"])

    assert grid.segment_at(0, 0) == 2
    assert grid.segment_at(0, 1) == 1


def test_grid_reports_zero_segment_for_non_room_pixels():
    grid = grid_from_rows([".#~"])

    assert [grid.segment_at(x, 0) for x in range(3)] == [0, 0, 0]


def test_grid_treats_scan_marker_as_unassigned_not_segment_zero():
    grid = Grid(width=1, height=1, left=0, top=0, cells=bytes([0x07]))

    assert grid.segment_at(0, 0) == 0
    assert grid.is_wall(0, 0) is False


def test_grid_recognises_wall_pixel_variants():
    # 0x01 plain wall, 0x08 grey wall (&7 == 0), 0x09 wall v2 (&7 == 1)
    grid = Grid(width=3, height=1, left=0, top=0, cells=bytes([0x01, 0x08, 0x09]))

    assert [grid.is_wall(x, 0) for x in range(3)] == [True, True, True]


def test_grid_does_not_treat_outside_as_wall():
    grid = Grid(width=1, height=1, left=0, top=0, cells=bytes([0x00]))

    assert grid.is_wall(0, 0) is False


# --- ring tracing -------------------------------------------------------------


def test_trace_rings_returns_the_four_corners_of_a_rectangle():
    mask = {(x, y) for x in range(3) for y in range(2)}

    (ring,) = trace_rings(mask)

    assert set(ring) == {(0, 0), (3, 0), (3, 2), (0, 2)}
    assert len(ring) == 4


def test_trace_rings_orients_an_outer_ring_counter_clockwise():
    mask = {(x, y) for x in range(2) for y in range(2)}

    (ring,) = trace_rings(mask)

    assert polygon_area(ring) == pytest.approx(4.0)


def test_trace_rings_returns_a_hole_as_a_clockwise_ring():
    mask = {(x, y) for x in range(3) for y in range(3)} - {(1, 1)}

    rings = trace_rings(mask)

    assert len(rings) == 2
    outer, hole = rings
    assert polygon_area(outer) == pytest.approx(9.0)
    assert polygon_area(hole) == pytest.approx(-1.0)


def test_trace_rings_separates_disconnected_components():
    mask = {(0, 0), (2, 0)}

    rings = trace_rings(mask)

    assert len(rings) == 2
    assert all(polygon_area(ring) == pytest.approx(1.0) for ring in rings)


def test_trace_rings_follows_an_l_shape_without_extra_vertices():
    mask = {(0, 0), (1, 0), (0, 1)}

    (ring,) = trace_rings(mask)

    assert len(ring) == 6
    assert polygon_area(ring) == pytest.approx(3.0)


def test_trace_rings_orders_rings_by_descending_area():
    mask = {(0, 0)} | {(x, y) for x in range(2, 5) for y in range(3)}

    areas = [polygon_area(ring) for ring in trace_rings(mask)]

    assert areas == sorted(areas, reverse=True)


def test_trace_rings_of_an_empty_mask_is_empty():
    assert trace_rings(set()) == ()


# --- room extraction ----------------------------------------------------------


def test_extract_rooms_converts_pixels_to_metres_using_the_grid_offset():
    grid = grid_from_rows(["11", "11"], left=10, top=20)

    (room,) = extract_rooms(grid)

    (ring,) = room.rings
    assert min(x for x, _ in ring.points) == pytest.approx(10 * PIXEL_SIZE_M)
    assert max(x for x, _ in ring.points) == pytest.approx(12 * PIXEL_SIZE_M)
    assert min(y for _, y in ring.points) == pytest.approx(20 * PIXEL_SIZE_M)


def test_extract_rooms_reports_area_in_square_metres():
    grid = grid_from_rows(["1111", "1111"])  # 8 pixels of 0.05 m x 0.05 m

    (room,) = extract_rooms(grid, min_area_m2=0.0)

    assert room.area_m2 == pytest.approx(8 * PIXEL_SIZE_M**2)


def test_extract_rooms_subtracts_holes_from_the_reported_area():
    grid = grid_from_rows(["111", "1.1", "111"])

    (room,) = extract_rooms(grid, min_area_m2=0.0)

    assert room.area_m2 == pytest.approx(8 * PIXEL_SIZE_M**2)


def test_extract_rooms_labels_segments_from_the_supplied_names():
    grid = grid_from_rows(["12"])

    rooms = extract_rooms(grid, names={1: "Kitchen"}, min_area_m2=0.0)

    assert [room.name for room in rooms] == ["Kitchen", "Room 2"]


def test_extract_rooms_orders_rooms_by_segment_id():
    grid = grid_from_rows(["321"])

    rooms = extract_rooms(grid, min_area_m2=0.0)

    assert [room.segment_id for room in rooms] == [1, 2, 3]


def test_extract_rooms_drops_speckle_below_the_minimum_area():
    grid = grid_from_rows(["1111", "1112"])  # segment 2 is a single pixel

    rooms = extract_rooms(grid, min_area_m2=0.01)

    assert [room.segment_id for room in rooms] == [1]


def test_extract_rooms_keeps_the_centroid_inside_a_rectangular_room():
    grid = grid_from_rows(["11", "11"], left=10, top=20)

    (room,) = extract_rooms(grid)

    assert room.centroid_m == pytest.approx((11 * PIXEL_SIZE_M, 21 * PIXEL_SIZE_M))


def test_extract_rooms_ignores_walls_and_unscanned_space():
    grid = grid_from_rows(["#.~"])

    assert extract_rooms(grid, min_area_m2=0.0) == ()


# --- wall extraction ----------------------------------------------------------


def test_extract_walls_traces_wall_pixels():
    grid = grid_from_rows(["##", "11"])

    rings = extract_walls(grid, min_area_m2=0.0)

    assert len(rings) == 1
    assert rings[0].area_m2 == pytest.approx(2 * PIXEL_SIZE_M**2)


def test_extract_walls_drops_speckle_below_the_minimum_area():
    grid = grid_from_rows(["#."])

    assert extract_walls(grid, min_area_m2=0.01) == ()
