import pytest
from mcp.server.mcpserver.exceptions import ToolError
from roborock.roborock_typing import RoborockCommand

from roborock_mcp import server


async def test_start_sends_app_start(fake_connection):
    _, device = fake_connection
    out = await server.roborock_clean(action="start")
    assert out["sent"] is True
    assert device.v1_properties.command.sent == [(RoborockCommand.APP_START, None)]
    assert out["status"]["state"] == "charging"  # fake status snapshot


async def test_dock_sends_app_charge(fake_connection):
    _, device = fake_connection
    await server.roborock_clean(action="dock")
    assert device.v1_properties.command.sent[0][0] == RoborockCommand.APP_CHARGE


async def test_rooms_resolves_names_to_segments(fake_connection):
    _, device = fake_connection
    out = await server.roborock_clean(action="rooms", room_names=["kitchen", "Office"])
    command, params = device.v1_properties.command.sent[0]
    assert command == RoborockCommand.APP_SEGMENT_CLEAN
    assert params == [{"segments": [1, 2], "repeat": 1}]
    assert out["sent"] is True


async def test_rooms_requires_room_names(fake_connection):
    with pytest.raises(ToolError, match="room_names"):
        await server.roborock_clean(action="rooms")


async def test_unknown_room_is_reported(fake_connection):
    with pytest.raises(ToolError, match="Kitchen"):  # lists valid rooms
        await server.roborock_clean(action="rooms", room_names=["Garage"])


async def test_invalid_action_is_reported(fake_connection):
    with pytest.raises(ToolError, match="fly"):
        await server.roborock_clean(action="fly")
    _, device = fake_connection
    assert device.v1_properties.command.sent == []


async def test_action_invalidates_snapshot(fake_connection):
    conn, device = fake_connection
    status = device.v1_properties.status
    await server.roborock_get_status()
    assert status.refresh_calls == 1
    await server.roborock_clean(action="start")  # invalidate + fresh status in response
    assert status.refresh_calls == 2
