"""Unofficial MCP server for Roborock robot vacuums (V1 protocol), stdio transport."""

import functools
import json
import logging
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from roborock.exceptions import RoborockException
from roborock.roborock_typing import RoborockCommand

from . import __version__, mapgeom
from .auth import AuthRequiredError, cache_dir
from .connection import Connection, DeviceNotFoundError, UnsupportedProtocolError
from .formatting import (
    UnknownRoomError,
    format_floorplan,
    format_history,
    format_maintenance,
    format_map_list,
    format_rooms,
    format_status,
    resolve_room_names,
)
from .mapgeom import MapBlockError

# stderr by default; stdout is the MCP transport. WARNING, because library messages at INFO
# can contain device ids and room names.
logging.basicConfig(level=logging.WARNING)

MAX_HISTORY = 20
"""Each history entry is one more round trip to the vacuum."""


def control_enabled() -> bool:
    """The control tool moves the robot, so it exists only when the user switched it on."""
    return os.environ.get("ROBOROCK_ENABLE_CONTROL", "").strip().casefold() in {"1", "true", "yes", "on"}


def maps_dir() -> Path:
    """Where floor plans are written. Fixed by the user's configuration, never by a tool argument."""
    return Path(os.environ.get("ROBOROCK_MAP_DIR") or cache_dir() / "maps").expanduser()


INSTRUCTIONS = """\
Unofficial access to the user's own Roborock robot vacuum (V1 protocol).
- If the account has exactly one vacuum it is selected automatically; only pass
  device_name when the account has several.
- roborock_get_map returns a vector floor plan (room polygons in metres) and
  writes the full geometry to a JSON file; read that file for 3D models or
  drawings. It only ever reads the map that is currently active on the vacuum;
  call roborock_get_maps to see the other floors.
- Error codes and states are already translated to plain text.
- Room names and the floor plan describe the user's home: repeat only what was asked for.
"""
CONTROL_INSTRUCTIONS = """\
- roborock_clean physically moves the robot. Use it only when the user asked for it.
  Before cleaning specific rooms, call roborock_get_rooms once to learn the valid
  room names (they come from the user's Roborock app setup).
"""
NO_CONTROL_INSTRUCTIONS = """\
- This server is read-only: it cannot start, stop or dock the vacuum. The control
  tool exists only after the user sets ROBOROCK_ENABLE_CONTROL=1 for the server.
"""

mcp = MCPServer(
    name="roborock",
    version=__version__,
    instructions=INSTRUCTIONS + (CONTROL_INSTRUCTIONS if control_enabled() else NO_CONTROL_INSTRUCTIONS),
    log_level="WARNING",
)

# Every tool states all hints explicitly; the spec's defaults are pessimistic (destructive,
# open world). open_world_hint is False: the tools only reach the user's own vacuum.
READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
WRITES_FILE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
CONTROL = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)

_KNOWN_ERRORS = (
    AuthRequiredError,
    DeviceNotFoundError,
    UnsupportedProtocolError,
    UnknownRoomError,
    MapBlockError,
)

Tool = Callable[..., Awaitable[dict[str, Any]]]


def tool(*, title: str, annotations: ToolAnnotations, enabled: bool = True) -> Callable[[Tool], Tool]:
    """Register a tool. Failures the user can act on reach the model as tool errors with
    their message; anything else is a crash, and the SDK then withholds the text."""

    def decorator(function: Tool) -> Tool:
        @functools.wraps(function)
        async def guarded(*args: Any, **kwargs: Any) -> dict[str, Any]:
            try:
                return await function(*args, **kwargs)
            except _KNOWN_ERRORS as err:
                raise ToolError(str(err)) from err
            except RoborockException as err:
                raise ToolError(f"The vacuum did not answer as expected ({type(err).__name__}: {err})") from err

        if enabled:
            mcp.tool(title=title, annotations=annotations)(guarded)
        return guarded

    return decorator


@tool(title="Vacuum status", annotations=READ)
async def roborock_get_status(device_name: str | None = None) -> dict:
    """Current vacuum status: state, battery, active job, dock state, errors.

    Args:
        device_name: Only needed when the account has more than one vacuum.
    """
    conn = Connection.get()
    device = await conn.get_device(device_name)
    v1 = device.v1_properties
    await conn.refresh(device, v1.status, "status")
    return format_status(
        v1.status,
        device_name=device.name,
        model=device.product.model,
        local=device.is_local_connected,
    )


