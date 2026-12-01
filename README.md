# agent-loadout

Declarative multi-harness config sync, `doctor`, skill-pack manager, and runtime hook guard for AI coding agents.

`agent-loadout` separates the portable CLI engine from your machine- or team-specific config repository (`manifest.json`, skills, packs, instructions, rules).

## Why `agent-loadout`?

When using multiple coding agents side-by-side, configurations drift quickly:

- Skills get duplicated or leave broken symlinks across tool directories.
- MCP servers are configured in one client but missing in another.
- `AGENTS.md` / `CLAUDE.md` rules diverge or bloat past context budgets.
- Autonomous agents run without shared safety hooks or consistent output filtering.

`agent-loadout` gives you one declarative `manifest.json`, safe preview/diff/backup workflows, a `doctor` audit command, and unified runtime hooks using **Python 3.11+ standard library only** (zero runtime dependencies).

## Supported Harnesses

| Harness | MCP Target | Hooks Target | Pre-Command Hook |
| --- | --- | --- | --- |
| **Codex CLI** | `~/.codex/config.toml` | `~/.codex/hooks.json` | Yes (`Bash`) |
| **Claude Code** | `~/.claude.json` | `~/.claude/settings.json` | Yes (`Bash`) |
| **Claude Workspace** | `${WORKSPACE}/.mcp.json` | `${WORKSPACE}/.claude/settings.json` | Workspace hook resolver |
| **Antigravity / Gemini** | `~/.gemini/config/mcp_config.json` | `~/.gemini/config/hooks.json` | Yes (`run_command`) |
| **Cursor** | `~/.cursor/mcp.json` | `~/.cursor/hooks.json` | Yes (`Shell`) |
| **OpenCode** | `~/.config/opencode/opencode.json` | — | — |
| **Gemini CLI** | `~/.gemini/settings.json` | — | — |

## Installation

```bash
uv tool install --editable /path/to/agent-loadout
```

Or install with `pip`:

```bash
pip install /path/to/agent-loadout
```

Requires Python 3.11+. Verify installation:

```bash
agent-loadout --version
python3 -m agent_loadout --version
```

## Quickstart

```bash
# 1. Scaffold a config repository (or auto-discover existing harnesses/MCPs from $HOME)
agent-loadout init ~/agent-loadout-config --from-machine

# 2. Preview pending diffs without modifying any files
agent-loadout --config ~/agent-loadout-config diff

# 3. Sync instructions, active skills, MCP servers, hooks, and rules (snapshots backups first)
agent-loadout --config ~/agent-loadout-config sync

# 4. Audit parity, symlinks, AGENTS.md policy, frontmatter token budget, binaries, and secrets
agent-loadout --config ~/agent-loadout-config doctor
agent-loadout --config ~/agent-loadout-config doctor --json
```

## CLI Reference

- `agent-loadout init <dir> [--from-machine]`: Create a starter config repository. With `--from-machine`, inspects `$HOME` for installed harnesses, MCP servers (redacting secret env values into `env_vars` names), and skill directories.
- `agent-loadout [--config <dir>] diff [--packs <csv>]`: Show unified diffs for pending config file writes without modifying disk.
- `agent-loadout [--config <dir>] sync [--packs <csv>] [--dry-run] [--diff] [--no-backup]`: Sync instructions, skills, MCP servers, hooks, and rules. Existing files are backed up under `~/.local/state/agent-loadout/backups/<timestamp>/` before modification unless `--no-backup` is passed.
- `agent-loadout [--config <dir>] doctor [--json]`: Validate manifest schema, `AGENTS.md` rules, symlink integrity, cross-harness skill parity, skill frontmatter token usage, MCP parity, zero leaked secrets, required `PATH` binaries, and hook configs.
- `agent-loadout [--config <dir>] pack {list|enable|disable} [<name>] [--target <dir>]`: List or toggle optional domain skill packs globally or inside a single repository's `.agents/skills/`.
- `agent-loadout hook pre-command --harness {antigravity|codex|claude|cursor} [--policy <json>]`: Guard destructive Git commands and transparently rewrite eligible single commands via `rtk rewrite`.
- `agent-loadout hook resolve-claude --root <dir> --fallback <dir> <script>`: Walk upward from `$PWD` to `<dir>` for `.claude/hooks/<script>`, falling back to `<fallback>/<script>` and failing closed (exit `2`) if missing.

## Documentation

- [Manifest Reference](docs/manifest-reference.md) and [JSON Schema](src/agent_loadout/schemas/manifest.schema.json)
- [Architecture & Adapter Contract](docs/architecture.md)
- [Security & Secret Hygiene](SECURITY.md)
- [Contributing Guide](CONTRIBUTING.md)
- [Changelog](CHANGELOG.md)
