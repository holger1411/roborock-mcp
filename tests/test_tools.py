"""Tool-level tests against the fake connection (no network)."""

import json
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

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
    with pytest.raises(ToolError, match="Vacuum"):  # lists available device names
        await server.roborock_get_status(device_name="does not exist")


async def test_missing_login_is_explained(monkeypatch, tmp_path):
    from roborock_mcp.connection import Connection

    Connection.reset()
    monkeypatch.setenv("ROBOROCK_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("ROBOROCK_EMAIL", "you@example.com")
    with pytest.raises(ToolError, match="roborock_mcp.login"):
        await server.roborock_get_status()
    Connection.reset()


# --- floor plan ---------------------------------------------------------------


@pytest.fixture(autouse=True)
def map_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("ROBOROCK_MAP_DIR", str(tmp_path / "maps"))



async def test_get_map_reports_rooms_with_areas(fake_connection, tmp_path):
    out = await server.roborock_get_map()

    assert [room["name"] for room in out["rooms"]] == ["Kitchen", "Office"]
    # areas are reported rounded to whole square centimetres
    assert out["rooms"][0]["area_m2"] == pytest.approx(25 * 0.05**2, abs=0.01)
    assert out["total_area_m2"] == pytest.approx(50 * 0.05**2, abs=0.01)


async def test_get_map_keeps_polygons_out_of_the_tool_response(fake_connection, tmp_path):
    out = await server.roborock_get_map()

    assert "outline_m" not in out["rooms"][0]
    assert out["rooms"][0]["outline_points"] == 4


async def test_get_map_writes_the_full_geometry_to_a_file(fake_connection, tmp_path):
    out = await server.roborock_get_map()

    geometry = json.loads(Path(out["geometry_file"]).read_text())
    assert geometry["units"] == "meters"
    assert len(geometry["rooms"]) == 2
    assert len(geometry["rooms"][0]["outline_m"]) == 4
    assert geometry["walls_m"]


async def test_get_map_positions_the_plan_using_the_grid_offset(fake_connection, tmp_path):
    out = await server.roborock_get_map()

    geometry = json.loads(Path(out["geometry_file"]).read_text())
    assert geometry["bounds_m"]["min_x"] == pytest.approx(11 * 0.05)  # left offset 10 + wall pixel


async def test_get_map_converts_charger_and_robot_to_metres(fake_connection, tmp_path):
    out = await server.roborock_get_map()

    geometry = json.loads(Path(out["geometry_file"]).read_text())
    assert geometry["charger_m"] == [1.0, 2.0]
    assert geometry["robot_m"] == [3.0, 4.0]


async def test_get_map_saves_the_rendered_png(fake_connection, tmp_path):
    out = await server.roborock_get_map()

    assert Path(out["image_file"]).read_bytes().startswith(b"\x89PNG")


async def test_get_map_can_skip_walls(fake_connection, tmp_path):
    out = await server.roborock_get_map(include_walls=False)

    geometry = json.loads(Path(out["geometry_file"]).read_text())
    assert geometry["walls_m"] == []


async def test_get_map_names_the_file_after_the_active_map(fake_connection, tmp_path):
    out = await server.roborock_get_map()

    assert Path(out["geometry_file"]).name == "floorplan-map0.json"


async def test_get_map_explains_an_unparsable_map(fake_connection, tmp_path):
    _, device = fake_connection
    device.v1_properties.map_content.raw_api_response = b"garbage"

    with pytest.raises(ToolError, match="no image block"):
        await server.roborock_get_map()


async def test_get_maps_lists_the_floors(fake_connection):
    out = await server.roborock_get_maps()

    assert [m["name"] for m in out["maps"]] == ["Ground floor", "Upstairs"]
    assert out["maps"][0]["is_current"] is True
    assert out["current_map_flag"] == 0


async def test_get_map_writes_private_files_only_into_the_configured_folder(fake_connection, tmp_path):
    out = await server.roborock_get_map()

    geometry_file = Path(out["geometry_file"])
    assert geometry_file.parent == tmp_path / "maps"
    assert geometry_file.stat().st_mode & 0o077 == 0
    assert "output_dir" not in server.roborock_get_map.__wrapped__.__code__.co_varnames


async def test_unexpected_library_failures_become_tool_errors(fake_connection):
    from roborock.exceptions import RoborockTimeout

    _, device = fake_connection

    async def fail():
        raise RoborockTimeout("no answer")

    device.v1_properties.consumables.refresh = fail
    with pytest.raises(ToolError, match="RoborockTimeout"):
        await server.roborock_get_maintenance()


# --- what a client is offered ---------------------------------------------------


async def test_every_offered_tool_has_a_title_and_all_hints():
    tools = await server.mcp.list_tools()
    assert len(tools) >= 6
    for tool in tools:
        hints = tool.annotations
        assert tool.title, tool.name
        assert None not in (hints.read_only_hint, hints.destructive_hint, hints.idempotent_hint, hints.open_world_hint)


def test_the_control_tool_is_off_unless_the_user_switched_it_on(monkeypatch):
    monkeypatch.delenv("ROBOROCK_ENABLE_CONTROL", raising=False)
    assert server.control_enabled() is False
    monkeypatch.setenv("ROBOROCK_ENABLE_CONTROL", "1")
    assert server.control_enabled() is True
    monkeypatch.setenv("ROBOROCK_ENABLE_CONTROL", "no")
    assert server.control_enabled() is False
