# roborock-mcp

Unofficial Python stdio MCP server for Roborock vacuums (V1 protocol),
wrapping python-roborock 5.x's `roborock.devices` layer (DeviceManager +
traits). Seven tools: get_status, clean, get_rooms, get_history,
get_maintenance, get_maps, get_map.

## Layout

- `src/roborock_mcp/server.py` — FastMCP server + tools (errors returned as `{"error": ...}`, never raised)
- `src/roborock_mcp/connection.py` — lazy singleton over DeviceManager; snapshot TTL cache; device selection
- `src/roborock_mcp/formatting.py` — pure formatters + room-name resolution (no I/O; unit-test target)
- `src/roborock_mcp/mapgeom.py` — pure map-bytes → floor-plan geometry (grid decode, ring tracing)
- `src/roborock_mcp/auth.py` / `login.py` — UserData disk cache; interactive 2FA email-code login helper
- `scripts/smoke_test.py` — live read-only check (never in CI)
- `scripts/blender_floorplan.py` — builds a 3D scene from a floorplan JSON; runs inside Blender, not under pytest
- `tests/mapfixtures.py` — synthetic map bytes/grids shared by the tests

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
- `mapgeom.py` decodes the V1 image block itself rather than reusing
  `vacuum_map_parser_roborock`, which only exposes a rendered PNG plus room
  bounding boxes. The block format is documented in the module docstring;
  re-check it against `RoborockMapDataParser` when bumping python-roborock.
- `GET_MAP_V1` only ever returns the map currently active on the vacuum.
  Switching maps (`LOAD_MULTI_MAP`) moves the robot's world model, so the
  server lists maps but never switches them.
