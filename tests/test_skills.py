import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_loadout.manifest import load_manifest
from agent_loadout.skills import check_skills, estimate_skill_frontmatter_tokens, sync_skills, toggle_pack


def _make_skill(parent: Path, name: str, extra_desc: str = "test"):
    d = parent / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {extra_desc}\n---\n", encoding="utf-8")


class SkillSyncTests(unittest.TestCase):
    def test_sync_prunes_broken_and_replaces_verified_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "cfg"
            t1 = root / "t1"
            t2 = root / "t2"
            _make_skill(cfg / "skills", "core-a")
            _make_skill(cfg / "packs" / "mobile", "mob-1")

            t1.mkdir(parents=True)
            (t1 / "broken-link").symlink_to(root / "nonexistent")
            _make_skill(t1, "core-a")

            manifest = {
                "schema_version": 1,
                "skills": {
                    "core": ["core-a"],
                    "external": {},
                    "packs": {"mobile": ["mob-1"]},
                    "targets": [str(t1), str(t2)],
                },
            }
            (cfg / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            loaded = load_manifest(cfg)

            sync_skills(loaded)
            self.assertTrue((t1 / "core-a").is_symlink())
            self.assertFalse((t1 / "broken-link").exists())
            self.assertFalse((t1 / "broken-link").is_symlink())
            self.assertTrue((t2 / "core-a").is_symlink())

            results = check_skills(loaded)
            self.assertTrue(all(r.passed for r in results))

            proj_skills = root / "proj" / ".agents" / "skills"
            toggle_pack(loaded, "mobile", enable=True, target_dir=proj_skills)
            self.assertTrue((proj_skills / "mob-1").is_symlink())
            toggle_pack(loaded, "mobile", enable=False, target_dir=proj_skills)
            self.assertFalse((proj_skills / "mob-1").exists())

    def test_frontmatter_token_budget_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "cfg"
            t1 = root / "t1"
            _make_skill(cfg / "skills", "core-a", extra_desc="x" * 200)
            chars, tokens = estimate_skill_frontmatter_tokens({"core-a": cfg / "skills" / "core-a"})
            self.assertGreater(chars, 200)
            self.assertEqual(tokens, chars // 4)

            manifest = {
                "schema_version": 1,
                "skills": {"core": ["core-a"], "targets": [str(t1)]},
                "policy": {"skills_max_tokens": 10},
            }
            (cfg / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            loaded = load_manifest(cfg)
            sync_skills(loaded)
            by_name = {c.name: c for c in check_skills(loaded)}
            self.assertFalse(by_name["skill_frontmatter_tokens"].passed)

    def test_refuses_to_delete_unrecognized_real_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "cfg"
            t1 = root / "t1"
            _make_skill(cfg / "skills", "core-a")
            _make_skill(t1, "untracked-custom")

            manifest = {
                "schema_version": 1,
                "skills": {"core": ["core-a"], "packs": {}, "targets": [str(t1)]},
            }
            (cfg / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            loaded = load_manifest(cfg)

            with self.assertRaises(RuntimeError):
                sync_skills(loaded)


if __name__ == "__main__":
    unittest.main()
