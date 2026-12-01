"""CLI entrypoint for agent-loadout."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from . import __version__
from .discover import discover_machine_manifest
from .doctor import format_doctor_json, run_doctor
from .hooks import run_pre_command_guard, run_resolve_claude_hook, sync_hooks
from .instructions import sync_instructions
from .manifest import BackupManager, load_manifest, resolve_config_dir
from .mcp import sync_mcp
from .skills import list_packs, sync_skills, toggle_pack

_STARTER_MANIFEST = """{
  "schema_version": 1,
  "vars": {
    "WORKSPACE": "~/workspace"
  },
  "instructions": [
    {
      "source": "${CONFIG_DIR}/instructions/AGENTS.md",
      "target": "${WORKSPACE}/AGENTS.md"
    },
    {
      "source": "${CONFIG_DIR}/instructions/CLAUDE.md",
      "target": "${WORKSPACE}/CLAUDE.md"
    }
  ],
  "rules": [],
  "skills": {
    "core": [],
    "external": {},
    "packs": {},
    "targets": [
      "${WORKSPACE}/.agents/skills",
      "~/.agents/skills",
      "~/.codex/skills",
      "~/.claude/skills",
      "~/.gemini/config/skills"
    ]
  },
  "harnesses": {
    "codex": {
      "enabled": true,
      "config_toml": "~/.codex/config.toml",
      "hooks_json": "~/.codex/hooks.json",
      "pre_command_hook": true
    },
    "claude": {
      "enabled": true,
      "config_json": "~/.claude.json",
      "settings_json": "~/.claude/settings.json",
      "pre_command_hook": true
    },
    "antigravity": {
      "enabled": true,
      "mcp_config_json": "~/.gemini/config/mcp_config.json",
      "hooks_json": "~/.gemini/config/hooks.json",
      "pre_command_hook": true
    },
    "opencode": {
      "enabled": false,
      "config_json": "~/.config/opencode/opencode.json"
    }
  },
  "mcp_servers": {},
  "required_binaries": [
    "agent-loadout",
    "python3"
  ],
  "policy": {
    "agents_path": "${CONFIG_DIR}/instructions/AGENTS.md",
    "agents_max_words": 400,
    "immutable_sections": [],
    "forbidden_secret_env_vars": []
  }
}
"""

_STARTER_AGENTS = """# Guidelines

## 0. AGENTS.md maintenance

Do not edit this section.

1. Keep AGENTS.md under 400 words / ~500 tokens.
2. Have a clean separation of concerns between AGENTS.md and SKILLS. Use deterministic accurate trigger for skills with routing rule in AGENTS.md. Zero ambiguity and no prose anywhere.

## 1. Context hygiene

