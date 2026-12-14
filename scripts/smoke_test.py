"""Read-only live smoke test. Requires ROBOROCK_EMAIL and a cached login
(`python -m roborock_mcp.login`). Never run in CI; talks to the real account.

Run: PYTHONPATH=src .venv/bin/python scripts/smoke_test.py
"""

import asyncio
import os
import sys
import tempfile

from roborock_mcp import server
from roborock_mcp.connection import Connection


async def main() -> int:
    os.environ["ROBOROCK_MAP_DIR"] = tempfile.mkdtemp(prefix="roborock-smoke-")
    checks = [
        ("status", server.roborock_get_status()),
        ("rooms", server.roborock_get_rooms()),
        ("history", server.roborock_get_history(limit=2)),
        ("maintenance", server.roborock_get_maintenance()),
        ("maps", server.roborock_get_maps()),
        ("map", server.roborock_get_map()),
    ]
    failed = False
    try:
        for name, coro in checks:
            try:
                result = await coro
            except Exception as err:  # noqa: BLE001 - report every failing tool, then exit non-zero
                failed = True
                print(f"[FAIL] {name}: {type(err).__name__}: {err}")
            else:
                # Key names only: the values are the account's data.
                print(f"[OK] {name}: {sorted(result)}")
    finally:
        await Connection.get().close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
