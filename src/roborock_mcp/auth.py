"""Cached-credential handling for the Roborock cloud login.

Roborock enforces 2FA (email code) on new clients, so the server never
logs in by itself: it only consumes the UserData cache written by the
interactive login helper (`python -m roborock_mcp.login`). The cache file
contains session tokens and is written with mode 600; treat it as a secret.
"""

import json
import os
from pathlib import Path

from roborock import UserData

LOGIN_HINT = (
    "No cached Roborock login found. Run the one-time interactive login "
    "first: `python -m roborock_mcp.login` (Roborock sends a confirmation "
    "code to your account email). Requires ROBOROCK_EMAIL to be set."
)


class AuthRequiredError(Exception):
    """Login state is missing or unusable; user action is required."""


def get_username() -> str:
    email = os.environ.get("ROBOROCK_EMAIL")
    if not email:
        raise AuthRequiredError("ROBOROCK_EMAIL is not set.")
    return email


def cache_dir() -> Path:
    return Path(os.environ.get("ROBOROCK_CACHE_DIR", str(Path.home() / ".config" / "roborock-mcp")))


def cache_file() -> Path:
    return cache_dir() / "userdata.json"


def load_cached_user_data() -> UserData:
    path = cache_file()
    if not path.exists():
        raise AuthRequiredError(LOGIN_HINT)
    try:
        return UserData.from_dict(json.loads(path.read_text()))
    except (ValueError, KeyError, TypeError) as err:
        raise AuthRequiredError(f"Login cache at {path} is unreadable ({err}). {LOGIN_HINT}") from err


def save_user_data(user_data: UserData) -> Path:
    directory = cache_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = cache_file()
    path.write_text(json.dumps(user_data.as_dict()))
    os.chmod(path, 0o600)
    return path
