"""Runtime hooks (pre-command guard, workspace hook resolver) and hook config sync."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from .manifest import BackupManager, CheckResult, LoadedManifest, atomic_write_json, read_json_object

DEFAULT_DESTRUCTIVE_GIT = [
    "git push --force",
    "git push -f",
    "git push --force-with-lease",
    "git reset --hard",
    "git clean -f",
    "git clean -fd",
    "git clean -fx",
    "git checkout .",
    "git checkout -- .",
    "git restore .",
    "git branch -D",
]

_COMPOUND_SPLIT_RE = re.compile(r"\s*(?:&&|\|\||;|\|)\s*")
_SHELL_OPERATOR_TOKENS = ("&&", "||", ";", "|", ">", "<", "<<", "$(", "`", "\n")
_RAW_PASSTHROUGH_TOKENS = (
    "--json",
    "--porcelain",
    "--format=json",
    " --null",
    " -z",
)
_RAW_PREFIXES = (
    "rtk ",
    "rtk\t",
    "git diff",
    "git format-patch",
    "git apply",
    "cat ",
    "head ",
    "tail ",
    "sed ",
    "awk ",
    "python ",
    "python3 ",
    "node ",
)


def _normalize_git_segment(segment: str) -> str:
    try:
        parts = shlex.split(segment)
    except ValueError:
        return segment.strip()
    if not parts or parts[0] != "git":
        return segment.strip()
    idx = 1
    while idx < len(parts):
        tok = parts[idx]
        if tok in ("-C", "--git-dir", "--work-tree", "-c") and idx + 1 < len(parts):
            idx += 2
        elif tok.startswith(("--git-dir=", "--work-tree=", "-C")):
            idx += 1
        else:
            break
    if idx < len(parts):
        return "git " + " ".join(parts[idx:])
    return "git"


def find_blocked_command(
    command: str,
    destructive_git: list[str] | None = None,
    blocked_commands: list[str] | None = None,
) -> str | None:
    git_rules = destructive_git if destructive_git is not None else DEFAULT_DESTRUCTIVE_GIT
    extra_rules = blocked_commands or []
    segments = [s.strip() for s in _COMPOUND_SPLIT_RE.split(command) if s.strip()]
    for seg in segments:
        normalized = _normalize_git_segment(seg)
        for rule in git_rules:
            if normalized == rule or normalized.startswith(rule + " "):
                return rule
        for rule in extra_rules:
            if seg == rule or seg.startswith(rule + " "):
                return rule
    return None


def _should_skip_rtk(command: str) -> bool:
    stripped = command.strip()
    if not stripped:
        return True
    if any(tok in stripped for tok in _SHELL_OPERATOR_TOKENS):
        return True
    if any(stripped.startswith(prefix) for prefix in _RAW_PREFIXES):
        return True
    if any(tok in f" {stripped} " for tok in _RAW_PASSTHROUGH_TOKENS):
        return True
    return False


def try_rtk_rewrite(command: str) -> str | None:
    if os.environ.get("LOADOUT_DISABLE_RTK") == "1":
        return None
    if _should_skip_rtk(command):
        return None
    rtk_bin = shutil.which("rtk")
    if not rtk_bin:
        return None
    try:
        proc = subprocess.run(
            [rtk_bin, "rewrite", command],
            capture_output=True,
            text=True,
            timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode in (0, 3):
        rewritten = proc.stdout.strip()
        if rewritten and rewritten != command.strip():
            return rewritten
    return None


def _allow_payload(harness: str) -> dict[str, Any]:
    if harness == "antigravity":
        return {"decision": "allow"}
    if harness == "cursor":
        return {"permission": "allow"}
    return {}


def _block_payload(harness: str, reason: str) -> dict[str, Any]:
    if harness == "antigravity":
        return {"decision": "force_ask", "reason": reason}
    if harness == "cursor":
        return {"permission": "deny", "user_message": reason, "agent_message": reason}
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _rewrite_payload(harness: str, rewritten: str) -> dict[str, Any]:
    if harness == "antigravity":
        return {"decision": "allow", "overwrite": {"CommandLine": rewritten}}
    if harness == "cursor":
        return {"permission": "allow", "updated_input": {"command": rewritten}}
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "updatedInput": {"command": rewritten},
        }
    }


def evaluate_pre_command(
    harness: str,
    payload: dict[str, Any],
    destructive_patterns: list[str] | None = None,
    blocked_commands: list[str] | None = None,
    rtk_enabled: bool = True,
) -> dict[str, Any]:
    if harness == "antigravity":
        tool_call = payload.get("toolCall", {})
        if tool_call.get("name") != "run_command":
            return _allow_payload(harness)
        command = str(tool_call.get("args", {}).get("CommandLine", ""))
    elif harness == "cursor":
        command = str(payload.get("command") or payload.get("tool_input", {}).get("command", ""))
    else:
        command = str(payload.get("tool_input", {}).get("command", ""))

    matched = find_blocked_command(
        command,
        destructive_git=destructive_patterns,
        blocked_commands=blocked_commands,
    )
    if matched:
        return _block_payload(harness, f"Blocked command requires explicit approval: {matched}")

    if rtk_enabled:
        rewritten = try_rtk_rewrite(command)
        if rewritten:
            return _rewrite_payload(harness, rewritten)

    return _allow_payload(harness)


def run_pre_command_guard(harness: str, policy_path: Path | None = None) -> int:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
    except json.JSONDecodeError:
        payload = {}

    patterns: list[str] | None = None
    blocked_commands: list[str] | None = None
    rtk_enabled = True
    if policy_path and policy_path.is_file():
        try:
            policy_data = json.loads(policy_path.read_text(encoding="utf-8"))
            if isinstance(policy_data.get("destructive_git_commands"), list):
                patterns = [str(x) for x in policy_data["destructive_git_commands"]]
            if isinstance(policy_data.get("blocked_commands"), list):
                blocked_commands = [str(x) for x in policy_data["blocked_commands"]]
            if isinstance(policy_data.get("rtk_enabled"), bool):
                rtk_enabled = policy_data["rtk_enabled"]
        except (OSError, json.JSONDecodeError):
            pass

    result = evaluate_pre_command(
        harness,
        payload,
        destructive_patterns=patterns,
        blocked_commands=blocked_commands,
        rtk_enabled=rtk_enabled,
    )
    sys.stdout.write(json.dumps(result) + "\n")
    return 0


def resolve_claude_hook_script(
    root: Path, fallback_dir: Path, script_name: str, cwd: Path | None = None
) -> Path | None:
    current = (cwd or Path.cwd()).resolve()
    root_resolved = root.resolve()
    while True:
        candidate = current / ".claude" / "hooks" / script_name
        if candidate.is_file():
            return candidate
        if current == root_resolved or current.parent == current:
            break
        current = current.parent

    fb_candidate = fallback_dir.resolve() / script_name
    if fb_candidate.is_file():
        return fb_candidate
    return None


def run_resolve_claude_hook(root: Path, fallback_dir: Path, script_name: str) -> int:
    found = resolve_claude_hook_script(root, fallback_dir, script_name)
    if found is None:
        sys.stderr.write(
            f"agent-loadout resolve-claude error: missing hook script '{script_name}' under {root} or {fallback_dir}\n"
        )
        return 2
    proc = subprocess.run([sys.executable, str(found)], stdin=sys.stdin, stdout=sys.stdout, stderr=sys.stderr)
    return proc.returncode


def resolve_loadout_executable() -> str:
    found = shutil.which("agent-loadout")
    if found:
        return str(Path(found))
    return str(Path(sys.argv[0]).resolve())


def _is_loadout_pre_command(entry: dict[str, Any]) -> bool:
    if "hook pre-command" in str(entry.get("command", "")):
        return True
    for h in entry.get("hooks", []):
        cmd = str(h.get("command", ""))
        if "hook pre-command" in cmd or "pre-command-guard" in cmd:
            return True
    return False


def _format_status(changed: bool, dry_run: bool) -> str:
    if not changed:
        return "unchanged"
    return "would-update" if dry_run else "updated"


def sync_hooks(
    manifest: LoadedManifest,
    dry_run: bool = False,
    backup_manager: BackupManager | None = None,
) -> tuple[list[str], list[str]]:
    actions: list[str] = []
    diffs: list[str] = []
    harnesses = manifest.data.get("harnesses", {})
    exe = resolve_loadout_executable()
    policy_arg = ""
    if raw_pol := manifest.data.get("policy", {}).get("pre_command_policy"):
        policy_path = manifest.expand_path(raw_pol)
        policy_arg = f" --policy {shlex.quote(str(policy_path))}"

    ag = harnesses.get("antigravity", {})
    if ag.get("enabled") and ag.get("hooks_json") and ag.get("pre_command_hook"):
        ag_path = manifest.expand_symlink_target(ag["hooks_json"])
        ag_data = read_json_object(ag_path)
        ag_data["loadout-pre-command"] = {
            "PreToolUse": [
                {
                    "matcher": "run_command",
                    "hooks": [
                        {
                            "type": "command",
                            "command": f"{shlex.quote(exe)} hook pre-command --harness antigravity{policy_arg}",
                            "timeout": 5,
                        }
                    ],
                }
            ]
        }
        changed, diff_text = atomic_write_json(ag_path, ag_data, dry_run=dry_run, backup_manager=backup_manager)
        actions.append(f"hooks(antigravity): {ag_path} ({_format_status(changed, dry_run)})")
        if diff_text:
            diffs.append(diff_text)

    cx = harnesses.get("codex", {})
    if cx.get("enabled") and cx.get("hooks_json") and cx.get("pre_command_hook"):
        cx_path = manifest.expand_symlink_target(cx["hooks_json"])
        cx_data = read_json_object(cx_path)
        hooks_obj = cx_data.setdefault("hooks", {})
        pre_list = [e for e in hooks_obj.get("PreToolUse", []) if not _is_loadout_pre_command(e)]
        pre_list.append(
            {
                "matcher": "Bash",
                "hooks": [
                    {
                        "type": "command",
                        "command": f"{shlex.quote(exe)} hook pre-command --harness codex{policy_arg}",
                        "timeout": 5,
                    }
                ],
            }
        )
        hooks_obj["PreToolUse"] = pre_list
        changed, diff_text = atomic_write_json(cx_path, cx_data, dry_run=dry_run, backup_manager=backup_manager)
        actions.append(f"hooks(codex): {cx_path} ({_format_status(changed, dry_run)})")
        if diff_text:
            diffs.append(diff_text)

    cl = harnesses.get("claude", {})
    if cl.get("enabled") and cl.get("settings_json") and cl.get("pre_command_hook"):
        cl_path = manifest.expand_symlink_target(cl["settings_json"])
        cl_data = read_json_object(cl_path)
        hooks_obj = cl_data.setdefault("hooks", {})
        pre_list = [e for e in hooks_obj.get("PreToolUse", []) if not _is_loadout_pre_command(e)]
        pre_list.append(
            {
                "matcher": "Bash",
                "hooks": [
                    {
                        "type": "command",
                        "command": f"{shlex.quote(exe)} hook pre-command --harness claude{policy_arg}",
                        "timeout": 5,
                    }
                ],
            }
        )
        hooks_obj["PreToolUse"] = pre_list
        changed, diff_text = atomic_write_json(cl_path, cl_data, dry_run=dry_run, backup_manager=backup_manager)
        actions.append(f"hooks(claude): {cl_path} ({_format_status(changed, dry_run)})")
        if diff_text:
            diffs.append(diff_text)

    cu = harnesses.get("cursor", {})
    if cu.get("enabled") and cu.get("hooks_json") and cu.get("pre_command_hook"):
        cu_path = manifest.expand_symlink_target(cu["hooks_json"])
        cu_data = read_json_object(cu_path)
        cu_data.setdefault("version", 1)
        hooks_obj = cu_data.setdefault("hooks", {})
        pre_list = [e for e in hooks_obj.get("preToolUse", []) if not _is_loadout_pre_command(e)]
        pre_list.append(
            {
                "matcher": "Shell",
                "command": f"{shlex.quote(exe)} hook pre-command --harness cursor{policy_arg}",
                "timeout": 5,
            }
        )
        hooks_obj["preToolUse"] = pre_list
        changed, diff_text = atomic_write_json(cu_path, cu_data, dry_run=dry_run, backup_manager=backup_manager)
        actions.append(f"hooks(cursor): {cu_path} ({_format_status(changed, dry_run)})")
        if diff_text:
            diffs.append(diff_text)

    cw = harnesses.get("claude_workspace", {})
    if cw.get("enabled") and cw.get("settings_json"):
        cw_path = manifest.expand_symlink_target(cw["settings_json"])
        cw_data = read_json_object(cw_path)
        ws_root = manifest.expand_symlink_target(cw.get("root", "${WORKSPACE}"))
        fallback = manifest.expand_symlink_target(cw.get("hooks_fallback_dir", "${WORKSPACE}/.claude/hooks"))
        scripts_cfg = cw.get("hook_scripts", {})
        hooks_obj = cw_data.setdefault("hooks", {})
        for event_name, entries in scripts_cfg.items():
            new_entries: list[dict[str, Any]] = []
            for entry in entries:
                cmd = (
                    f"{shlex.quote(exe)} hook resolve-claude "
                    f"--root {shlex.quote(str(ws_root))} "
                    f"--fallback {shlex.quote(str(fallback))} "
                    f"{shlex.quote(entry['script'])}"
                )
                hook_obj = {"type": "command", "command": cmd, "timeout": int(entry.get("timeout", 5))}
                item: dict[str, Any] = {"hooks": [hook_obj]}
                if "matcher" in entry:
                    item["matcher"] = entry["matcher"]
                new_entries.append(item)
            hooks_obj[event_name] = new_entries
        changed, diff_text = atomic_write_json(cw_path, cw_data, dry_run=dry_run, backup_manager=backup_manager)
        actions.append(f"hooks(claude_workspace): {cw_path} ({_format_status(changed, dry_run)})")
        if diff_text:
            diffs.append(diff_text)

    return actions, diffs


def check_hooks(manifest: LoadedManifest) -> list[CheckResult]:
    results: list[CheckResult] = []
    harnesses = manifest.data.get("harnesses", {})

    for name, key, require_pre in (
        ("antigravity", "hooks_json", True),
        ("codex", "hooks_json", True),
        ("claude", "settings_json", True),
        ("cursor", "hooks_json", True),
        ("claude_workspace", "settings_json", False),
    ):
        cfg = harnesses.get(name, {})
        if not cfg.get("enabled") or not cfg.get(key):
            continue
        if require_pre and not cfg.get("pre_command_hook"):
            continue
        path = manifest.expand_symlink_target(cfg[key])
        if not path.is_file():
            results.append(CheckResult(f"hooks:{name}", False, f"missing {path}"))
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            results.append(CheckResult(f"hooks:{name}", False, f"invalid JSON in {path}: {exc}"))
            continue
        results.append(CheckResult(f"hooks:{name}", isinstance(data, dict), f"valid JSON: {path}"))

    cw = harnesses.get("claude_workspace", {})
    if cw.get("enabled") and cw.get("hook_scripts"):
        ws_root = manifest.expand_symlink_target(cw.get("root", "${WORKSPACE}"))
        fallback = manifest.expand_symlink_target(cw.get("hooks_fallback_dir", "${WORKSPACE}/.claude/hooks"))
        seen_scripts: list[str] = []
        for entries in cw["hook_scripts"].values():
            for entry in entries:
                sname = str(entry["script"])
                if sname not in seen_scripts:
                    seen_scripts.append(sname)
        for sname in seen_scripts:
            resolved = resolve_claude_hook_script(ws_root, fallback, sname, cwd=ws_root)
            results.append(
                CheckResult(
                    f"resolve_claude_hook:{sname}",
                    resolved is not None and resolved.is_file(),
                    f"-> {resolved}" if resolved else f"not found under {ws_root} or {fallback}",
                )
            )

    return results
