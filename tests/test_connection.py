import pytest

from roborock_mcp.connection import (
    Connection,
    DeviceNotFoundError,
    UnsupportedProtocolError,
)
from tests.conftest import FakeDevice, FakeManager


async def test_single_device_auto_selected(fake_connection):
    conn, device = fake_connection
    assert await conn.get_device() is device


async def test_device_by_name_case_insensitive(fake_connection):
    conn, device = fake_connection
    assert await conn.get_device("vacuum") is device


async def test_unknown_name_lists_available(fake_connection):
    conn, _ = fake_connection
    with pytest.raises(DeviceNotFoundError, match="Vacuum"):
        await conn.get_device("garage bot")


async def test_multiple_devices_require_name():
    Connection.reset()
    conn = Connection.get()
    conn._manager = FakeManager(
        [FakeDevice(name="Upstairs", duid="a"), FakeDevice(name="Downstairs", duid="b")]
    )
    with pytest.raises(DeviceNotFoundError, match="Upstairs"):
        await conn.get_device()
    assert (await conn.get_device("downstairs")).duid == "b"
    Connection.reset()


async def test_non_v1_device_rejected():
    Connection.reset()
    conn = Connection.get()
    conn._manager = FakeManager([FakeDevice(v1=False)])
    with pytest.raises(UnsupportedProtocolError):
        await conn.get_device()
    Connection.reset()


async def test_refresh_respects_ttl(fake_connection, monkeypatch):
    conn, device = fake_connection
    trait = device.v1_properties.status
    fake_now = [1000.0]
    monkeypatch.setattr("roborock_mcp.connection.time.monotonic", lambda: fake_now[0])

    await conn.refresh(device, trait, "status")
    await conn.refresh(device, trait, "status")
    assert trait.refresh_calls == 1  # second call within TTL

    fake_now[0] += 31
    await conn.refresh(device, trait, "status")
    assert trait.refresh_calls == 2


async def test_invalidate_forces_refresh(fake_connection):
    conn, device = fake_connection
    trait = device.v1_properties.status
    await conn.refresh(device, trait, "status")
    conn.invalidate(device)
    await conn.refresh(device, trait, "status")
    assert trait.refresh_calls == 2
