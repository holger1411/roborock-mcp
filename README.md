# roborock-mcp

Unofficial [MCP](https://modelcontextprotocol.io) server for Roborock robot
vacuums. Ask Claude about your vacuum's status, send it to clean specific
rooms, check cleaning history and consumable wear — from Claude Desktop or
Claude Code.

> Not affiliated with or endorsed by Roborock. Built on the community
> [python-roborock](https://python-roborock.readthedocs.io/) library.

## Supported devices

Roborock vacuums speaking the V1 protocol — the vast majority of S-, Q- and
QV-series models. Tested on a Roborock QV 35A. Non-vacuum devices (Dyad, Zeo)
are not supported.

## Tools

| Tool | Purpose |
|---|---|
| `roborock_get_status` | State, battery, active job, dock state, errors |
| `roborock_clean` | start / stop / pause / resume / dock / clean specific rooms |
| `roborock_get_rooms` | Mapped rooms (ids + names) |
| `roborock_get_history` | Lifetime stats + recent cleanings |
| `roborock_get_maintenance` | Consumable wear and what is due next |
| `roborock_get_maps` | Stored maps (floors) and which one is active |
| `roborock_get_map` | Vector floor plan of the active map: room polygons + walls |

## Floor plan

`roborock_get_map` turns the vacuum's occupancy grid into vectors instead of a
picture. It writes `floorplan-map<n>.json` (plus the rendered `map-map<n>.png`)
into `~/.config/roborock-mcp/maps/` and returns a summary with room names,
areas and the file path:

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

```bash
git clone https://github.com/<you>/roborock-mcp && cd roborock-mcp
python3 -m venv .venv
.venv/bin/pip install .
```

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

## Notes

- **Local network first:** commands go over LAN when the vacuum is reachable
  locally, falling back to Roborock's cloud (MQTT) automatically — handled by
  python-roborock's device manager.
- Read tools are safe; `roborock_clean` physically moves the robot.
- Verify your setup end-to-end (read-only):
  `PYTHONPATH=src .venv/bin/python scripts/smoke_test.py`
- Multiple vacuums on one account: pass `device_name` to any tool.

## Development

```bash
.venv/bin/pip install ".[dev]"
.venv/bin/python -m pytest tests
```

Tests run fully offline against synthetic fakes; the smoke test script is the
only thing that talks to the real account.

## License

[MIT](LICENSE)
