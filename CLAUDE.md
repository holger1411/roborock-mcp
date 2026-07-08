# roborock-mcp

Unofficial Python stdio MCP server for Roborock vacuums (V1 protocol),
wrapping python-roborock 5.x's `roborock.devices` layer (DeviceManager +
traits). Five tools: get_status, clean, get_rooms, get_history,
get_maintenance.

## Layout

- `src/roborock_mcp/server.py` — FastMCP server + tools (errors returned as `{"error": ...}`, never raised)
- `src/roborock_mcp/connection.py` — lazy singleton over DeviceManager; snapshot TTL cache; device selection
- `src/roborock_mcp/formatting.py` — pure formatters + room-name resolution (no I/O; unit-test target)
- `src/roborock_mcp/auth.py` / `login.py` — UserData disk cache; interactive 2FA email-code login helper
- `scripts/smoke_test.py` — live read-only check (never in CI)

## Commands

- Tests (offline, synthetic fakes): `.venv/bin/python -m pytest tests`
- Live smoke test: `PYTHONPATH=src .venv/bin/python scripts/smoke_test.py`
- Run server: `PYTHONPATH=src .venv/bin/python -m roborock_mcp`

## Constraints

- **stdout is the MCP transport** — never print to stdout in server code; logging goes to stderr.
- **No editable installs** (`pip install -e .` is unstable on Python 3.14); tests rely on `pythonpath = ["src", "."]` in pyproject.
- `python-roborock` is pinned `>=5.28,<6`: 5.x removed the old `version_1_apis` module once already; verify trait APIs before bumping.
- `DeviceManager.get_devices()` and `.close()` are **async** (coroutines) — a sync-looking call site is a bug the offline fakes won't catch; confirm changes against the live smoke test.
- Roborock enforces 2FA: the server never logs in by itself; it only reads the cache written by `python -m roborock_mcp.login`. Login/code requests are rate-limited — never add automatic login retries.
- The `userdata.json` cache contains session tokens: treat as a secret, never log it, never commit it or any real account data (device ids, room names) into the repo or tests.
- All in-code text is English. Keep docs generic (any V1 Roborock user), not tied to one person or model.
