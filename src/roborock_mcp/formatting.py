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
