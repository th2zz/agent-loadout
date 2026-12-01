"""Auto-discovery of installed harnesses, MCP servers, and skill directories."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Any

from .manifest import read_json_object

_SECRET_KEY_RE = re.compile(r"(TOKEN|KEY|SECRET|PASSWORD|AUTH)", re.IGNORECASE)


def _sanitize_env(raw_env: Any) -> tuple[dict[str, str], list[str]]:
    if not isinstance(raw_env, dict):
        return {}, []
    clean_env: dict[str, str] = {}
    env_vars: list[str] = []
    for k, v in sorted(raw_env.items()):
        key = str(k)
        if _SECRET_KEY_RE.search(key):
            env_vars.append(key)
        else:
            clean_env[key] = str(v)
    return clean_env, env_vars


def _import_server(name: str, raw: dict[str, Any], target_mcp: dict[str, Any]) -> None:
    if name in target_mcp or not isinstance(raw, dict):
        return
    if "url" in raw:
        entry: dict[str, Any] = {"url": str(raw["url"])}
        if bearer := raw.get("bearer_token_env_var"):
            entry["bearer_token_env_var"] = str(bearer)
        target_mcp[name] = entry
        return
    if "command" in raw:
        cmd = raw["command"]
        if isinstance(cmd, list) and cmd:
            command = str(cmd[0])
            args = [str(x) for x in cmd[1:]]
        else:
            command = str(cmd)
            args = [str(x) for x in raw.get("args", [])]
        entry = {"command": command, "args": args}
        clean_env, env_vars = _sanitize_env(raw.get("env") or raw.get("environment"))
        if raw.get("env_vars"):
            for ev in raw["env_vars"]:
                if str(ev) not in env_vars:
                    env_vars.append(str(ev))
        if clean_env:
            entry["env"] = clean_env
        if env_vars:
            entry["env_vars"] = env_vars
        target_mcp[name] = entry


def discover_machine_manifest(home: Path | None = None, workspace: Path | None = None) -> dict[str, Any]:
    home_dir = (home or Path.home()).expanduser().resolve()
    ws_dir = (workspace or (home_dir / "workspace")).expanduser().resolve()

    mcp_servers: dict[str, Any] = {}
    harnesses: dict[str, Any] = {}

    codex_dir = home_dir / ".codex"
    codex_toml = codex_dir / "config.toml"
    codex_exists = codex_dir.is_dir() or codex_toml.is_file()
    harnesses["codex"] = {
        "enabled": codex_exists,
        "config_toml": "~/.codex/config.toml",
        "hooks_json": "~/.codex/hooks.json",
        "pre_command_hook": codex_exists,
    }
    if codex_toml.is_file():
        parsed = tomllib.loads(codex_toml.read_text(encoding="utf-8"))
        for sname, sspec in sorted(parsed.get("mcp_servers", {}).items()):
            _import_server(sname, sspec, mcp_servers)

    claude_json = home_dir / ".claude.json"
    claude_dir = home_dir / ".claude"
    claude_exists = claude_json.is_file() or claude_dir.is_dir()
    harnesses["claude"] = {
        "enabled": claude_exists,
        "config_json": "~/.claude.json",
        "settings_json": "~/.claude/settings.json",
        "pre_command_hook": claude_exists,
    }
    if claude_json.is_file():
        for sname, sspec in sorted(read_json_object(claude_json).get("mcpServers", {}).items()):
            _import_server(sname, sspec, mcp_servers)

    ag_dir = home_dir / ".gemini" / "config"
    ag_mcp = ag_dir / "mcp_config.json"
    ag_exists = ag_dir.is_dir() or ag_mcp.is_file()
    harnesses["antigravity"] = {
        "enabled": ag_exists,
        "mcp_config_json": "~/.gemini/config/mcp_config.json",
        "hooks_json": "~/.gemini/config/hooks.json",
        "pre_command_hook": ag_exists,
    }
    if ag_mcp.is_file():
        for sname, sspec in sorted(read_json_object(ag_mcp).get("mcpServers", {}).items()):
            _import_server(sname, sspec, mcp_servers)

    oc_json = home_dir / ".config" / "opencode" / "opencode.json"
    oc_exists = oc_json.is_file() or oc_json.parent.is_dir()
    harnesses["opencode"] = {
        "enabled": oc_exists,
        "config_json": "~/.config/opencode/opencode.json",
    }
    if oc_json.is_file():
        for sname, sspec in sorted(read_json_object(oc_json).get("mcp", {}).get("servers", {}).items()):
            _import_server(sname, sspec, mcp_servers)

    cursor_dir = home_dir / ".cursor"
    cursor_mcp = cursor_dir / "mcp.json"
    cursor_exists = cursor_dir.is_dir() or cursor_mcp.is_file()
    harnesses["cursor"] = {
        "enabled": cursor_exists,
        "mcp_json": "~/.cursor/mcp.json",
        "hooks_json": "~/.cursor/hooks.json",
        "pre_command_hook": cursor_exists,
    }
    if cursor_mcp.is_file():
        for sname, sspec in sorted(read_json_object(cursor_mcp).get("mcpServers", {}).items()):
            _import_server(sname, sspec, mcp_servers)

    gemini_settings = home_dir / ".gemini" / "settings.json"
    gemini_exists = gemini_settings.is_file()
    harnesses["gemini_cli"] = {
        "enabled": gemini_exists,
        "settings_json": "~/.gemini/settings.json",
    }
    if gemini_settings.is_file():
        for sname, sspec in sorted(read_json_object(gemini_settings).get("mcpServers", {}).items()):
            _import_server(sname, sspec, mcp_servers)

    skill_targets: list[str] = []
    candidate_targets = [
        ("${WORKSPACE}/.agents/skills", ws_dir / ".agents" / "skills"),
        ("~/.agents/skills", home_dir / ".agents" / "skills"),
        ("~/.codex/skills", home_dir / ".codex" / "skills"),
        ("~/.claude/skills", home_dir / ".claude" / "skills"),
        ("~/.gemini/config/skills", home_dir / ".gemini" / "config" / "skills"),
        ("~/.cursor/skills", home_dir / ".cursor" / "skills"),
    ]
    for label, path in candidate_targets:
        if path.is_dir():
            skill_targets.append(label)
    if not skill_targets:
        skill_targets = ["~/.agents/skills", "~/.codex/skills", "~/.claude/skills"]

    return {
        "schema_version": 1,
        "vars": {"WORKSPACE": str(ws_dir)},
        "instructions": [
            {"source": "${CONFIG_DIR}/instructions/AGENTS.md", "target": "${WORKSPACE}/AGENTS.md"},
            {"source": "${CONFIG_DIR}/instructions/CLAUDE.md", "target": "${WORKSPACE}/CLAUDE.md"},
        ],
        "rules": [],
        "skills": {
            "core": [],
            "external": {},
            "packs": {},
            "targets": skill_targets,
        },
        "harnesses": harnesses,
        "mcp_servers": mcp_servers,
        "required_binaries": ["agent-loadout", "python3"],
        "policy": {
            "agents_path": "${CONFIG_DIR}/instructions/AGENTS.md",
            "agents_max_words": 400,
            "immutable_sections": [],
            "forbidden_secret_env_vars": sorted(
                {ev for spec in mcp_servers.values() for ev in spec.get("env_vars", [])}
            ),
        },
    }
