import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_loadout.hooks import (
    evaluate_pre_command,
    find_destructive_git,
    resolve_claude_hook_script,
    run_pre_command_guard,
    run_resolve_claude_hook,
)


class PreCommandGuardTests(unittest.TestCase):
    def test_destructive_git_detection_and_normalization(self):
        self.assertEqual(find_destructive_git("git reset --hard HEAD~1"), "git reset --hard")
        self.assertEqual(find_destructive_git("git -C /tmp push --force origin main"), "git push --force")
        self.assertEqual(find_destructive_git("echo ok && git clean -fd"), "git clean -fd")
        self.assertEqual(find_destructive_git("git branch -D feature/x"), "git branch -D")
        self.assertIsNone(find_destructive_git("git status"))
        self.assertIsNone(find_destructive_git("git commit -m 'msg'"))
        self.assertIsNone(find_destructive_git("git diff --stat"))

    def test_harness_payload_shapes_for_blocks(self):
        ag = evaluate_pre_command(
            "antigravity",
            {"toolCall": {"name": "run_command", "args": {"CommandLine": "git reset --hard"}}},
        )
        self.assertEqual(ag["decision"], "force_ask")

        cx = evaluate_pre_command("codex", {"tool_input": {"command": "git push -f"}})
        self.assertEqual(cx["hookSpecificOutput"]["permissionDecision"], "deny")

        cl = evaluate_pre_command("claude", {"tool_input": {"command": "git checkout ."}})
        self.assertEqual(cl["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_non_run_command_antigravity_tool_allowed(self):
        ag = evaluate_pre_command(
            "antigravity",
            {"toolCall": {"name": "read_file", "args": {"Path": "/tmp/a"}}},
        )
        self.assertEqual(ag, {"decision": "allow"})

    def test_rtk_rewrite_and_raw_passthrough(self):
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

            cx = evaluate_pre_command("codex", {"tool_input": {"command": "git status"}})
            self.assertEqual(
                cx["hookSpecificOutput"]["updatedInput"],
                {"command": "rtk git status"},
            )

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

    def test_malformed_or_empty_stdin_does_not_crash(self):
        for harness in ("antigravity", "codex", "claude"):
            with patch("sys.stdin", io.StringIO("{not-json")), patch("sys.stdout", new_callable=io.StringIO) as out:
                rc = run_pre_command_guard(harness)
                self.assertEqual(rc, 0)
                parsed = json.loads(out.getvalue())
                self.assertIsInstance(parsed, dict)


class ResolveClaudeHookTests(unittest.TestCase):
    def test_resolves_fallback_from_non_git_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            proj = root / "subproj"
            fallback = root / ".claude" / "hooks"
            proj.mkdir(parents=True)
            fallback.mkdir(parents=True)
            script = fallback / "work-check.py"
            script.write_text("import sys; print('from-fallback'); sys.exit(0)\n", encoding="utf-8")

            found = resolve_claude_hook_script(root, fallback, "work-check.py", cwd=proj)
            self.assertEqual(found, script.resolve())

            with patch.object(Path, "cwd", return_value=proj):
                rc = run_resolve_claude_hook(root, fallback, "work-check.py")
                self.assertEqual(rc, 0)

    def test_prefers_nested_repo_hook_over_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            repo = root / "app"
            repo_hooks = repo / ".claude" / "hooks"
            fallback = root / ".claude" / "hooks"
            repo_hooks.mkdir(parents=True)
            fallback.mkdir(parents=True)
            (fallback / "work-check.py").write_text("print('fb')\n", encoding="utf-8")
            repo_script = repo_hooks / "work-check.py"
            repo_script.write_text("print('repo')\n", encoding="utf-8")

            found = resolve_claude_hook_script(root, fallback, "work-check.py", cwd=repo)
            self.assertEqual(found, repo_script.resolve())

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
