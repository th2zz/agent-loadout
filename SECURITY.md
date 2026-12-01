# Security Policy

## Secret-Handling Invariants

`agent-loadout` is designed so your config repository can live in Git without storing credentials:

1. **Reference env var names, not values**: Use `env_vars` (e.g., `["GITHUB_PERSONAL_ACCESS_TOKEN"]`) and `bearer_token_env_var` in `manifest.json`.
2. **Automatic secret redaction on discovery**: `agent-loadout init --from-machine` extracts env keys matching `TOKEN`, `KEY`, `SECRET`, `PASSWORD`, or `AUTH` into `env_vars` names and omits their values.
3. **Runtime leak detection**: `agent-loadout doctor` reads active values of variables listed in `policy.forbidden_secret_env_vars` and fails if any value appears in any synced config file.
4. **Safe symlink & backup behavior**:
   - `sync` backs up existing target files to `~/.local/state/agent-loadout/backups/<timestamp>/` before writing.
   - `sync` never deletes unrecognized non-symlink directories inside skill target folders.
   - `hook resolve-claude` fails closed (exit code `2`) if a configured hook script cannot be located.

## Reporting a Vulnerability

Please report security issues privately via GitHub Security Advisories or by contacting the repository maintainers directly before opening a public issue. Include reproduction steps and affected versions.
