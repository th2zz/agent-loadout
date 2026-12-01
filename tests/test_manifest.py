import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_loadout.manifest import (
    BackupManager,
    atomic_write_text,
    compute_unified_diff,
    load_manifest,
    validate_manifest_data,
)


class ManifestTests(unittest.TestCase):
    def test_validate_manifest_rejects_invalid_shapes(self):
        self.assertTrue(any("Unknown top-level keys" in e for e in validate_manifest_data({"schema_version": 1, "bogus": 1})))
        self.assertTrue(any("schema_version" in e for e in validate_manifest_data({"schema_version": 2})))
        self.assertTrue(
            any("Unknown harness names" in e for e in validate_manifest_data({"schema_version": 1, "harnesses": {"unknown_cli": {}}}))
        )
        self.assertTrue(
            any("must define either 'command' or 'url'" in e for e in validate_manifest_data({"schema_version": 1, "mcp_servers": {"x": {}}}))
        )
        self.assertTrue(
            any("agents_max_words" in e for e in validate_manifest_data({"schema_version": 1, "policy": {"agents_max_words": 0}}))
        )
        self.assertEqual(validate_manifest_data({"schema_version": 1}), [])

    def test_variable_expansion_with_env_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "cfg"
            cfg.mkdir()
            (cfg / "manifest.json").write_text(
                json.dumps({"schema_version": 1, "vars": {"WORKSPACE": "~/ws"}}),
                encoding="utf-8",
            )
            old = os.environ.get("AGENT_LOADOUT_VAR_WORKSPACE")
            os.environ["AGENT_LOADOUT_VAR_WORKSPACE"] = str(Path(tmp) / "custom-ws")
            try:
                loaded = load_manifest(cfg)
                expected_logical = os.path.abspath(str(Path(tmp) / "custom-ws" / "app"))
                expected_resolved = (Path(tmp) / "custom-ws" / "app").resolve(strict=False)
                self.assertEqual(loaded.expand_str("${WORKSPACE}/app"), expected_logical)
                self.assertEqual(loaded.expand_path("${WORKSPACE}/app"), expected_resolved)
            finally:
                if old is None:
                    os.environ.pop("AGENT_LOADOUT_VAR_WORKSPACE", None)
                else:
                    os.environ["AGENT_LOADOUT_VAR_WORKSPACE"] = old

    def test_backup_manager_and_unified_diff(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "config.json"
            target.write_text('{"a": 1}\n', encoding="utf-8")
            diff = compute_unified_diff(target, '{"a": 2}\n')
            self.assertIn("-{\"a\": 1}", diff)
            self.assertIn("+{\"a\": 2}", diff)

            bm = BackupManager(state_dir=root / "state", enabled=True)
            changed, out_diff = atomic_write_text(target, '{"a": 2}\n', dry_run=False, backup_manager=bm)
            self.assertTrue(changed)
            self.assertIn("+{\"a\": 2}", out_diff)
            snapshots = list((root / "state" / "backups").rglob("*config.json"))
            self.assertEqual(len(snapshots), 1)
            self.assertEqual(snapshots[0].read_text(encoding="utf-8"), '{"a": 1}\n')


if __name__ == "__main__":
    unittest.main()