@tool(title="Mapped rooms", annotations=READ)
async def roborock_get_rooms(device_name: str | None = None) -> dict:
    """List the vacuum's mapped rooms (segment ids and names).

    Call this before room-specific cleaning if room names are unknown.
    """
    conn = Connection.get()
    device = await conn.get_device(device_name)
    v1 = device.v1_properties
    await conn.refresh(device, v1.rooms, "rooms")
    return format_rooms(v1.rooms.room_map)


@tool(title="Cleaning history", annotations=READ)
async def roborock_get_history(limit: int = 5, device_name: str | None = None) -> dict:
    """Cleaning history: lifetime statistics plus the last `limit` cleanings (at most 20)."""
    conn = Connection.get()
    device = await conn.get_device(device_name)
    v1 = device.v1_properties
    await conn.refresh(device, v1.clean_summary, "clean_summary")
    summary = v1.clean_summary
    records = []
    for record_id in (summary.records or [])[: min(max(0, limit), MAX_HISTORY)]:
        record = await summary.get_clean_record(record_id)
        if isinstance(record, list):  # some firmwares return a one-element list
            record = record[0] if record else None
        if record is not None:
            records.append(record)
    return format_history(summary, records)


@tool(title="Consumables and maintenance", annotations=READ)
async def roborock_get_maintenance(device_name: str | None = None) -> dict:
    """Consumables status (brushes, filter, sensors): remaining hours/percent and what is due next."""
    conn = Connection.get()
    device = await conn.get_device(device_name)
    v1 = device.v1_properties
    await conn.refresh(device, v1.consumables, "consumables")
    return format_maintenance(v1.consumables)


MIN_WALL_AREA_M2 = 0.02
"""Wall rings below this are scanning speckle rather than architecture."""


def _metres(point) -> tuple[float, float] | None:
    """Roborock map coordinates are millimetres from the map origin."""
    if point is None:
        return None
    return (point.x / 1000, point.y / 1000)


async def _current_map(conn, device, v1) -> tuple[int | None, str | None]:
    await conn.refresh(device, v1.maps, "maps")
    flag = v1.status.current_map
    listing = format_map_list(v1.maps.map_info, current_flag=flag)
    current = next((entry for entry in listing["maps"] if entry["is_current"]), None)
    return flag, (current["name"] if current else None)


@tool(title="Stored maps", annotations=READ)
async def roborock_get_maps(device_name: str | None = None) -> dict:
    """List the maps (floors) stored on the vacuum and which one is active.

    Only the active map can be read by roborock_get_map; switching floors has
    to be done in the Roborock app.
    """
    conn = Connection.get()
    device = await conn.get_device(device_name)
    v1 = device.v1_properties
    await conn.refresh(device, v1.status, "status")
    await conn.refresh(device, v1.maps, "maps")
    return format_map_list(v1.maps.map_info, current_flag=v1.status.current_map)


