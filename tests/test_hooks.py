import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_loadout.hooks import (
    check_hooks,
    evaluate_pre_command,
    find_blocked_command,
    resolve_claude_hook_script,
    run_pre_command_guard,
    run_resolve_claude_hook,
    sync_hooks,
)
from agent_loadout.manifest import load_manifest


class PreCommandGuardTests(unittest.TestCase):
    def test_destructive_git_and_policy_blocked_commands(self):
        self.assertEqual(find_blocked_command("git reset --hard HEAD~1"), "git reset --hard")
        self.assertEqual(find_blocked_command("git -C /tmp push --force origin main"), "git push --force")
        self.assertEqual(find_blocked_command("echo ok && git clean -fd"), "git clean -fd")
        self.assertEqual(find_blocked_command("git branch -D feature/x"), "git branch -D")
        self.assertEqual(find_blocked_command("rm -rf /tmp/x", blocked_commands=["rm -rf"]), "rm -rf")
        self.assertIsNone(find_blocked_command("git status"))
        self.assertIsNone(find_blocked_command("git commit -m 'msg'"))

    def test_harness_payload_shapes_for_blocks_including_cursor(self):
        ag = evaluate_pre_command(
            "antigravity",
            {"toolCall": {"name": "run_command", "args": {"CommandLine": "git reset --hard"}}},
        )
        self.assertEqual(ag["decision"], "force_ask")

        cx = evaluate_pre_command("codex", {"tool_input": {"command": "git push -f"}})
        self.assertEqual(cx["hookSpecificOutput"]["permissionDecision"], "deny")

        cl = evaluate_pre_command("claude", {"tool_input": {"command": "git checkout ."}})
        self.assertEqual(cl["hookSpecificOutput"]["permissionDecision"], "deny")

        cu = evaluate_pre_command("cursor", {"command": "git restore ."})
        self.assertEqual(cu["permission"], "deny")

    def test_non_run_command_antigravity_tool_allowed(self):
        ag = evaluate_pre_command(
            "antigravity",
            {"toolCall": {"name": "read_file", "args": {"Path": "/tmp/a"}}},
        )
        self.assertEqual(ag, {"decision": "allow"})

    def test_rtk_rewrite_policy_toggle_and_raw_passthrough(self):
        with patch("agent_loadout.hooks.shutil.which", return_value="/usr/bin/rtk"), patch(
            "agent_loadout.hooks.subprocess.run"
        ) as mock_run:
            mock_run.return_value.returncode = 3
            mock_run.return_value.stdout = "rtk git status\n"

            ag = evaluate_pre_command(
                "antigravity",
                {"toolCall": {"name": "run_command", "args": {"CommandLine": "git status"}}},
            )
            self.assertEqual(ag, {"decision": "allow", "overwrite": {"CommandLine": "rtk git status"}})

            cu = evaluate_pre_command("cursor", {"command": "git status"})
            self.assertEqual(cu, {"permission": "allow", "updated_input": {"command": "rtk git status"}})

            disabled = evaluate_pre_command("cursor", {"command": "git status"}, rtk_enabled=False)
            self.assertEqual(disabled, {"permission": "allow"})

            mock_run.reset_mock()
            for raw_cmd in (
                "git diff",
                "wt list --format=json",
                "ls | head -n 5",
                "rtk git status",
                "cat README.md",
            ):
                res = evaluate_pre_command("claude", {"tool_input": {"command": raw_cmd}})
                self.assertEqual(res, {})
            mock_run.assert_not_called()

    def test_malformed_or_empty_stdin_and_policy_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            pol = Path(tmp) / "policy.json"
            pol.write_text(json.dumps({"blocked_commands": ["danger-cmd"], "rtk_enabled": False}), encoding="utf-8")
            with patch("sys.stdin", io.StringIO('{"command": "danger-cmd arg"}')), patch(
                "sys.stdout", new_callable=io.StringIO
            ) as out:
                rc = run_pre_command_guard("cursor", policy_path=pol)
                self.assertEqual(rc, 0)
                self.assertEqual(json.loads(out.getvalue())["permission"], "deny")

        for harness in ("antigravity", "codex", "claude", "cursor"):
            with patch("sys.stdin", io.StringIO("{not-json")), patch("sys.stdout", new_callable=io.StringIO) as out:
                rc = run_pre_command_guard(harness)
                self.assertEqual(rc, 0)
                self.assertIsInstance(json.loads(out.getvalue()), dict)


class ResolveAndSyncHooksTests(unittest.TestCase):
    def test_resolves_fallback_and_checks_dynamic_hook_scripts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            cfg = Path(tmp) / "cfg"
            proj = root / "subproj"
            fallback = root / ".claude" / "hooks"
            proj.mkdir(parents=True)
            cfg.mkdir(parents=True)
            fallback.mkdir(parents=True)
            script = fallback / "custom-guard.py"
            script.write_text("import sys; print('ok'); sys.exit(0)\n", encoding="utf-8")

            found = resolve_claude_hook_script(root, fallback, "custom-guard.py", cwd=proj)
            self.assertEqual(found, script.resolve())

            with patch.object(Path, "cwd", return_value=proj):
                self.assertEqual(run_resolve_claude_hook(root, fallback, "custom-guard.py"), 0)

            manifest_data = {
                "schema_version": 1,
                "harnesses": {
                    "cursor": {"enabled": True, "hooks_json": str(root / "cursor-hooks.json"), "pre_command_hook": True},
                    "claude_workspace": {
                        "enabled": True,
                        "root": str(root),
                        "settings_json": str(root / "ws-settings.json"),
                        "hooks_fallback_dir": str(fallback),
                        "hook_scripts": {
                            "PreToolUse": [{"matcher": "Bash", "script": "custom-guard.py", "timeout": 5}]
                        },
                    },
                },
            }
            (cfg / "manifest.json").write_text(json.dumps(manifest_data), encoding="utf-8")
            loaded = load_manifest(cfg)
            actions, _ = sync_hooks(loaded)
            self.assertTrue(any("cursor" in a for a in actions))
            checks = {c.name: c for c in check_hooks(loaded)}
            self.assertTrue(checks["hooks:cursor"].passed)
            self.assertTrue(checks["resolve_claude_hook:custom-guard.py"].passed)

    def test_fails_closed_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            fallback = root / ".claude" / "hooks"
            root.mkdir(parents=True)
            fallback.mkdir(parents=True)
            with patch("sys.stderr", new_callable=io.StringIO) as err:
                rc = run_resolve_claude_hook(root, fallback, "missing-hook.py")
                self.assertEqual(rc, 2)
                self.assertIn("missing hook script", err.getvalue())


if __name__ == "__main__":
    unittest.main()
