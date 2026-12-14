import pytest

from roborock_mcp import formatting, mapgeom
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


# --- floor plan ---------------------------------------------------------------


def square(x0, y0, side):
    return ((x0, y0), (x0 + side, y0), (x0 + side, y0 + side), (x0, y0 + side))


def make_room(segment_id=1, name="Kitchen", side=2.0, origin=(0.0, 0.0)):
    ring = mapgeom.Ring(points=square(*origin, side), area_m2=side**2)
    return mapgeom.RoomGeometry(
        segment_id=segment_id,
        name=name,
        area_m2=side**2,
        centroid_m=(origin[0] + side / 2, origin[1] + side / 2),
        rings=(ring,),
    )


def test_format_floorplan_lists_rooms_with_outlines():
    out = formatting.format_floorplan((make_room(),))
    (room,) = out["rooms"]
    assert room["segment_id"] == 1
    assert room["name"] == "Kitchen"
    assert room["area_m2"] == 4.0
    assert room["outline_m"][0] == [0.0, 0.0]
    assert len(room["outline_m"]) == 4


def test_format_floorplan_splits_holes_out_of_the_outline():
    outer = mapgeom.Ring(points=square(0, 0, 3), area_m2=9.0)
    hole = mapgeom.Ring(points=square(1, 1, 1)[::-1], area_m2=-1.0)
    room = mapgeom.RoomGeometry(1, "Kitchen", 8.0, (1.5, 1.5), (outer, hole))

    (formatted,) = formatting.format_floorplan((room,))["rooms"]

    assert len(formatted["outline_m"]) == 4
    assert len(formatted["holes_m"]) == 1


def test_format_floorplan_sums_the_total_area():
    rooms = (make_room(1, "Kitchen"), make_room(2, "Hall", side=3.0, origin=(5.0, 0.0)))

    assert formatting.format_floorplan(rooms)["total_area_m2"] == 13.0


def test_format_floorplan_reports_bounds_across_all_rooms():
    rooms = (make_room(1, "Kitchen"), make_room(2, "Hall", side=3.0, origin=(5.0, 1.0)))

    assert formatting.format_floorplan(rooms)["bounds_m"] == {
        "min_x": 0.0,
        "min_y": 0.0,
        "max_x": 8.0,
        "max_y": 4.0,
    }


def test_format_floorplan_rounds_coordinates_to_millimetres():
    room = make_room(side=1.23456)

    (formatted,) = formatting.format_floorplan((room,))["rooms"]

    assert formatted["outline_m"][1] == [1.235, 0.0]


def test_format_floorplan_includes_walls_and_marker_positions():
    walls = (mapgeom.Ring(points=square(0, 0, 1), area_m2=1.0),)

    out = formatting.format_floorplan((make_room(),), walls, charger_m=(1.0, 2.0), robot_m=(3.0, 4.0))

    assert out["walls_m"] == [[[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]]
    assert out["charger_m"] == [1.0, 2.0]
    assert out["robot_m"] == [3.0, 4.0]


def test_format_floorplan_omits_markers_that_are_unknown():
    out = formatting.format_floorplan((make_room(),))

    assert out["charger_m"] is None
    assert out["robot_m"] is None


def test_format_floorplan_of_an_empty_map_has_zero_bounds():
    out = formatting.format_floorplan(())

    assert out["rooms"] == []
    assert out["bounds_m"] == {"min_x": 0.0, "min_y": 0.0, "max_x": 0.0, "max_y": 0.0}


# --- map (floor) list ---------------------------------------------------------


class FakeMapInfo:
    def __init__(self, map_flag, name, rooms=()):
        self.map_flag = map_flag
        self.name = name
        self.rooms = [type("R", (), {"iot_name": n})() for n in rooms]


def test_format_map_list_marks_the_active_map():
    maps = [FakeMapInfo(0, "Ground floor"), FakeMapInfo(1, "Upstairs")]

    out = formatting.format_map_list(maps, current_flag=1)

    assert [m["is_current"] for m in out["maps"]] == [False, True]
    assert out["current_map_flag"] == 1


def test_format_map_list_falls_back_to_a_label_for_unnamed_maps():
    out = formatting.format_map_list([FakeMapInfo(0, "")], current_flag=0)

    assert out["maps"][0]["name"] == "Map 0"


def test_format_map_list_includes_room_names():
    out = formatting.format_map_list([FakeMapInfo(0, "Ground floor", ("Kitchen", "Hall"))], current_flag=0)

    assert out["maps"][0]["rooms"] == ["Kitchen", "Hall"]


def test_format_map_list_handles_a_device_without_maps():
    assert formatting.format_map_list(None, current_flag=None) == {"maps": [], "current_map_flag": None}
