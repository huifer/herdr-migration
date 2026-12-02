# herdr-migrate

<p align="center"><img src="docs/og.png" alt="herdr-migrate — keep your agents' conversations while moving to the desktop app" width="720"></p>

Migrate your **Herdr TUI** sessions to the **Herdr desktop app** — spaces, tabs, panes, and (most importantly) your agents' conversations.

**English** | [简体中文](README.zh-CN.md)

## Why this exists

Herdr's TUI and its desktop app are **two separate runtimes**. The TUI runs its own server; the desktop app runs terminals in `herdr-core` (`hc`). There is no official import — agents started in the TUI never appear in the app.

But the valuable part — **the agents' conversation history — was never Herdr's to lose.** Each agent keeps its own session files on disk:

- **pi** → `~/.pi/agent/sessions/<cwd-slug>/*.jsonl`
- **Claude Code** → `~/.claude/projects/<cwd-slug>/*.jsonl`

So the layout can be rebuilt and every agent can resume exactly where it left off.

## What it does

| Herdr TUI | Desktop app | How |
|---|---|---|
| workspace | space | `herdr-app do space.new --name --folder` |
| tab | tab | `herdr-app do tab.new --name --space --folder` |
| pane (extra) | pane split | `herdr-app do pane.split --direction --pane` |
| pi agent | pi, same conversation | `pi --session <jsonl path from the snapshot>` |
| Claude agent | Claude, same conversation | `claude --continue` |
| plain shell | shell in same folder | (no argv) |

## Requirements

- macOS or Linux with [Herdr](https://herdr.dev) installed:
  - the **TUI** (`herdr`) with a running server, and
  - the **desktop app** (`herdr-app`, which brings `herdr-core`)
- Python 3.10+

## Quick start

```bash
# 1. See what's in your TUI (also flags what's already in the app)
python3 migrate.py --list

# 2. Preview the plan for one project — changes nothing
python3 migrate.py --only my-project

# 3. Happy? Run it for real
python3 migrate.py --apply --only my-project

# Or migrate everything at once
python3 migrate.py --apply
```

Dry-run is the default. `--apply` asks for confirmation when run interactively (skip with `--yes`).

## How it works

1. **Capture** — runs `herdr api snapshot` and caches the result at `~/.config/herdr-migration/tui-snapshot.json` (never inside the repo; reuse a file with `--snapshot`).
2. **Rebuild** — creates `space.new` → `tab.new` → `pane.split` in the desktop app, preserving tab names, per-pane working directories and split directions.
3. **Resume** — relaunches each agent with its own conversation:
   - pi: `pi --session <jsonl path recorded in the snapshot>`
   - Claude: `claude --continue` (most recent session for that folder)
4. The first tab of each space is created via `space.new --tab`, so no leftover default tab.

## Options

| Flag | Meaning |
|---|---|
| `--list` | list workspaces in the snapshot and exit |
| `--only SUBSTR` | only workspaces whose label contains SUBSTR |
| `--exact` | make `--only` an exact match (avoids `aff` matching `aff JSON-LD prep`) |
| `--apply` | actually create things (default: dry-run) |
| `--yes` | skip the `--apply` confirmation |
| `--snapshot PATH` | reuse a snapshot file instead of capturing |
| `--lang en\|zh` | output language (default follows `$LANG`) |

## Good to know

- **Agents that are `working`**: wait until they're idle/done before migrating their workspace.
- **One session file, one owner**: exit the agent in the TUI *before* migrating it, so the TUI and the app don't write to the same pi session jsonl at once.
- **Claude with several sessions in one folder**: `--continue` picks the most recent; use `claude --resume <id>` manually if you need a specific one.
- **Pixel-perfect layout isn't guaranteed** — split ratios are approximated; everything else (names, folders, directions) is preserved.
- The TUI keeps running as a fallback. Only after everything checks out should you `herdr session stop default`.

## Safety

The tool only *reads* the TUI (via its snapshot API) and only *creates* things in the desktop app. It never stops the TUI server, never kills processes, and never touches your agents' session files.

## License

[MIT](LICENSE)
