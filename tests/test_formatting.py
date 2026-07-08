import pytest

from roborock_mcp import formatting
from tests.conftest import make_room_map, make_v1


def test_format_status_fields():
    v1 = make_v1()
    out = formatting.format_status(v1.status, device_name="Vacuum", model="roborock.vacuum.test", local=True)
    assert out["state"] == "charging"
    assert out["battery_percent"] == 93
    assert out["error"] == "none"
    assert out["connection"] == "local"
    assert out["current_job"] == {"area_m2": 15.7, "duration_min": 14.4}


def test_format_rooms_sorted():
    out = formatting.format_rooms(make_room_map())
    assert out["rooms"][0] == {"segment_id": 1, "name": "Kitchen"}
    assert len(out["rooms"]) == 3


def test_resolve_room_names_exact_and_fuzzy():
    room_map = make_room_map()
    assert formatting.resolve_room_names(room_map, ["kitchen"]) == [1]
    assert formatting.resolve_room_names(room_map, ["Off"]) == [2]  # unique prefix/substring


def test_resolve_room_names_unknown_lists_valid():
    with pytest.raises(formatting.UnknownRoomError, match="Kitchen"):
        formatting.resolve_room_names(make_room_map(), ["Garage"])


def test_exact_match_beats_substring():
    room_map = make_room_map()
    room_map[4] = type(room_map[1])(segment_id=4, iot_id="1004", raw_name="Kitchenette")
    assert formatting.resolve_room_names(room_map, ["Kitchen"]) == [1]
    with pytest.raises(formatting.UnknownRoomError, match="ambiguous"):
        formatting.resolve_room_names(room_map, ["Kitch"])


def test_format_history_and_maintenance():
    v1 = make_v1()
    records = [
        type("R", (), {"begin": 1751970954, "square_meter_area": 15.7, "duration": 866, "complete": 1, "error": 0})()
    ]
    hist = formatting.format_history(v1.clean_summary, records)
    assert hist["lifetime"]["total_cleanings"] == 24
    assert hist["recent"][0]["area_m2"] == 15.7
    assert hist["recent"][0]["completed"] is True

    maint = formatting.format_maintenance(v1.consumables)
    parts = {p["part"]: p for p in maint["consumables"]}
    assert parts["main_brush"]["remaining_hours"] == 293
    assert 0 <= parts["main_brush"]["remaining_percent"] <= 100
    assert maint["next_due"] == "sensors"
