"""Tool-level tests against the fake connection (no network)."""

from roborock_mcp import server


async def test_get_status(fake_connection):
    out = await server.roborock_get_status()
    assert out["battery_percent"] == 93
    assert out["connection"] == "local"


async def test_get_rooms(fake_connection):
    out = await server.roborock_get_rooms()
    assert {"segment_id": 1, "name": "Kitchen"} in out["rooms"]


async def test_get_history_uses_summary(fake_connection):
    out = await server.roborock_get_history(limit=0)
    assert out["lifetime"]["total_cleanings"] == 24
    assert out["recent"] == []


async def test_get_maintenance(fake_connection):
    out = await server.roborock_get_maintenance()
    assert out["next_due"] == "sensors"


async def test_errors_are_llm_readable(fake_connection):
    out = await server.roborock_get_status(device_name="does not exist")
    assert "error" in out
    assert "Vacuum" in out["error"]  # lists available device names


async def test_missing_login_is_explained(monkeypatch, tmp_path):
    from roborock_mcp.connection import Connection

    Connection.reset()
    monkeypatch.setenv("ROBOROCK_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("ROBOROCK_EMAIL", "you@example.com")
    out = await server.roborock_get_status()
    assert "roborock_mcp.login" in out["error"]
    Connection.reset()
