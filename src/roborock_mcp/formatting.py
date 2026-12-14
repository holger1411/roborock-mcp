"""Pure formatters: python-roborock trait state -> LLM-friendly dicts.

No I/O here; every function takes already-refreshed trait objects. Keeps
tool output shape testable without a device.
"""

from datetime import datetime, timezone

from roborock import (
    FILTER_REPLACE_TIME,
    MAIN_BRUSH_REPLACE_TIME,
    SENSOR_DIRTY_REPLACE_TIME,
    SIDE_BRUSH_REPLACE_TIME,
)


class UnknownRoomError(Exception):
    """Requested room name cannot be resolved to a map segment."""


def format_status(status, *, device_name: str, model: str, local: bool) -> dict:
    return {
        "device": device_name,
        "model": model,
        "state": status.state_name,
        "battery_percent": status.battery,
        "error": status.error_code_name,
        "fan_mode": status.fan_speed_name,
        "water_mode": status.water_mode_name,
        "dock_state": str(status.dock_state),
        "current_job": {
            "area_m2": status.square_meter_clean_area,
            "duration_min": round((status.clean_time or 0) / 60, 1),
        },
        "connection": "local" if local else "cloud",
    }


def format_rooms(room_map) -> dict:
    rooms = [
        {"segment_id": mapping.segment_id, "name": mapping.raw_name}
        for mapping in sorted(room_map.values(), key=lambda m: m.segment_id)
    ]
    return {"rooms": rooms}


def resolve_room_names(room_map, requested: list[str]) -> list[int]:
    by_name = {m.raw_name.casefold(): m.segment_id for m in room_map.values()}
    valid = ", ".join(sorted(m.raw_name for m in room_map.values()))
    segments: list[int] = []
    for raw in requested:
        name = raw.strip().casefold()
        if name in by_name:  # exact match wins
            segments.append(by_name[name])
            continue
        partial = [seg for key, seg in by_name.items() if name in key]
        if len(partial) == 1:
            segments.append(partial[0])
        elif len(partial) > 1:
            raise UnknownRoomError(f"Room name {raw!r} is ambiguous. Valid rooms: {valid}.")
        else:
            raise UnknownRoomError(f"Unknown room {raw!r}. Valid rooms: {valid}.")
    return segments


def format_history(clean_summary, records: list) -> dict:
    recent = []
    for rec in records:
        begin = getattr(rec, "begin", None)
        recent.append(
            {
                "started_at": datetime.fromtimestamp(begin, tz=timezone.utc).astimezone().isoformat()
                if begin
                else None,
                "area_m2": rec.square_meter_area,
                "duration_min": round((rec.duration or 0) / 60, 1),
                "completed": bool(rec.complete),
                "error": rec.error,
            }
        )
    return {
        "lifetime": {
            "total_cleanings": clean_summary.clean_count,
            "total_area_m2": clean_summary.square_meter_clean_area,
            "total_hours": round((clean_summary.clean_time or 0) / 3600, 1),
            "dust_collections": clean_summary.dust_collection_count,
        },
        "recent": recent,
    }


COORDINATE_DIGITS = 3
"""Map coordinates are millimetre-accurate at best; more digits is noise."""


def _point(point) -> list[float]:
    return [round(value, COORDINATE_DIGITS) for value in point]


def _ring(ring) -> list[list[float]]:
    return [_point(point) for point in ring.points]


def format_floorplan(rooms, walls=(), *, charger_m=None, robot_m=None, map_name=None, map_flag=None) -> dict:
    """Vector floor plan: one polygon per room, plus wall outlines, in metres.

    Rings arrive oriented (counter-clockwise outline, clockwise hole); this
    splits each room into its outline and its holes so consumers that cannot
    handle holes can simply ignore them.
    """
    formatted_rooms = []
    for room in rooms:
        outlines = [r for r in room.rings if r.area_m2 > 0]
        holes = [r for r in room.rings if r.area_m2 < 0]
        formatted_rooms.append(
            {
                "segment_id": room.segment_id,
                "name": room.name,
                "area_m2": round(room.area_m2, 2),
                "centroid_m": _point(room.centroid_m),
                "outline_m": _ring(outlines[0]) if outlines else [],
                "holes_m": [_ring(hole) for hole in holes],
                "extra_outlines_m": [_ring(outline) for outline in outlines[1:]],
            }
        )

    points = [point for room in rooms for ring in room.rings for point in ring.points]
    bounds = {
        "min_x": round(min((x for x, _ in points), default=0.0), COORDINATE_DIGITS),
        "min_y": round(min((y for _, y in points), default=0.0), COORDINATE_DIGITS),
        "max_x": round(max((x for x, _ in points), default=0.0), COORDINATE_DIGITS),
        "max_y": round(max((y for _, y in points), default=0.0), COORDINATE_DIGITS),
    }
    return {
        "map_name": map_name,
        "map_flag": map_flag,
        "units": "meters",
        "total_area_m2": round(sum(room.area_m2 for room in rooms), 2),
        "bounds_m": bounds,
        "rooms": formatted_rooms,
        "walls_m": [_ring(wall) for wall in walls],
        "charger_m": _point(charger_m) if charger_m else None,
        "robot_m": _point(robot_m) if robot_m else None,
    }


def format_map_list(map_info, *, current_flag) -> dict:
    """List the maps (floors) stored on the vacuum; only one is active at a time."""
    maps = []
    for info in map_info or []:
        maps.append(
            {
                "map_flag": info.map_flag,
                "name": info.name or f"Map {info.map_flag}",
                "is_current": info.map_flag == current_flag,
                "rooms": [room.iot_name for room in info.rooms or []],
            }
        )
    return {"maps": maps, "current_map_flag": current_flag}


_CONSUMABLE_INTERVALS = {
    # attribute on ConsumableTrait -> (label, vendor replacement interval in seconds)
    "main_brush_time_left": ("main_brush", MAIN_BRUSH_REPLACE_TIME),
    "side_brush_time_left": ("side_brush", SIDE_BRUSH_REPLACE_TIME),
    "filter_time_left": ("filter", FILTER_REPLACE_TIME),
    "sensor_time_left": ("sensors", SENSOR_DIRTY_REPLACE_TIME),
}


def format_maintenance(consumables) -> dict:
    parts = []
    for attr, (label, interval) in _CONSUMABLE_INTERVALS.items():
        left = getattr(consumables, attr, None)
        if left is None:
            continue
        percent = max(0, min(100, round(left / interval * 100)))
        parts.append(
            {"part": label, "remaining_hours": round(left / 3600), "remaining_percent": percent}
        )
    next_due = min(parts, key=lambda p: p["remaining_percent"])["part"] if parts else None
    return {"consumables": parts, "next_due": next_due}
