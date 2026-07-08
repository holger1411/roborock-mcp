"""Shared synthetic fakes for python-roborock objects. No real data."""

from types import SimpleNamespace

import pytest

from roborock_mcp.connection import Connection


class FakeTrait(SimpleNamespace):
    """Duck-typed stand-in for any V1 trait: refresh() counts calls."""

    def __init__(self, **attrs):
        super().__init__(**attrs)
        self.refresh_calls = 0

    async def refresh(self):
        self.refresh_calls += 1


class FakeCommandTrait:
    def __init__(self):
        self.sent: list[tuple] = []

    async def send(self, command, params=None):
        self.sent.append((command, params))
        return {"ok": 1}


def make_room_map():
    def room(seg, name):
        return SimpleNamespace(segment_id=seg, iot_id=str(1000 + seg), raw_name=name)

    return {seg: room(seg, name) for seg, name in [(1, "Kitchen"), (2, "Office"), (3, "Bathroom")]}


def make_v1():
    return SimpleNamespace(
        status=FakeTrait(
            state_name="charging",
            battery=93,
            error_code_name="none",
            fan_speed_name="balanced",
            water_mode_name="standard",
            dock_state="charging",
            square_meter_clean_area=15.7,
            clean_time=866,
        ),
        rooms=FakeTrait(room_map=make_room_map()),
        clean_summary=FakeTrait(
            clean_count=24,
            square_meter_clean_area=516.5,
            clean_time=29894,
            dust_collection_count=21,
            records=[1751970954, 1751969895],
        ),
        consumables=FakeTrait(
            main_brush_time_left=1054800,
            side_brush_time_left=691200,
            filter_time_left=514800,
            sensor_time_left=79200,
        ),
        command=FakeCommandTrait(),
    )


class FakeDevice:
    def __init__(self, name="Vacuum", duid="duid-1", model="roborock.vacuum.test", v1=True):
        self.name = name
        self.duid = duid
        self.product = SimpleNamespace(model=model)
        self.is_local_connected = True
        self.v1_properties = make_v1() if v1 else None


class FakeManager:
    def __init__(self, devices):
        self._devices = devices
        self.discover_calls = 0

    async def discover_devices(self):
        self.discover_calls += 1
        return self._devices

    async def get_devices(self):
        return self._devices

    async def close(self):
        pass


@pytest.fixture
def fake_connection():
    Connection.reset()
    conn = Connection.get()
    device = FakeDevice()
    conn._manager = FakeManager([device])  # bypass real login/manager creation
    yield conn, device
    Connection.reset()
