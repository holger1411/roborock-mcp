"""Unofficial MCP server for Roborock robot vacuums (V1 protocol), stdio transport."""

import json
import logging
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from roborock.roborock_typing import RoborockCommand

from . import mapgeom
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

logging.basicConfig(level=logging.INFO)  # stderr by default; stdout is the MCP transport

INSTRUCTIONS = """\
This server controls a Roborock robot vacuum (V1 protocol).
- If the account has exactly one vacuum it is selected automatically; only pass
  device_name when the account has several.
- Before cleaning specific rooms, call roborock_get_rooms once to learn the
  valid room names (they come from the user's Roborock app setup).
- roborock_get_map returns a vector floor plan (room polygons in metres) and
  writes the full geometry to a JSON file; read that file for 3D models or
  drawings. It only ever reads the map that is currently active on the vacuum —
  call roborock_get_maps to see the other floors.
- Error codes and states are already translated to plain text.
- Control actions (start/stop/pause/dock) are safe and reversible.
- All tools return {"error": "..."} instead of raising; surface that text to the user.
"""

mcp = FastMCP("roborock", instructions=INSTRUCTIONS)

_KNOWN_ERRORS = (
    AuthRequiredError,
    DeviceNotFoundError,
    UnsupportedProtocolError,
    UnknownRoomError,
    MapBlockError,
)


def _error_dict(err: Exception) -> dict:
    if isinstance(err, _KNOWN_ERRORS):
        return {"error": str(err)}
    return {"error": f"{type(err).__name__}: {err}"}


@mcp.tool()
async def roborock_get_status(device_name: str | None = None) -> dict:
    """Current vacuum status: state, battery, active job, dock state, errors.

    Args:
        device_name: Only needed when the account has more than one vacuum.
    """
    try:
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
    except Exception as err:  # noqa: BLE001 — tools must never raise at the LLM
        return _error_dict(err)


@mcp.tool()
async def roborock_get_rooms(device_name: str | None = None) -> dict:
    """List the vacuum's mapped rooms (segment ids and names).

    Call this before room-specific cleaning if room names are unknown.
    """
    try:
        conn = Connection.get()
        device = await conn.get_device(device_name)
        v1 = device.v1_properties
        await conn.refresh(device, v1.rooms, "rooms")
        return format_rooms(v1.rooms.room_map)
    except Exception as err:  # noqa: BLE001
        return _error_dict(err)


@mcp.tool()
async def roborock_get_history(limit: int = 5, device_name: str | None = None) -> dict:
    """Cleaning history: lifetime statistics plus the last `limit` cleanings."""
    try:
        conn = Connection.get()
        device = await conn.get_device(device_name)
        v1 = device.v1_properties
        await conn.refresh(device, v1.clean_summary, "clean_summary")
        summary = v1.clean_summary
        records = []
        for record_id in (summary.records or [])[: max(0, limit)]:
            record = await summary.get_clean_record(record_id)
            if isinstance(record, list):  # some firmwares return a one-element list
                record = record[0] if record else None
            if record is not None:
                records.append(record)
        return format_history(summary, records)
    except Exception as err:  # noqa: BLE001
        return _error_dict(err)


@mcp.tool()
async def roborock_get_maintenance(device_name: str | None = None) -> dict:
    """Consumables status (brushes, filter, sensors): remaining hours/percent and what is due next."""
    try:
        conn = Connection.get()
        device = await conn.get_device(device_name)
        v1 = device.v1_properties
        await conn.refresh(device, v1.consumables, "consumables")
        return format_maintenance(v1.consumables)
    except Exception as err:  # noqa: BLE001
        return _error_dict(err)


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


