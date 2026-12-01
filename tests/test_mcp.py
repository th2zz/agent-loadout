import json
import os
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_loadout.manifest import load_manifest
from agent_loadout.mcp import check_mcp, sync_mcp, update_codex_mcp_toml


class McpSyncTests(unittest.TestCase):
    def test_codex_toml_updater_preserves_existing_sections(self):
        original = (
            'approval_policy = "never"\n'
            'model = "gpt-5"\n\n'
            '[tui]\n'
            'status_line = ["model"]\n\n'
            '[mcp_servers.old]\n'
            'command = "old-bin"\n'
            'args = ["a"]\n\n'
            '[projects."/tmp/demo"]\n'
            'trust_level = "trusted"\n'
        )
        updated = update_codex_mcp_toml(
            original,
            {"fff": '[mcp_servers.fff]\ncommand = "/bin/fff-mcp"\nargs = []'},
        )
        parsed = tomllib.loads(updated)
        self.assertEqual(parsed["approval_policy"], "never")
        self.assertEqual(parsed["tui"]["status_line"], ["model"])
        self.assertEqual(parsed["projects"]["/tmp/demo"]["trust_level"], "trusted")
        self.assertEqual(list(parsed["mcp_servers"].keys()), ["fff"])
        self.assertEqual(parsed["mcp_servers"]["fff"]["command"], "/bin/fff-mcp")

    def test_sync_and_secret_hygiene_across_all_harnesses_including_cursor_gemini_and_quoted_toml(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "cfg"
            cfg.mkdir()
            claude_json = root / "claude.json"
            claude_json.write_text('{"numStartups": 3, "mcpServers": {}}\n', encoding="utf-8")
            codex_toml = root / "codex.toml"
            codex_toml.write_text('model = "gpt-5"\n', encoding="utf-8")
            opencode_json = root / "opencode.json"
            opencode_json.write_text('{"theme": "dark"}\n', encoding="utf-8")
            ag_json = root / "ag.json"
            cursor_json = root / "cursor-mcp.json"
            gemini_json = root / "gemini-settings.json"
            gemini_json.write_text('{"selectedAuthType": "oauth"}\n', encoding="utf-8")
            ws_mcp = root / "ws-mcp.json"

            manifest_data = {
                "schema_version": 1,
                "vars": {"WORKSPACE": str(root / "ws")},
                "harnesses": {
                    "antigravity": {"enabled": True, "mcp_config_json": str(ag_json)},
                    "claude": {"enabled": True, "config_json": str(claude_json)},
                    "opencode": {"enabled": True, "config_json": str(opencode_json)},
                    "codex": {"enabled": True, "config_toml": str(codex_toml)},
                    "cursor": {"enabled": True, "mcp_json": str(cursor_json)},
                    "gemini_cli": {"enabled": True, "settings_json": str(gemini_json)},
                    "claude_workspace": {
                        "enabled": True,
                        "mcp_json": str(ws_mcp),
                        "mcp_servers": ["fff"],
                    },
                },
                "mcp_servers": {
                    "fff": {"command": "/usr/local/bin/fff-mcp", "args": []},
                    "com.example.mcp": {"command": "/usr/local/bin/example-mcp", "args": ["--stdio"]},
                    "jev": {
                        "command": "npx",
                        "args": ["-y", "@example/jev-mcp"],
                        "env_vars": ["TEST_LOADOUT_SECRET"],
                    },
                    "docs": {
                        "url": "https://example.com/mcp",
                        "harnesses": ["codex", "antigravity", "cursor", "gemini_cli"],
                    },
                },
                "policy": {"forbidden_secret_env_vars": ["TEST_LOADOUT_SECRET"]},
            }
            (cfg / "manifest.json").write_text(json.dumps(manifest_data), encoding="utf-8")

            manifest = load_manifest(cfg)
            dry_actions, dry_diffs = sync_mcp(manifest, dry_run=True)
            self.assertTrue(any("would-update" in a for a in dry_actions))
            self.assertTrue(len(dry_diffs) >= 1)
            self.assertFalse(ag_json.exists())

            sync_mcp(manifest)

            old_env = os.environ.get("TEST_LOADOUT_SECRET")
            os.environ["TEST_LOADOUT_SECRET"] = "super-secret-value-12345"
            try:
                checks = check_mcp(manifest)
                by_name = {c.name: c for c in checks}
                for key in (
                    "mcp_parity:antigravity",
                    "mcp_parity:claude",
                    "mcp_parity:opencode",
                    "mcp_parity:codex",
                    "mcp_parity:cursor",
                    "mcp_parity:gemini_cli",
                    "mcp_parity:claude_workspace",
                    "secret_hygiene",
                ):
                    self.assertTrue(by_name[key].passed, f"{key}: {by_name[key].detail}")

                self.assertEqual(json.loads(claude_json.read_text())["numStartups"], 3)
                self.assertEqual(json.loads(opencode_json.read_text())["theme"], "dark")
                self.assertEqual(json.loads(gemini_json.read_text())["selectedAuthType"], "oauth")
                parsed_codex = tomllib.loads(codex_toml.read_text(encoding="utf-8"))
                self.assertIn("com.example.mcp", parsed_codex["mcp_servers"])

                ag_obj = json.loads(ag_json.read_text(encoding="utf-8"))
                ag_obj["leaked"] = "super-secret-value-12345"
                ag_json.write_text(json.dumps(ag_obj), encoding="utf-8")
                leak_checks = {c.name: c for c in check_mcp(manifest)}
                self.assertFalse(leak_checks["secret_hygiene"].passed)
            finally:
                if old_env is None:
                    os.environ.pop("TEST_LOADOUT_SECRET", None)
                else:
                    os.environ["TEST_LOADOUT_SECRET"] = old_env


if __name__ == "__main__":
    unittest.main()
