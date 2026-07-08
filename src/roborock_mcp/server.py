"""Unofficial MCP server for Roborock robot vacuums (V1 protocol), stdio transport."""

import logging

from mcp.server.fastmcp import FastMCP
from roborock.roborock_typing import RoborockCommand

from .auth import AuthRequiredError
from .connection import Connection, DeviceNotFoundError, UnsupportedProtocolError
from .formatting import (
    UnknownRoomError,
    format_history,
    format_maintenance,
    format_rooms,
    format_status,
    resolve_room_names,
)

logging.basicConfig(level=logging.INFO)  # stderr by default; stdout is the MCP transport

INSTRUCTIONS = """\
This server controls a Roborock robot vacuum (V1 protocol).
- If the account has exactly one vacuum it is selected automatically; only pass
  device_name when the account has several.
- Before cleaning specific rooms, call roborock_get_rooms once to learn the
  valid room names (they come from the user's Roborock app setup).
- Error codes and states are already translated to plain text.
- Control actions (start/stop/pause/dock) are safe and reversible.
- All tools return {"error": "..."} instead of raising; surface that text to the user.
"""

mcp = FastMCP("roborock", instructions=INSTRUCTIONS)

_KNOWN_ERRORS = (AuthRequiredError, DeviceNotFoundError, UnsupportedProtocolError, UnknownRoomError)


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
