import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_loadout.cli import main as cli_main
from agent_loadout.doctor import run_doctor
from agent_loadout.instructions import check_instructions, sync_instructions
from agent_loadout.manifest import load_manifest


class DoctorAndCliTests(unittest.TestCase):
    def test_agents_policy_catches_duplicate_heading_and_word_overflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "cfg"
            (cfg / "instructions").mkdir(parents=True)
            agents = cfg / "instructions" / "AGENTS.md"
            agents.write_text(
                "# Guidelines\n\n## 0. Keep\n\nImmutable line.\n\n## 1. A\n\n## 1. B\n",
                encoding="utf-8",
            )
            manifest = {
                "schema_version": 1,
                "instructions": [{"source": "${CONFIG_DIR}/instructions/AGENTS.md", "target": str(root / "AGENTS.md")}],
                "policy": {
                    "agents_path": "${CONFIG_DIR}/instructions/AGENTS.md",
                    "agents_max_words": 5,
                    "immutable_sections": ["## 0. Keep\n\nImmutable line."],
                },
            }
            (cfg / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            loaded = load_manifest(cfg)
            sync_instructions(loaded)
            checks = {c.name: c for c in check_instructions(loaded)}
            self.assertFalse(checks["agents_md_word_count"].passed)
            self.assertFalse(checks["agents_md_heading_numbering"].passed)
            self.assertTrue(checks["agents_md_immutable_0"].passed)

    def test_init_diff_sync_and_doctor_json_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "starter"
            self.assertEqual(cli_main(["init", str(cfg)]), 0)
            manifest = json.loads((cfg / "manifest.json").read_text(encoding="utf-8"))
            manifest["vars"]["WORKSPACE"] = str(root / "ws")
            manifest["skills"]["targets"] = [str(root / "t1"), str(root / "t2")]
            ag_mcp = root / "ag-mcp.json"
            manifest["harnesses"] = {
                "codex": {"enabled": False},
                "claude": {"enabled": False},
                "antigravity": {"enabled": True, "mcp_config_json": str(ag_mcp), "pre_command_hook": False},
                "opencode": {"enabled": False},
            }
            manifest["mcp_servers"] = {"fff": {"command": "fff-mcp", "args": []}}
            manifest["required_binaries"] = ["python3"]
            (cfg / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

            with patch("sys.stdout", new_callable=io.StringIO) as diff_out:
                self.assertEqual(cli_main(["--config", str(cfg), "diff"]), 0)
                self.assertIn("would-update", diff_out.getvalue())
                self.assertIn("+++ b/", diff_out.getvalue())
            self.assertFalse(ag_mcp.exists())

            self.assertEqual(cli_main(["--config", str(cfg), "sync", "--no-backup"]), 0)
            results = run_doctor(load_manifest(cfg))
            self.assertTrue(all(r.passed for r in results), results)

            with patch("sys.stdout", new_callable=io.StringIO) as doc_out:
                self.assertEqual(cli_main(["--config", str(cfg), "doctor", "--json"]), 0)
                report = json.loads(doc_out.getvalue())
                self.assertTrue(report["passed"])
                self.assertEqual(report["failed"], 0)
                self.assertEqual(report["total"], len(report["checks"]))


if __name__ == "__main__":
    unittest.main()
