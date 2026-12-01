import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_loadout.cli import main as cli_main
from agent_loadout.doctor import run_doctor
from agent_loadout.instructions import check_instructions, sync_instructions
from agent_loadout.manifest import load_manifest


class DoctorAndPolicyTests(unittest.TestCase):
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

    def test_init_sync_and_doctor_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "starter"
            self.assertEqual(cli_main(["init", str(cfg)]), 0)
            manifest = json.loads((cfg / "manifest.json").read_text(encoding="utf-8"))
            manifest["vars"]["WORKSPACE"] = str(root / "ws")
            manifest["skills"]["targets"] = [str(root / "t1"), str(root / "t2")]
            manifest["harnesses"] = {
                "codex": {"enabled": False},
                "claude": {"enabled": False},
                "antigravity": {"enabled": False},
                "opencode": {"enabled": False},
            }
            manifest["required_binaries"] = ["python3"]
            (cfg / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

            self.assertEqual(cli_main(["--config", str(cfg), "sync"]), 0)
            results = run_doctor(load_manifest(cfg))
            self.assertTrue(all(r.passed for r in results), results)
            self.assertEqual(cli_main(["--config", str(cfg), "doctor"]), 0)


if __name__ == "__main__":
    unittest.main()
