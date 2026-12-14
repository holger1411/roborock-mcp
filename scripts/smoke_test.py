"""Read-only live smoke test. Requires ROBOROCK_EMAIL and a cached login
(`python -m roborock_mcp.login`). Never run in CI; talks to the real account.

Run: PYTHONPATH=src .venv/bin/python scripts/smoke_test.py
"""

import asyncio
import sys
import tempfile

from roborock_mcp import server
from roborock_mcp.connection import Connection


async def main() -> int:
    scratch = tempfile.mkdtemp(prefix="roborock-smoke-")
    checks = [
        ("status", server.roborock_get_status()),
        ("rooms", server.roborock_get_rooms()),
        ("history", server.roborock_get_history(limit=2)),
        ("maintenance", server.roborock_get_maintenance()),
        ("maps", server.roborock_get_maps()),
        ("map", server.roborock_get_map(output_dir=scratch)),
    ]
    failed = False
    try:
        for name, coro in checks:
            result = await coro
            # Tool failures are exactly {"error": ...}; a status payload may
            # legitimately contain an "error" field (device error code).
            ok = set(result.keys()) != {"error"}
            failed |= not ok
            print(f"[{'OK' if ok else 'FAIL'}] {name}: {result}")
    finally:
        await Connection.get().close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
