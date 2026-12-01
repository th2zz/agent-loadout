# agent-loadout

Declarative multi-harness sync, `doctor`, skill-pack manager, and runtime hook guard for AI coding agents.

`agent-loadout` separates the portable CLI engine from your machine- or team-specific config repository (`manifest.json`, skills, packs, instructions, rules).

## Supported Harnesses

- **Codex CLI** (`~/.codex/config.toml`, `~/.codex/hooks.json`, `~/.codex/AGENTS.md`, `~/.codex/rules/default.rules`)
- **Claude Code** (`~/.claude.json`, `~/.claude/settings.json`, workspace `.mcp.json`, workspace `.claude/settings.json`, workspace `CLAUDE.md`)
- **Antigravity / Gemini** (`~/.gemini/config/mcp_config.json`, `~/.gemini/config/hooks.json`)
- **OpenCode** (`~/.config/opencode/opencode.json`)

## Installation

```bash
uv tool install --editable /path/to/agent-loadout
```

Or with standard `pip`:

```bash
pip install -e /path/to/agent-loadout
```

Requires Python 3.11+ and uses only the Python standard library.

## CLI Reference

```bash
# Scaffold a clean starter config repository
agent-loadout init ~/agent-loadout-config

# Preview changes without modifying target files
agent-loadout --config ~/agent-loadout-config sync --dry-run

# Sync instructions, active skills, MCP servers, hooks, and rules
agent-loadout --config ~/agent-loadout-config sync

# Sync with an optional domain skill pack enabled
agent-loadout --config ~/agent-loadout-config sync --packs android

# Verify parity, symlink health, AGENTS.md policy, binary availability, and secret hygiene
agent-loadout --config ~/agent-loadout-config doctor

# Manage optional skill packs globally or for a single project
agent-loadout --config ~/agent-loadout-config pack list
agent-loadout --config ~/agent-loadout-config pack enable android --target /path/to/repo/.agents/skills
agent-loadout --config ~/agent-loadout-config pack disable android --target /path/to/repo/.agents/skills
```

## Runtime Hooks

`agent-loadout` provides two built-in hook entrypoints wired automatically during `sync`:

- `agent-loadout hook pre-command --harness {antigravity|codex|claude} [--policy <json>]`
  - Blocks or prompts on destructive Git commands (`git push --force`, `git reset --hard`, `git clean -f`, `git checkout .`, `git restore .`, `git branch -D`).
  - Transparently rewrites eligible single shell commands via `rtk rewrite`, while leaving compound shells, `rtk` commands, raw diffs, and machine-parsed (`--json`, `--porcelain`, `-z`) commands untouched.
- `agent-loadout hook resolve-claude --root <dir> --fallback <dir> <script.py>`
  - Resolves `.claude/hooks/<script.py>` by walking upward from the working directory to `<dir>`, falling back to `<fallback>/<script.py>`, and failing closed (exit `2`) if missing.

## `manifest.json` Schema

See [examples/starter-config/manifest.json](examples/starter-config/manifest.json) for a full template.

Key top-level sections:

- `vars`: Variable bindings expanded across paths (`~`, `${CONFIG_DIR}`, `${WORKSPACE}`, plus custom keys).
- `instructions`: List of `{ "source": "...", "target": "..." }` symlinks.
- `rules`: Optional list of `{ "source": "...", "target": "..." }` rule file symlinks.
- `skills`: `core` directory names under `skills/`, optional `external` skill paths, `packs` map (`<pack>: [skill_names]`), and `targets` list.
- `harnesses`: Per-harness enablement, file paths, and hook bindings (`codex`, `claude`, `antigravity`, `opencode`, `claude_workspace`).
- `mcp_servers`: Shared MCP server definitions (`command`, `args`, `url`, `env_vars`, `harnesses`, `codex` extras).
- `required_binaries`: Binaries verified via `PATH` during `doctor`.
- `policy`: `agents_max_words`, `agents_path`, `immutable_sections`, `forbidden_secret_env_vars`, `pre_command_policy`.

## Security & Secret Hygiene

- MCP server definitions pass secret variable **names** (`env_vars`) rather than values.
- `doctor` reads any environment variables named in `policy.forbidden_secret_env_vars` and fails if any secret value appears inside synced config files.
- `sync` never deletes unrecognized non-symlink skill directories; it replaces a real directory with a symlink only when a verified copy exists in the config repository.
