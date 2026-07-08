"""One-time interactive Roborock login (2FA email-code flow).

Run: `python -m roborock_mcp.login`

Tries a plain password login first (works if the account has 2FA relaxed);
on any failure it falls back to the email-code flow. request_code() and
code_login() MUST run on the same RoborockApiClient instance — the code is
bound to the client's per-instance device identifier.
"""

import asyncio
import os
import sys

from roborock.exceptions import RoborockException
from roborock.web_api import RoborockApiClient

from .auth import get_username, save_user_data


async def login(api: RoborockApiClient | None = None, code_reader=input) -> int:
    username = get_username()
    if api is None:
        api = RoborockApiClient(username=username)

    user_data = None
    password = os.environ.get("ROBOROCK_PASSWORD")
    if password:
        try:
            user_data = await api.pass_login(password=password)
            print("Password login succeeded.", file=sys.stderr)
        except RoborockException as err:
            print(f"Password login unavailable ({err}); falling back to email code.", file=sys.stderr)

    if user_data is None:
        await api.request_code()
        print(f"Roborock sent a confirmation code to {username}.", file=sys.stderr)
        code = code_reader("Enter the code from the email: ").strip()
        user_data = await api.code_login(code)

    path = save_user_data(user_data)
    print(f"Login OK — session cached at {path}", file=sys.stderr)
    return 0


def main() -> None:
    sys.exit(asyncio.run(login()))


if __name__ == "__main__":
    main()