@tool(title="Floor plan of the active map", annotations=WRITES_FILE)
async def roborock_get_map(
    device_name: str | None = None,
    min_room_area_m2: float = 0.05,
    include_walls: bool = True,
) -> dict:
    """Vector floor plan of the active map: room outlines and walls, in metres.

    Writes the full geometry as JSON (room polygons with holes, wall outlines,
    charger and robot position) and saves the rendered map PNG next to it, then
    returns a summary with both paths. The polygons are meant to be read from
    the file — for a 3D model, a drawing, or an area breakdown. The files go to
    the folder the user configured (ROBOROCK_MAP_DIR, default: the cache dir).

    Args:
        device_name: Only needed when the account has more than one vacuum.
        min_room_area_m2: Drop room fragments smaller than this (scanning speckle).
        include_walls: Include traced wall outlines in the geometry file.
    """
    conn = Connection.get()
    device = await conn.get_device(device_name)
    v1 = device.v1_properties
    await conn.refresh(device, v1.status, "status")
    await conn.refresh(device, v1.rooms, "rooms")
    await conn.refresh(device, v1.map_content, "map_content")

    raw = v1.map_content.raw_api_response
    if not raw:
        raise ToolError("The vacuum returned no map data. Has it finished its first mapping run?")

    grid = mapgeom.parse_image_block(raw)
    names = {mapping.segment_id: mapping.raw_name for mapping in v1.rooms.room_map.values()}
    rooms = mapgeom.extract_rooms(grid, names, min_area_m2=min_room_area_m2)
    walls = mapgeom.extract_walls(grid, MIN_WALL_AREA_M2) if include_walls else ()

    map_flag, map_name = await _current_map(conn, device, v1)
    map_data = v1.map_content.map_data
    floorplan = format_floorplan(
        rooms,
        walls,
        charger_m=_metres(getattr(map_data, "charger", None)),
        robot_m=_metres(getattr(map_data, "vacuum_position", None)),
        map_name=map_name,
        map_flag=map_flag,
    )

    suffix = "" if map_flag is None else f"-map{map_flag}"
    # A floor plan describes a home: keep the folder and the files private to the user.
    directory = maps_dir()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    geometry_file = directory / f"floorplan{suffix}.json"
    geometry_file.write_text(json.dumps(floorplan, indent=2, ensure_ascii=False))
    geometry_file.chmod(0o600)
    image_file = None
    if v1.map_content.image_content:
        image_file = directory / f"map{suffix}.png"
        image_file.write_bytes(v1.map_content.image_content)
        image_file.chmod(0o600)

    return {
        "map_name": map_name,
        "map_flag": map_flag,
        "total_area_m2": floorplan["total_area_m2"],
        "bounds_m": floorplan["bounds_m"],
        "rooms": [
            {
                "segment_id": room["segment_id"],
                "name": room["name"],
                "area_m2": room["area_m2"],
                "centroid_m": room["centroid_m"],
                "outline_points": len(room["outline_m"]),
                "hole_count": len(room["holes_m"]),
            }
            for room in floorplan["rooms"]
        ],
        "wall_ring_count": len(floorplan["walls_m"]),
        "geometry_file": str(geometry_file),
        "image_file": str(image_file) if image_file else None,
    }


_ACTIONS = {
    "start": RoborockCommand.APP_START,
    "stop": RoborockCommand.APP_STOP,
    "pause": RoborockCommand.APP_PAUSE,
    "resume": RoborockCommand.APP_START,  # V1 resumes a paused job via app_start
    "dock": RoborockCommand.APP_CHARGE,
}


@tool(title="Control cleaning", annotations=CONTROL, enabled=control_enabled())
async def roborock_clean(
    action: str,
    room_names: list[str] | None = None,
    device_name: str | None = None,
) -> dict:
    """Control cleaning: start | stop | pause | resume | dock | rooms. Physically moves the robot.

    Args:
        action: One of start, stop, pause, resume, dock, rooms.
        room_names: Required for action="rooms" — room names as returned by
            roborock_get_rooms (case-insensitive; unique partial names allowed).
        device_name: Only needed when the account has more than one vacuum.
    """
    conn = Connection.get()
    device = await conn.get_device(device_name)
    v1 = device.v1_properties

    action_key = action.strip().casefold()
    if action_key == "rooms":
        if not room_names:
            raise ToolError("action='rooms' requires room_names (call roborock_get_rooms for valid names).")
        await conn.refresh(device, v1.rooms, "rooms")
        segments = resolve_room_names(v1.rooms.room_map, room_names)
        await v1.command.send(RoborockCommand.APP_SEGMENT_CLEAN, [{"segments": segments, "repeat": 1}])
    elif action_key in _ACTIONS:
        await v1.command.send(_ACTIONS[action_key])
    else:
        valid = ", ".join([*_ACTIONS, "rooms"])
        raise ToolError(f"Unknown action {action!r}. Valid actions: {valid}.")

    conn.invalidate(device)
    await conn.refresh(device, v1.status, "status")
    return {
        "action": action_key,
        "sent": True,
        "status": format_status(
            v1.status,
            device_name=device.name,
            model=device.product.model,
            local=device.is_local_connected,
        ),
    }


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
