# roborock-mcp

Unofficial [MCP](https://modelcontextprotocol.io) server for Roborock robot
vacuums. Ask Claude about your vacuum's status, send it to clean specific
rooms, check cleaning history and consumable wear — from Claude Desktop or
Claude Code.

> Not affiliated with or endorsed by Roborock. Built on the community
> [python-roborock](https://python-roborock.readthedocs.io/) library.
> Roborock's app agreement forbids access through third-party software;
> read [Terms of use](#terms-of-use-and-your-responsibility) before you use this.

## Supported devices

Roborock vacuums speaking the V1 protocol — the vast majority of S-, Q- and
QV-series models. Tested on a Roborock QV 35A. Non-vacuum devices (Dyad, Zeo)
are not supported.

## Tools

| Tool | Purpose | Default |
|---|---|---|
| `roborock_get_status` | State, battery, active job, dock state, errors | on |
| `roborock_get_rooms` | Mapped rooms (ids + names) | on |
| `roborock_get_history` | Lifetime stats + recent cleanings (at most 20) | on |
| `roborock_get_maintenance` | Consumable wear and what is due next | on |
| `roborock_get_maps` | Stored maps (floors) and which one is active | on |
| `roborock_get_map` | Vector floor plan of the active map: room polygons + walls; writes two files | on |
| `roborock_clean` | start / stop / pause / resume / dock / clean specific rooms | **off** |

The server is read-only until you switch control on. `roborock_clean` physically
moves the robot, so it is only offered when the server is started with
`ROBOROCK_ENABLE_CONTROL=1`. Failures are reported as MCP tool errors.

## Terms of use and your responsibility

Roborock offers no public API for this. The server talks to your vacuum and to
Roborock's cloud the way the app does, through the community library
python-roborock.

**Roborock's terms forbid this kind of access.** The
[Roborock App User Service Agreement](https://files.roborock.com/iot/doc/8765be2db5dd4b87bac8ba82ba1b6878.html)
(revision of 10 June 2025, read on 14 December 2026) says in section 4.2 that
you may not "access the software and related systems via unauthorized
third-party tools or services", and lists in section 6.1.7 "Using unauthorized
third-party software or tools to access Roborock's systems". Under section
6.2.1 Roborock may suspend or terminate your account. An earlier version of
the agreement also named making and publishing such tools.

If you use this server, you do so as the holder of your Roborock account and
on your own responsibility; a blocked account or any other consequence is
yours, not the authors'. This is a reading of the text, not legal advice. The
agreement shown in your app, for your country, is the one that binds you, and
other rules (for example consumer or data-access law) may apply as well.

## Floor plan

`roborock_get_map` turns the vacuum's occupancy grid into vectors instead of a
picture. It writes `floorplan-map<n>.json` (plus the rendered `map-map<n>.png`)
into `~/.config/roborock-mcp/maps/` (change the folder with `ROBOROCK_MAP_DIR`;
a tool call cannot choose it) and returns a summary with room names, areas and
the file path. The files are readable only by you: a floor plan describes your
home.

```json
{
  "map_name": "Ground floor",
  "total_area_m2": 80.72,
  "rooms": [{"segment_id": 1, "name": "Kitchen", "area_m2": 11.57, "outline_points": 60}],
  "geometry_file": "~/.config/roborock-mcp/maps/floorplan-map0.json"
}
```

The file holds each room as a closed polygon in metres (`outline_m`, plus
`holes_m` for enclosed obstacles), the traced wall outlines, and the charger and
robot positions. One map pixel is 5 cm, so outlines are exact to the grid — no
contour approximation.

Only the map currently active on the vacuum can be read; use
`roborock_get_maps` to see the other floors and switch in the Roborock app.

### 3D model

`scripts/blender_floorplan.py` builds a Blender scene from that JSON — coloured
floor slabs, walls standing on the room outlines, and a name/area label per
room:

```bash
/Applications/Blender.app/Contents/MacOS/Blender --background \
  --python scripts/blender_floorplan.py -- \
  ~/.config/roborock-mcp/maps/floorplan-map0.json --out build/
```

Writes `floorplan.blend`, `floorplan.glb` and two preview renders. Walls come
from the room outlines, not from the map's wall pixels — the vacuum marks every
obstacle it bumped into as "wall", so that layer is furniture rather than
architecture (`--obstacles` adds it anyway).

## Setup

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer.

```bash
git clone https://github.com/<you>/roborock-mcp && cd roborock-mcp
uv sync --locked --no-dev
```

`uv.lock` pins every dependency, so you install exactly the versions the tests
ran against.

Set your Roborock account email (the one used in the Roborock app):

```bash
export ROBOROCK_EMAIL=you@example.com
```

### One-time login (2FA)

Roborock requires an email confirmation code for new API clients:

```bash
PYTHONPATH=src .venv/bin/python -m roborock_mcp.login
```

Enter the code Roborock emails you. The session is cached at
`~/.config/roborock-mcp/userdata.json` (override with `ROBOROCK_CACHE_DIR`);
the server never logs in by itself after that. If `ROBOROCK_PASSWORD` is set,
a plain password login is attempted first and the code flow is only used as
fallback.

### Claude Code

Add to `.mcp.json` in your project (or `~/.claude.json`):

```json
{
  "mcpServers": {
    "roborock": {
      "command": "/path/to/roborock-mcp/.venv/bin/python",
      "args": ["-m", "roborock_mcp"],
      "env": {
        "ROBOROCK_EMAIL": "you@example.com",
        "PYTHONPATH": "/path/to/roborock-mcp/src"
      }
    }
  }
}
```

### Claude Desktop

Same block in `claude_desktop_config.json` (Settings → Developer → Edit
Config).

### Switching control on

Add `"ROBOROCK_ENABLE_CONTROL": "1"` to the `env` block and restart the client.
Without it the server has six read tools and cannot move the robot.

## Notes

- **Local network first:** commands go over LAN when the vacuum is reachable
  locally, falling back to Roborock's cloud (MQTT) automatically — handled by
  python-roborock's device manager.
- Read tools change nothing on the vacuum; `roborock_clean` physically moves
  the robot and is off by default. The server sends each command once and
  never repeats it on its own.
- Repeated reads within 30 seconds are answered from a snapshot, so a chat
  with several questions costs one round trip per kind of data.
- Verify your setup end-to-end (read-only):
  `PYTHONPATH=src .venv/bin/python scripts/smoke_test.py`
- Multiple vacuums on one account: pass `device_name` to any tool.

## Development

```bash
uv sync --locked
uv run ruff check
uv run pytest
```

Tests run fully offline against synthetic fakes; the smoke test script is the
only thing that talks to the real account.

## License

This project's own code is under the [MIT](LICENSE) license.

It depends on [python-roborock](https://github.com/Python-roborock/python-roborock),
which is licensed GPL-3.0-only. The library is not part of this repository; it
is installed from PyPI. If you distribute this server together with it (a
bundled app, a container image), the GPL's terms apply to that combination.
