"""Tool-level tests against the fake connection (no network)."""

import json
from pathlib import Path

import pytest

from roborock_mcp import server


async def test_get_status(fake_connection):
    out = await server.roborock_get_status()
    assert out["battery_percent"] == 93
    assert out["connection"] == "local"


async def test_get_rooms(fake_connection):
    out = await server.roborock_get_rooms()
    assert {"segment_id": 1, "name": "Kitchen"} in out["rooms"]


async def test_get_history_uses_summary(fake_connection):
    out = await server.roborock_get_history(limit=0)
    assert out["lifetime"]["total_cleanings"] == 24
    assert out["recent"] == []


async def test_get_maintenance(fake_connection):
    out = await server.roborock_get_maintenance()
    assert out["next_due"] == "sensors"


async def test_errors_are_llm_readable(fake_connection):
    out = await server.roborock_get_status(device_name="does not exist")
    assert "error" in out
    assert "Vacuum" in out["error"]  # lists available device names


async def test_missing_login_is_explained(monkeypatch, tmp_path):
    from roborock_mcp.connection import Connection

    Connection.reset()
    monkeypatch.setenv("ROBOROCK_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("ROBOROCK_EMAIL", "you@example.com")
    out = await server.roborock_get_status()
    assert "roborock_mcp.login" in out["error"]
    Connection.reset()


# --- floor plan ---------------------------------------------------------------


async def test_get_map_reports_rooms_with_areas(fake_connection, tmp_path):
    out = await server.roborock_get_map(output_dir=str(tmp_path))

    assert [room["name"] for room in out["rooms"]] == ["Kitchen", "Office"]
    # areas are reported rounded to whole square centimetres
    assert out["rooms"][0]["area_m2"] == pytest.approx(25 * 0.05**2, abs=0.01)
    assert out["total_area_m2"] == pytest.approx(50 * 0.05**2, abs=0.01)


async def test_get_map_keeps_polygons_out_of_the_tool_response(fake_connection, tmp_path):
    out = await server.roborock_get_map(output_dir=str(tmp_path))

    assert "outline_m" not in out["rooms"][0]
    assert out["rooms"][0]["outline_points"] == 4


async def test_get_map_writes_the_full_geometry_to_a_file(fake_connection, tmp_path):
    out = await server.roborock_get_map(output_dir=str(tmp_path))

    geometry = json.loads(Path(out["geometry_file"]).read_text())
    assert geometry["units"] == "meters"
    assert len(geometry["rooms"]) == 2
    assert len(geometry["rooms"][0]["outline_m"]) == 4
    assert geometry["walls_m"]


async def test_get_map_positions_the_plan_using_the_grid_offset(fake_connection, tmp_path):
    out = await server.roborock_get_map(output_dir=str(tmp_path))

    geometry = json.loads(Path(out["geometry_file"]).read_text())
    assert geometry["bounds_m"]["min_x"] == pytest.approx(11 * 0.05)  # left offset 10 + wall pixel


async def test_get_map_converts_charger_and_robot_to_metres(fake_connection, tmp_path):
    out = await server.roborock_get_map(output_dir=str(tmp_path))

    geometry = json.loads(Path(out["geometry_file"]).read_text())
    assert geometry["charger_m"] == [1.0, 2.0]
    assert geometry["robot_m"] == [3.0, 4.0]


async def test_get_map_saves_the_rendered_png(fake_connection, tmp_path):
    out = await server.roborock_get_map(output_dir=str(tmp_path))

    assert Path(out["image_file"]).read_bytes().startswith(b"\x89PNG")


async def test_get_map_can_skip_walls(fake_connection, tmp_path):
    out = await server.roborock_get_map(output_dir=str(tmp_path), include_walls=False)

    geometry = json.loads(Path(out["geometry_file"]).read_text())
    assert geometry["walls_m"] == []


async def test_get_map_names_the_file_after_the_active_map(fake_connection, tmp_path):
    out = await server.roborock_get_map(output_dir=str(tmp_path))

    assert Path(out["geometry_file"]).name == "floorplan-map0.json"


async def test_get_map_explains_an_unparsable_map(fake_connection, tmp_path):
    _, device = fake_connection
    device.v1_properties.map_content.raw_api_response = b"garbage"

    out = await server.roborock_get_map(output_dir=str(tmp_path))

    assert set(out) == {"error"}


async def test_get_maps_lists_the_floors(fake_connection):
    out = await server.roborock_get_maps()

    assert [m["name"] for m in out["maps"]] == ["Ground floor", "Upstairs"]
    assert out["maps"][0]["is_current"] is True
    assert out["current_map_flag"] == 0
