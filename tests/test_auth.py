"""Auth cache behavior — synthetic UserData only, never real tokens."""

import pytest

from roborock_mcp import auth

# Minimal synthetic UserData payload accepted by UserData.from_dict.
SYNTHETIC_USER_DATA = {
    "uid": 1,
    "tokentype": "token",
    "token": "synthetic-token",
    "rruid": "r-synthetic",
    "region": "eu",
    "country": "DE",
    "countrycode": "49",
    "nickname": "test",
    "rriot": {
        "u": "u-synthetic",
        "s": "s-synthetic",
        "h": "h-synthetic",
        "k": "k-synthetic",
        "r": {
            "r": "EU",
            "a": "https://api.example",
            "m": "tcp://mqtt.example:1883",
            "l": "https://l.example",
        },
    },
}


@pytest.fixture
def cache_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOROCK_CACHE_DIR", str(tmp_path))
    return tmp_path


def test_get_username_requires_env(monkeypatch):
    monkeypatch.delenv("ROBOROCK_EMAIL", raising=False)
    with pytest.raises(auth.AuthRequiredError):
        auth.get_username()


def test_get_username_reads_env(monkeypatch):
    monkeypatch.setenv("ROBOROCK_EMAIL", "you@example.com")
    assert auth.get_username() == "you@example.com"


def test_load_without_cache_raises_with_hint(cache_dir):
    with pytest.raises(auth.AuthRequiredError, match="roborock_mcp.login"):
        auth.load_cached_user_data()


def test_save_then_load_roundtrip(cache_dir):
    from roborock import UserData

    saved = auth.save_user_data(UserData.from_dict(SYNTHETIC_USER_DATA))
    assert saved == cache_dir / "userdata.json"
    assert oct(saved.stat().st_mode & 0o777) == "0o600"
    loaded = auth.load_cached_user_data()
    assert loaded.rriot.u == "u-synthetic"


def test_corrupt_cache_raises_auth_required(cache_dir):
    (cache_dir / "userdata.json").write_text("{not json")
    with pytest.raises(auth.AuthRequiredError):
        auth.load_cached_user_data()
