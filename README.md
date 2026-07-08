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
