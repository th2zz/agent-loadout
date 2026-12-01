# Architecture

`agent-loadout` is a zero-dependency Python 3.11+ package structured around a declarative manifest and per-concern modules under `src/agent_loadout/`.

## Module Layout

| Module | Responsibility |
| --- | --- |
| `cli.py` | Argument parsing and command dispatch (`init`, `sync`, `diff`, `doctor`, `pack`, `hook`). |
| `harnesses.py` | Declarative `HarnessSpec` metadata registry for supported coding-agent harnesses. |
| `manifest.py` | Manifest discovery, schema validation, variable expansion, `BackupManager`, unified diffs, atomic writes, and symlink helpers. |
| `instructions.py` | Instruction and rule symlink syncing plus `AGENTS.md` policy checks (word budget, sequential headings, immutable sections). |
| `skills.py` | Core + external + pack resolution, safe symlink syncing, frontmatter token estimation, and cross-harness parity checks. |
| `mcp.py` | Harness-specific MCP config generation/merging (JSON + Codex TOML) and parity/secret-leak checks. |
| `hooks.py` | Runtime `pre-command` guard (blocked commands + `rtk rewrite`), `resolve-claude` walker, and hook config syncing. |
| `discover.py` | Read-only `$HOME` probe for `init --from-machine` with secret env var redaction. |
| `doctor.py` | Aggregates all subsystem checks and formats human or `--json` reports. |

## Adapter Contract

Each harness in `HARNESS_REGISTRY` declares:

- `default_mcp_path` and `mcp_format` (`codex_toml`, `claude_json`, `opencode_json`, or `mcp_servers_json`)
- `supports_http_mcp` (whether remote `url` MCP entries are emitted)
- `default_hooks_path` and `supports_pre_command_hook`

Codex TOML syncing strips only `[mcp_servers]` and `[mcp_servers.*]` tables, preserving all non-MCP settings and comments, and validates the generated TOML with `tomllib.loads()` before writing to disk.

## Runtime Hook Protocol

### `agent-loadout hook pre-command --harness <name>`

Reads the harness JSON payload from `stdin` and emits the harness-native JSON decision to `stdout`:

1. **Blocked command check**: Normalizes leading `git` flags (`-C`, `--git-dir`, `--work-tree`, `-c`) and inspects compound segments (`&&`, `||`, `;`, `|`) against destructive Git defaults and optional `--policy` overrides.
   - Antigravity: `{"decision": "force_ask", "reason": "..."}`
   - Cursor: `{"permission": "deny", "user_message": "...", "agent_message": "..."}`
   - Codex / Claude: `{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "..."}}`
2. **Transparent `rtk rewrite`**: Skips `rtk` commands, compound shells, raw diffs, and machine-readable flags (`--json`, `--porcelain`, `-z`, `--null`). On eligible single commands, invokes `rtk rewrite <cmd>` and emits the rewritten command using the harness's input-overwrite schema.

### `agent-loadout hook resolve-claude --root <dir> --fallback <dir> <script>`

Walks upward from `$PWD` to `<dir>` checking `.claude/hooks/<script>`, falls back to `<fallback>/<script>`, executes the script via `sys.executable`, and exits with code `2` if missing.
