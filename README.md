# hermes-plugins

Small plugins for the [Hermes](https://github.com/NousResearch/hermes-agent) desktop app, built for a home-server setup where several Hermes profiles share a kanban board.

| Plugin | Where it shows up | What it does |
|---|---|---|
| [`team`](team/) | A strip of cards right under the chat composer | One card per Hermes profile, with its avatar, its state (working / waiting for you / queued / idle), the task it is on and the tool call it is running right now. Hover a card for details (including why a task is waiting for you), click to open the kanban board. New profiles appear automatically, and the strip scrolls horizontally. |
| [`quotas`](quotas/) | Right side of the status bar | Subscription quota **used** for Claude (Anthropic OAuth) and Gemini (Google Antigravity), for the 5-hour and 7-day windows. Green below 65 %, orange up to 85 %, red above. Hover for the time until each window resets and the usage you are on pace for at that time (shown once 10 % of the window has passed). |

Both plugins ship in French and English and follow the active app theme.

## Layout

Each folder is a unified Hermes package:

```
<plugin>/
├── plugin.yaml          # package metadata
├── __init__.py          # agent half (no tools, no-op)
├── dashboard/           # backend half, mounted at /api/plugins/<plugin>/
│   ├── manifest.json
│   └── plugin_api.py
└── desktop/
    └── plugin.js        # desktop half (UI)
```

## Install

On the machine running Hermes:

```bash
hermes plugins install https://github.com/sandeserveur/hermes-plugins/tree/main/team --enable
hermes plugins install https://github.com/sandeserveur/hermes-plugins/tree/main/quotas --enable
```

If you prefer a manual install, copy each folder to `$HERMES_HOME/plugins/<plugin>/` and add it to `plugins.enabled` in `config.yaml`.

The desktop half is picked up automatically when the desktop app runs on the same machine. When the app connects to a **remote** Hermes, copy `<plugin>/desktop/plugin.js` to the app's local `desktop-plugins/<plugin>/plugin.js` folder (for example `%LOCALAPPDATA%\hermes\desktop-plugins\` on Windows), then run **Reload desktop plugins** from the command palette.

## Configuration

**team**: copy `dashboard/roles.example.json` to `$HERMES_HOME/team_roles.json` to choose each profile's emoji, display name and order. The file lives outside the plugin folder, so reinstalling the plugin with `--force` keeps it. A legacy `dashboard/roles.json` is still read when `team_roles.json` does not exist. Profiles that are not listed fall back to their folder name. Tasks in review or scheduled count as queued.

**quotas**: needs the `hermes` CLI with an Anthropic OAuth login and the `agy` CLI (Antigravity) signed in. If one of them is missing, the bar shows only the other one. Results are cached for 2 minutes. When a source fails, its last value from the past 30 minutes stays on screen (unless that window has reset since) and the error is listed in the tooltip.

## Privacy

Both backends are read-only. `team` reads `kanban.db` and each profile's `state.db`. `quotas` runs `hermes usage` and `agy /usage`. Neither of them prints or stores a credential.

## Tests

```sh
python3 -m unittest discover -s tests -t .
node --test tests/*.test.mjs
```

The Python tests also run under `pytest` and do not need FastAPI.

## License

MIT
