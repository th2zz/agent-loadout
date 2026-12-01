import os
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SKIP_PARTS = {".git", "__pycache__", ".venv", "dist", "build"}


class OssHygieneTests(unittest.TestCase):
    def test_no_personal_identifiers_or_secrets_in_oss_repo(self):
        forbidden = [
            "tz" + "34",
            "/home/" + "tz" + "34",
            "/Us" + "ers/",
            "per" + "ch-project",
            "per" + "ch/",
        ]
        src_only_forbidden = [
            "work-" + "check.py",
        ]
        for env_key in ("TYPESAFE_API_KEY", "GITHUB_PERSONAL_ACCESS_TOKEN", "DEEPSEEK_API_KEY"):
            val = os.environ.get(env_key, "")
            if len(val) >= 8:
                forbidden.append(val)

        proc = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "ls-files", "--others", "--cached", "--exclude-standard"],
            capture_output=True,
            text=True,
            check=True,
        )
        files = [REPO_ROOT / line for line in proc.stdout.splitlines() if line.strip()]
        self.assertGreater(len(files), 5)

        violations: list[str] = []
        for fpath in files:
            if any(part in SKIP_PARTS for part in fpath.parts) or not fpath.is_file():
                continue
            text = fpath.read_text(encoding="utf-8", errors="ignore")
            rel = str(fpath.relative_to(REPO_ROOT))
            for token in forbidden:
                if token in text:
                    violations.append(f"{rel} contains forbidden token '{token[:12]}...'")
            if rel.startswith("src/"):
                for token in src_only_forbidden:
                    if token in text:
                        violations.append(f"{rel} contains hardcoded external script '{token}'")

        self.assertEqual(violations, [], "\n".join(violations))


if __name__ == "__main__":
    unittest.main()
