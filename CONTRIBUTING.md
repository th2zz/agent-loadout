# Contributing to `agent-loadout`

Thank you for helping maintain `agent-loadout`.

## Design Principles

1. **Zero external runtime dependencies**: Keep `src/agent_loadout/` strictly on the Python 3.11+ standard library.
2. **Decoupled data vs. engine**: Never embed personal paths, usernames, private repo names, or organization-specific hook script names inside `src/agent_loadout/`.
3. **Fail-safe mutations**: Support `--dry-run`, `--diff`, and pre-write backups on file writes; never delete unrecognized skill directories.
4. **End-state documentation**: Keep docstrings and docs aligned with the implemented behavior.

## Local Development Setup

```bash
git clone https://github.com/<owner>/agent-loadout.git
cd agent-loadout
uv tool install --editable .
```

Run the full test suite and quality checks:

```bash
python3 -m compileall -q src tests
python3 -m unittest discover -s tests -v
prek run --all-files
```

## Adding a New Harness Adapter

1. Register the harness metadata in `src/agent_loadout/harnesses.py` (`HARNESS_REGISTRY`).
2. Add its schema properties in `src/agent_loadout/schemas/manifest.schema.json`.
3. Implement MCP sync + parity checks in `src/agent_loadout/mcp.py` (and discovery in `src/agent_loadout/discover.py`).
4. If the harness supports pre-command hooks, add payload formatting and config sync in `src/agent_loadout/hooks.py`.
5. Add unit tests in `tests/test_mcp.py`, `tests/test_hooks.py`, and `tests/test_discover.py`, and update `README.md` + `docs/manifest-reference.md`.

## Pull Request Checklist

- [ ] `python3 -m unittest discover -s tests -v` passes (including `test_oss_hygiene.py`).
- [ ] `prek run --all-files` passes.
- [ ] New manifest fields are reflected in `src/agent_loadout/schemas/manifest.schema.json` and `docs/manifest-reference.md`.
- [ ] Zero secrets, personal paths, or hardcoded external hook filenames appear in `src/`.