- Keep MCP operations bounded; keep workflow procedures in skills.
- Keep shell outputs compact and machine-parsed inputs unfiltered.
"""


def _cmd_init(target_dir: str, from_machine: bool = False) -> int:
    dest = Path(target_dir).expanduser().resolve()
    manifest_file = dest / "manifest.json"
    if manifest_file.exists():
        sys.stderr.write(f"Refusing to overwrite existing manifest: {manifest_file}\n")
        return 1

    examples_dir = Path(__file__).resolve().parents[2] / "examples" / "starter-config"
    if (examples_dir / "manifest.json").is_file() and not from_machine:
        shutil.copytree(examples_dir, dest, dirs_exist_ok=True)
    else:
        (dest / "instructions").mkdir(parents=True, exist_ok=True)
        (dest / "skills").mkdir(parents=True, exist_ok=True)
        if from_machine:
            discovered = discover_machine_manifest()
            manifest_file.write_text(json.dumps(discovered, indent=2) + "\n", encoding="utf-8")
        else:
            manifest_file.write_text(_STARTER_MANIFEST, encoding="utf-8")
        (dest / "instructions" / "AGENTS.md").write_text(_STARTER_AGENTS, encoding="utf-8")
        (dest / "instructions" / "CLAUDE.md").write_text("@AGENTS.md\n", encoding="utf-8")

    (dest / "skills").mkdir(parents=True, exist_ok=True)
    print(f"Initialized agent-loadout config repository at {dest}")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agent-loadout", description="Multi-harness agent config manager")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config", help="Path to config repository containing manifest.json")
    sub = parser.add_subparsers(dest="command", required=True)

    sync_p = sub.add_parser("sync", help="Sync instructions, skills, MCP servers, and hooks")
    sync_p.add_argument("--packs", default="", help="Comma-separated optional skill packs to enable")
    sync_p.add_argument("--dry-run", action="store_true", help="Preview actions without writing files")
    sync_p.add_argument("--diff", action="store_true", help="Print unified diffs for file changes")
    sync_p.add_argument("--no-backup", action="store_true", help="Skip pre-write backups during sync")

    diff_p = sub.add_parser("diff", help="Show pending unified diffs without modifying files")
    diff_p.add_argument("--packs", default="", help="Comma-separated optional skill packs to include")

    doc_p = sub.add_parser("doctor", help="Audit parity, symlinks, policy, binaries, and secrets")
    doc_p.add_argument("--json", action="store_true", help="Emit structured JSON report")

    pack_p = sub.add_parser("pack", help="List or toggle optional skill packs")
    pack_sub = pack_p.add_subparsers(dest="pack_action", required=True)
    pack_sub.add_parser("list", help="List available packs")
    for act in ("enable", "disable"):
        ap = pack_sub.add_parser(act, help=f"{act.capitalize()} a pack")
        ap.add_argument("name", help="Pack name")
        ap.add_argument("--target", help="Specific skill target directory")
        ap.add_argument("--dry-run", action="store_true", help="Preview changes")

    init_p = sub.add_parser("init", help="Scaffold a starter config repository")
    init_p.add_argument("dir", help="Target directory")
    init_p.add_argument("--from-machine", action="store_true", help="Auto-discover harnesses and MCPs from HOME")

    hook_p = sub.add_parser("hook", help="Runtime hook entrypoints")
    hook_sub = hook_p.add_subparsers(dest="hook_cmd", required=True)
    pre_p = hook_sub.add_parser("pre-command", help="Blocked command guard and transparent RTK rewrite")
    pre_p.add_argument("--harness", required=True, choices=["antigravity", "codex", "claude", "cursor"])
    pre_p.add_argument("--policy", help="Optional JSON policy override file")

    res_p = hook_sub.add_parser("resolve-claude", help="Resolve and run .claude/hooks/<script>")
    res_p.add_argument("--root", required=True, help="Workspace root boundary")
    res_p.add_argument("--fallback", required=True, help="Fallback hooks directory")
    res_p.add_argument("script", help="Hook script filename")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "init":
        return _cmd_init(args.dir, from_machine=args.from_machine)

    if args.command == "hook":
        if args.hook_cmd == "pre-command":
            policy_path = Path(args.policy).expanduser() if args.policy else None
            return run_pre_command_guard(args.harness, policy_path=policy_path)
        if args.hook_cmd == "resolve-claude":
            return run_resolve_claude_hook(
                Path(args.root).expanduser(),
                Path(args.fallback).expanduser(),
                args.script,
            )

    config_dir = resolve_config_dir(args.config)
    manifest = load_manifest(config_dir)

    if args.command in ("sync", "diff"):
        dry_run = True if args.command == "diff" else args.dry_run
        show_diff = True if args.command == "diff" else args.diff
        no_backup = True if dry_run else args.no_backup
        packs = [p.strip() for p in args.packs.split(",") if p.strip()]
        backup_mgr = BackupManager(enabled=not no_backup)

        actions: list[str] = []
        diffs: list[str] = []
        actions.extend(sync_instructions(manifest, dry_run=dry_run, backup_manager=backup_mgr))
        actions.extend(sync_skills(manifest, packs=packs, dry_run=dry_run))
        mcp_actions, mcp_diffs = sync_mcp(manifest, dry_run=dry_run, backup_manager=backup_mgr)
        hook_actions, hook_diffs = sync_hooks(manifest, dry_run=dry_run, backup_manager=backup_mgr)
        actions.extend(mcp_actions)
        actions.extend(hook_actions)
        diffs.extend(mcp_diffs)
        diffs.extend(hook_diffs)

        for line in actions:
            print(line)
        if show_diff and diffs:
            print("\n".join(diffs), end="" if diffs[-1].endswith("\n") else "\n")
        return 0

    if args.command == "doctor":
        results = run_doctor(manifest)
        if args.json:
            report = format_doctor_json(results)
            print(json.dumps(report, indent=2))
            return 0 if report["passed"] else 1
        failed = 0
        for res in results:
            tag = "PASS" if res.passed else "FAIL"
            if not res.passed:
                failed += 1
            print(f"[{tag}] {res.name}: {res.detail}")
        print(f"Summary: {len(results) - failed}/{len(results)} checks passed")
        return 0 if failed == 0 else 1

    if args.command == "pack":
        if args.pack_action == "list":
            for name, count in list_packs(manifest):
                print(f"{name}: {count} skills")
            return 0
        target = Path(args.target) if args.target else None
        actions = toggle_pack(
            manifest,
            args.name,
            enable=(args.pack_action == "enable"),
            target_dir=target,
            dry_run=args.dry_run,
        )
        for line in actions:
            print(line)
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