@mcp.tool()
async def roborock_get_maps(device_name: str | None = None) -> dict:
    """List the maps (floors) stored on the vacuum and which one is active.

    Only the active map can be read by roborock_get_map; switching floors has
    to be done in the Roborock app.
    """
    try:
        conn = Connection.get()
        device = await conn.get_device(device_name)
        v1 = device.v1_properties
        await conn.refresh(device, v1.status, "status")
        await conn.refresh(device, v1.maps, "maps")
        return format_map_list(v1.maps.map_info, current_flag=v1.status.current_map)
    except Exception as err:  # noqa: BLE001
        return _error_dict(err)


@mcp.tool()
async def roborock_get_map(
    device_name: str | None = None,
    output_dir: str | None = None,
    min_room_area_m2: float = 0.05,
    include_walls: bool = True,
) -> dict:
    """Vector floor plan of the active map: room outlines and walls, in metres.

    Writes the full geometry as JSON (room polygons with holes, wall outlines,
    charger and robot position) and saves the rendered map PNG next to it, then
    returns a summary with both paths. The polygons are meant to be read from
    the file — for a 3D model, a drawing, or an area breakdown.

    Args:
        device_name: Only needed when the account has more than one vacuum.
        output_dir: Where to write the files. Defaults to the server's cache dir.
        min_room_area_m2: Drop room fragments smaller than this (scanning speckle).
        include_walls: Include traced wall outlines in the geometry file.
    """
    try:
        conn = Connection.get()
        device = await conn.get_device(device_name)
        v1 = device.v1_properties
        await conn.refresh(device, v1.status, "status")
        await conn.refresh(device, v1.rooms, "rooms")
        await conn.refresh(device, v1.map_content, "map_content")

        raw = v1.map_content.raw_api_response
        if not raw:
            return {"error": "The vacuum returned no map data. Has it finished its first mapping run?"}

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
        directory = Path(output_dir) if output_dir else cache_dir() / "maps"
        directory.mkdir(parents=True, exist_ok=True)
        geometry_file = directory / f"floorplan{suffix}.json"
        geometry_file.write_text(json.dumps(floorplan, indent=2, ensure_ascii=False))
        image_file = None
        if v1.map_content.image_content:
            image_file = directory / f"map{suffix}.png"
            image_file.write_bytes(v1.map_content.image_content)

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
    except Exception as err:  # noqa: BLE001
        return _error_dict(err)


_ACTIONS = {
    "start": RoborockCommand.APP_START,
    "stop": RoborockCommand.APP_STOP,
    "pause": RoborockCommand.APP_PAUSE,
    "resume": RoborockCommand.APP_START,  # V1 resumes a paused job via app_start
    "dock": RoborockCommand.APP_CHARGE,
}


@mcp.tool()
async def roborock_clean(
    action: str,
    room_names: list[str] | None = None,
    device_name: str | None = None,
) -> dict:
    """Control cleaning: start | stop | pause | resume | dock | rooms.

    Args:
        action: One of start, stop, pause, resume, dock, rooms.
        room_names: Required for action="rooms" — room names as returned by
            roborock_get_rooms (case-insensitive; unique partial names allowed).
        device_name: Only needed when the account has more than one vacuum.
    """
    try:
        conn = Connection.get()
        device = await conn.get_device(device_name)
        v1 = device.v1_properties

        action_key = action.strip().casefold()
        if action_key == "rooms":
            if not room_names:
                return {"error": "action='rooms' requires room_names (call roborock_get_rooms for valid names)."}
            await conn.refresh(device, v1.rooms, "rooms")
            segments = resolve_room_names(v1.rooms.room_map, room_names)
            await v1.command.send(RoborockCommand.APP_SEGMENT_CLEAN, [{"segments": segments, "repeat": 1}])
        elif action_key in _ACTIONS:
            await v1.command.send(_ACTIONS[action_key])
        else:
            valid = ", ".join([*_ACTIONS, "rooms"])
            return {"error": f"Unknown action {action!r}. Valid actions: {valid}."}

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
    except Exception as err:  # noqa: BLE001
        return _error_dict(err)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
