# Manifest Reference

`manifest.json` is validated on every `sync`, `diff`, `doctor`, and `pack` invocation against the rules encoded in [src/agent_loadout/schemas/manifest.schema.json](../src/agent_loadout/schemas/manifest.schema.json).

## Variable Expansion

Strings in paths, arguments, and static `env` maps expand:

- `~` (user home directory)
- `${CONFIG_DIR}` (resolved directory containing `manifest.json`)
- Any key defined under `vars` (e.g., `${WORKSPACE}`), overridable at runtime via `AGENT_LOADOUT_VAR_<NAME>`

## Top-Level Sections

### `schema_version` (required)

Must be `1`.

### `vars`

Key-value map of user variables expanded before paths and arguments are resolved.

### `instructions` and `rules`

Arrays of `{ "source": "...", "target": "..." }` entries symlinked during `sync` and verified by `doctor`.

### `skills`

- `core`: Directory names under `${CONFIG_DIR}/skills/`.
- `external`: Map of `<skill-name>: "<path>"` for skills hosted outside `${CONFIG_DIR}`.
- `packs`: Map of `<pack-name>: [<skill-names>]` pointing into `${CONFIG_DIR}/packs/<pack-name>/`.
- `targets`: List of harness skill directories to keep in parity.

### `harnesses`

Supported keys: `codex`, `claude`, `claude_workspace`, `antigravity`, `opencode`, `cursor`, `gemini_cli`.

Each harness accepts `"enabled": true | false` and optional path overrides matching its default config locations.

### `mcp_servers`

Map of `<server-name>` to either:

- **Stdio server**: `command`, `args`, optional `env`, optional `env_vars`, optional `harnesses`, optional `codex` extras (`omit_tools_from`, `startup_timeout_sec`, `tool_timeout_sec`).
- **HTTP server**: `url`, optional `bearer_token_env_var`, optional `harnesses`.

### `required_binaries`

List of executables verified on `PATH` by `doctor`.

### `policy`

- `agents_path`: Path to canonical `AGENTS.md`.
- `agents_max_words`: Maximum allowed word count (default `400`).
- `skills_max_tokens`: Optional maximum estimated frontmatter token budget across core skills.
- `immutable_sections`: Exact substrings that must remain verbatim in `agents_path`.
- `forbidden_secret_env_vars`: Environment variable names whose values must never appear in synced files.
- `pre_command_policy`: Optional JSON file path passed to `hook pre-command --policy` during `sync`.
