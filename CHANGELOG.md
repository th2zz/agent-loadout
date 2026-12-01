# Changelog

All notable changes to `agent-loadout` are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-01

### Added

- Declarative `manifest.json` loader with variable expansion (`~`, `${CONFIG_DIR}`, `${WORKSPACE}`, `AGENT_LOADOUT_VAR_*`) and bundled JSON Schema (`src/agent_loadout/schemas/manifest.schema.json`).
- Extensible harness registry (`codex`, `claude`, `claude_workspace`, `antigravity`, `opencode`, `cursor`, `gemini_cli`).
- `sync`, `diff`, `doctor` (including `--json`), `pack` (`list`, `enable`, `disable`), and `init` (including `--from-machine`) CLI commands.
- Automatic timestamped pre-write backups (`BackupManager`) and unified diff previews (`sync --diff`, `diff`).
- Skill frontmatter token estimator and optional `policy.skills_max_tokens` enforcement in `doctor`.
- Runtime hooks (`hook pre-command` and `hook resolve-claude`) supporting Antigravity, Codex, Claude, and Cursor.
- GitHub Actions CI matrix across Linux and macOS for Python 3.11, 3.12, and 3.13.
