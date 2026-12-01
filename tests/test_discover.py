import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_loadout.discover import discover_machine_manifest
from agent_loadout.manifest import validate_manifest_data


class DiscoverTests(unittest.TestCase):
    def test_discover_imports_harnesses_and_redacts_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "home"
            fake_ws = Path(tmp) / "ws"
            (fake_home / ".codex").mkdir(parents=True)
            (fake_home / ".codex" / "config.toml").write_text(
                '[mcp_servers.fff]\ncommand = "/bin/fff-mcp"\nargs = []\n',
                encoding="utf-8",
            )
            (fake_home / ".claude.json").write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "gh": {
                                "command": "github-mcp-server",
                                "args": ["stdio"],
                                "env": {
                                    "GITHUB_PERSONAL_ACCESS_TOKEN": "ghp_supersecret123",
                                    "SAFE_MODE": "true",
                                },
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            (fake_home / ".cursor").mkdir(parents=True)
            (fake_home / ".cursor" / "mcp.json").write_text(
                json.dumps({"mcpServers": {"docs": {"url": "https://example.com/mcp"}}}),
                encoding="utf-8",
            )
            (fake_home / ".codex" / "skills").mkdir(parents=True)

            manifest = discover_machine_manifest(home=fake_home, workspace=fake_ws)
            self.assertEqual(validate_manifest_data(manifest), [])
            self.assertTrue(manifest["harnesses"]["codex"]["enabled"])
            self.assertTrue(manifest["harnesses"]["claude"]["enabled"])
            self.assertTrue(manifest["harnesses"]["cursor"]["enabled"])
            self.assertFalse(manifest["harnesses"]["opencode"]["enabled"])

            gh = manifest["mcp_servers"]["gh"]
            self.assertEqual(gh["env"], {"SAFE_MODE": "true"})
            self.assertEqual(gh["env_vars"], ["GITHUB_PERSONAL_ACCESS_TOKEN"])
            self.assertNotIn("ghp_supersecret123", json.dumps(manifest))
            self.assertIn("GITHUB_PERSONAL_ACCESS_TOKEN", manifest["policy"]["forbidden_secret_env_vars"])
            self.assertIn("~/.codex/skills", manifest["skills"]["targets"])


if __name__ == "__main__":
    unittest.main()
