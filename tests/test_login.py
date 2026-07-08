"""Login flow: password first, email-code fallback, same client instance."""

import pytest
from roborock import UserData
from roborock.exceptions import RoborockException

from roborock_mcp import auth, login
from tests.test_auth import SYNTHETIC_USER_DATA


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOROCK_CACHE_DIR", str(tmp_path))
    monkeypatch.setenv("ROBOROCK_EMAIL", "you@example.com")
    return tmp_path


class FakeApi:
    """Stands in for RoborockApiClient; records which methods were called."""

    def __init__(self, *, password_ok: bool):
        self.password_ok = password_ok
        self.calls: list[str] = []
        self.user_data = UserData.from_dict(SYNTHETIC_USER_DATA)

    async def pass_login(self, password):
        self.calls.append("pass_login")
        if not self.password_ok:
            raise RoborockException("need two-step validate - response code: 2031")
        return self.user_data

    async def request_code(self):
        self.calls.append("request_code")

    async def code_login(self, code):
        self.calls.append(f"code_login:{code}")
        return self.user_data


async def test_password_login_success(env, monkeypatch):
    monkeypatch.setenv("ROBOROCK_PASSWORD", "hunter2")
    api = FakeApi(password_ok=True)
    assert await login.login(api=api) == 0
    assert api.calls == ["pass_login"]
    assert auth.cache_file().exists()


async def test_falls_back_to_email_code(env, monkeypatch):
    monkeypatch.setenv("ROBOROCK_PASSWORD", "hunter2")
    api = FakeApi(password_ok=False)
    assert await login.login(api=api, code_reader=lambda _prompt: " 123456 ") == 0
    assert api.calls == ["pass_login", "request_code", "code_login:123456"]
    assert auth.cache_file().exists()


async def test_no_password_goes_straight_to_code(env, monkeypatch):
    monkeypatch.delenv("ROBOROCK_PASSWORD", raising=False)
    api = FakeApi(password_ok=True)
    assert await login.login(api=api, code_reader=lambda _prompt: "654321") == 0
    assert api.calls == ["request_code", "code_login:654321"]
