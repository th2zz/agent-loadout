"""Multi-harness MCP configuration sync, TOML section merging, and doctor checks."""

from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path
from typing import Any

from .manifest import CheckResult, LoadedManifest, atomic_write_json, atomic_write_text, read_json_object

_TOML_HEADER_RE = re.compile(r"^\s*\[([^\[\]]+)\]\s*(?:#.*)?$")


def _server_enabled_for(spec: dict[str, Any], harness: str) -> bool:
    allowed = spec.get("harnesses")
    if not allowed:
        return True
    return harness in allowed


def _expand_args(manifest: LoadedManifest, args: list[str]) -> list[str]:
    return [manifest.expand_str(a) for a in args]


def _toml_format_value(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        return repr(val)
    if isinstance(val, str):
        escaped = val.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    if isinstance(val, list):
        items = ", ".join(_toml_format_value(x) for x in val)
        return f"[{items}]"
    raise TypeError(f"Unsupported TOML value type: {type(val)}")


def update_codex_mcp_toml(existing_text: str, servers: dict[str, str]) -> str:
    lines = existing_text.splitlines(keepends=True)
    kept: list[str] = []
    skipping = False
    for line in lines:
        header_match = _TOML_HEADER_RE.match(line)
        if header_match:
            table_name = header_match.group(1).strip()
            skipping = table_name == "mcp_servers" or table_name.startswith("mcp_servers.")
        if not skipping:
            kept.append(line)

    base = "".join(kept).rstrip()
    rendered_blocks = [servers[name].rstrip() for name in sorted(servers)]
    if rendered_blocks:
        body = (base + "\n\n" + "\n\n".join(rendered_blocks) + "\n") if base else ("\n\n".join(rendered_blocks) + "\n")
    else:
        body = base + "\n" if base else ""

    tomllib.loads(body)
    return body


def _render_codex_server_block(manifest: LoadedManifest, name: str, spec: dict[str, Any]) -> str:
    lines = [f"[mcp_servers.{name}]"]
    if "url" in spec:
        lines.append(f"url = {_toml_format_value(manifest.expand_str(spec['url']))}")
        if bearer := spec.get("bearer_token_env_var"):
            lines.append(f"bearer_token_env_var = {_toml_format_value(bearer)}")
    else:
        cmd = manifest.expand_str(spec["command"])
        args = _expand_args(manifest, spec.get("args", []))
        lines.append(f"command = {_toml_format_value(cmd)}")
        lines.append(f"args = {_toml_format_value(args)}")
        if env_vars := spec.get("env_vars"):
            lines.append(f"env_vars = {_toml_format_value(env_vars)}")
        if env := spec.get("env"):
            for k, v in sorted(env.items()):
                lines.append(f"env.{k} = {_toml_format_value(manifest.expand_str(str(v)))}")

    codex_extra = spec.get("codex", {})
    for k in sorted(codex_extra):
        lines.append(f"{k} = {_toml_format_value(codex_extra[k])}")

    return "\n".join(lines)


def _render_antigravity_mcp(manifest: LoadedManifest, mcp_specs: dict[str, Any]) -> dict[str, Any]:
    servers: dict[str, Any] = {}
    for name, spec in sorted(mcp_specs.items()):
        if not _server_enabled_for(spec, "antigravity"):
            continue
        if "url" in spec:
            servers[name] = {"url": manifest.expand_str(spec["url"])}
        else:
            entry: dict[str, Any] = {
                "command": manifest.expand_str(spec["command"]),
                "args": _expand_args(manifest, spec.get("args", [])),
            }
            if env := spec.get("env"):
                entry["env"] = {k: manifest.expand_str(str(v)) for k, v in sorted(env.items())}
            servers[name] = entry
    return {"mcpServers": servers}


def _render_claude_mcp(manifest: LoadedManifest, mcp_specs: dict[str, Any]) -> dict[str, Any]:
    servers: dict[str, Any] = {}
    for name, spec in sorted(mcp_specs.items()):
        if not _server_enabled_for(spec, "claude") or "url" in spec:
            continue
        env_map = {k: manifest.expand_str(str(v)) for k, v in sorted(spec.get("env", {}).items())}
        servers[name] = {
            "type": "stdio",
            "command": manifest.expand_str(spec["command"]),
            "args": _expand_args(manifest, spec.get("args", [])),
            "env": env_map,
        }
    return servers


def _render_opencode_mcp(manifest: LoadedManifest, mcp_specs: dict[str, Any]) -> dict[str, Any]:
    servers: dict[str, Any] = {}
    for name, spec in sorted(mcp_specs.items()):
        if not _server_enabled_for(spec, "opencode") or "url" in spec:
            continue
        entry: dict[str, Any] = {
            "type": "local",
            "command": [manifest.expand_str(spec["command"]), *_expand_args(manifest, spec.get("args", []))],
        }
        if env := spec.get("env"):
            entry["environment"] = {k: manifest.expand_str(str(v)) for k, v in sorted(env.items())}
        servers[name] = entry
    return servers


def sync_mcp(manifest: LoadedManifest, dry_run: bool = False) -> list[str]:
    actions: list[str] = []
    harnesses = manifest.data.get("harnesses", {})
    mcp_specs = manifest.data.get("mcp_servers", {})

    ag = harnesses.get("antigravity", {})
    if ag.get("enabled") and ag.get("mcp_config_json"):
        ag_path = manifest.expand_symlink_target(ag["mcp_config_json"])
        changed = atomic_write_json(ag_path, _render_antigravity_mcp(manifest, mcp_specs), dry_run=dry_run)
        actions.append(f"mcp(antigravity): {ag_path} ({'updated' if changed else 'unchanged'})")

    cl = harnesses.get("claude", {})
    if cl.get("enabled") and cl.get("config_json"):
        cl_path = manifest.expand_symlink_target(cl["config_json"])
        cl_data = read_json_object(cl_path)
        cl_data["mcpServers"] = _render_claude_mcp(manifest, mcp_specs)
        changed = atomic_write_json(cl_path, cl_data, dry_run=dry_run)
        actions.append(f"mcp(claude): {cl_path} ({'updated' if changed else 'unchanged'})")

    cw = harnesses.get("claude_workspace", {})
    if cw.get("enabled") and cw.get("mcp_json"):
        cw_path = manifest.expand_symlink_target(cw["mcp_json"])
        ws_names = cw.get("mcp_servers", [])
        ws_servers: dict[str, Any] = {}
        for name in ws_names:
            spec = mcp_specs[name]
            ws_servers[name] = {
                "command": manifest.expand_str(spec["command"]),
                "args": _expand_args(manifest, spec.get("args", [])),
            }
        changed = atomic_write_json(cw_path, {"mcpServers": ws_servers}, dry_run=dry_run)
        actions.append(f"mcp(claude_workspace): {cw_path} ({'updated' if changed else 'unchanged'})")

    oc = harnesses.get("opencode", {})
    if oc.get("enabled") and oc.get("config_json"):
        oc_path = manifest.expand_symlink_target(oc["config_json"])
        oc_data = read_json_object(oc_path)
        mcp_obj = oc_data.setdefault("mcp", {})
        if not isinstance(mcp_obj, dict):
            mcp_obj = {}
            oc_data["mcp"] = mcp_obj
        mcp_obj["servers"] = _render_opencode_mcp(manifest, mcp_specs)
        changed = atomic_write_json(oc_path, oc_data, dry_run=dry_run)
        actions.append(f"mcp(opencode): {oc_path} ({'updated' if changed else 'unchanged'})")

    cx = harnesses.get("codex", {})
    if cx.get("enabled") and cx.get("config_toml"):
        cx_path = manifest.expand_symlink_target(cx["config_toml"])
        existing_toml = cx_path.read_text(encoding="utf-8") if cx_path.is_file() else ""
        codex_blocks = {
            name: _render_codex_server_block(manifest, name, spec)
            for name, spec in sorted(mcp_specs.items())
            if _server_enabled_for(spec, "codex")
        }
        updated_toml = update_codex_mcp_toml(existing_toml, codex_blocks)
        changed = atomic_write_text(cx_path, updated_toml, dry_run=dry_run)
        actions.append(f"mcp(codex): {cx_path} ({'updated' if changed else 'unchanged'})")

    return actions


def check_mcp(manifest: LoadedManifest) -> list[CheckResult]:
    results: list[CheckResult] = []
    harnesses = manifest.data.get("harnesses", {})
    mcp_specs = manifest.data.get("mcp_servers", {})
    synced_files: list[Path] = []

    ag = harnesses.get("antigravity", {})
    if ag.get("enabled") and ag.get("mcp_config_json"):
        ag_path = manifest.expand_symlink_target(ag["mcp_config_json"])
        synced_files.append(ag_path)
        expected = _render_antigravity_mcp(manifest, mcp_specs).get("mcpServers", {})
        actual = read_json_object(ag_path).get("mcpServers", {}) if ag_path.is_file() else {}
        ok = actual == expected
        results.append(CheckResult("mcp_parity:antigravity", ok, f"{len(actual)}/{len(expected)} servers match"))

    cl = harnesses.get("claude", {})
    if cl.get("enabled") and cl.get("config_json"):
        cl_path = manifest.expand_symlink_target(cl["config_json"])
        synced_files.append(cl_path)
        expected = _render_claude_mcp(manifest, mcp_specs)
        actual = read_json_object(cl_path).get("mcpServers", {}) if cl_path.is_file() else {}
        ok = actual == expected
        results.append(CheckResult("mcp_parity:claude", ok, f"{len(actual)}/{len(expected)} servers match"))

    cw = harnesses.get("claude_workspace", {})
    if cw.get("enabled") and cw.get("mcp_json"):
        cw_path = manifest.expand_symlink_target(cw["mcp_json"])
        synced_files.append(cw_path)
        expected_names = set(cw.get("mcp_servers", []))
        actual_keys = set(read_json_object(cw_path).get("mcpServers", {}).keys()) if cw_path.is_file() else set()
        ok = expected_names.issubset(actual_keys)
        results.append(CheckResult("mcp_parity:claude_workspace", ok, f"keys={sorted(actual_keys)}"))

    oc = harnesses.get("opencode", {})
    if oc.get("enabled") and oc.get("config_json"):
        oc_path = manifest.expand_symlink_target(oc["config_json"])
        synced_files.append(oc_path)
        expected = _render_opencode_mcp(manifest, mcp_specs)
        actual = read_json_object(oc_path).get("mcp", {}).get("servers", {}) if oc_path.is_file() else {}
        ok = actual == expected
        results.append(CheckResult("mcp_parity:opencode", ok, f"{len(actual)}/{len(expected)} servers match"))

    cx = harnesses.get("codex", {})
    if cx.get("enabled") and cx.get("config_toml"):
        cx_path = manifest.expand_symlink_target(cx["config_toml"])
        synced_files.append(cx_path)
        if not cx_path.is_file():
            results.append(CheckResult("mcp_parity:codex", False, f"missing {cx_path}"))
        else:
            parsed = tomllib.loads(cx_path.read_text(encoding="utf-8"))
            actual_mcp = parsed.get("mcp_servers", {})
            expected_names = {n for n, s in mcp_specs.items() if _server_enabled_for(s, "codex")}
            ok = expected_names == set(actual_mcp.keys())
            for n in expected_names & set(actual_mcp.keys()):
                spec = mcp_specs[n]
                if "url" in spec:
                    if actual_mcp[n].get("url") != manifest.expand_str(spec["url"]):
                        ok = False
                else:
                    if actual_mcp[n].get("command") != manifest.expand_str(spec["command"]):
                        ok = False
                    if actual_mcp[n].get("args", []) != _expand_args(manifest, spec.get("args", [])):
                        ok = False
            results.append(CheckResult("mcp_parity:codex", ok, f"{len(actual_mcp)}/{len(expected_names)} servers match"))

    secret_vars = manifest.data.get("policy", {}).get("forbidden_secret_env_vars", [])
    leaks: list[str] = []
    for var_name in secret_vars:
        secret_val = os.environ.get(var_name, "")
        if len(secret_val) < 6:
            continue
        for fpath in synced_files:
            if fpath.is_file() and secret_val in fpath.read_text(encoding="utf-8", errors="ignore"):
                leaks.append(f"{var_name} in {fpath}")
    results.append(
        CheckResult(
            "secret_hygiene",
            len(leaks) == 0,
            "0 secret values found in synced configs" if not leaks else f"LEAKED: {leaks}",
        )
    )
    return results
