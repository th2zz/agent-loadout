"""Instruction and rule symlink management plus AGENTS.md policy checks."""

from __future__ import annotations

import re

from .manifest import BackupManager, CheckResult, LoadedManifest, ensure_symlink

_HEADING_RE = re.compile(r"^##\s+(\d+)\.\s+", re.MULTILINE)


def sync_instructions(
    manifest: LoadedManifest,
    dry_run: bool = False,
    backup_manager: BackupManager | None = None,
) -> list[str]:
    actions: list[str] = []
    for group_key in ("instructions", "rules"):
        entries = manifest.data.get(group_key, [])
        if not isinstance(entries, list):
            continue
        for entry in entries:
            source = manifest.expand_path(entry["source"])
            target = manifest.expand_symlink_target(entry["target"])
            if not source.exists():
                raise FileNotFoundError(f"Configured {group_key} source missing: {source}")
            if not dry_run and backup_manager is not None and target.exists() and not target.is_symlink():
                backup_manager.snapshot(target)
            status = ensure_symlink(source, target, dry_run=dry_run)
            actions.append(f"{group_key}: {target} -> {source} ({status})")
    return actions


def check_instructions(manifest: LoadedManifest) -> list[CheckResult]:
    results: list[CheckResult] = []
    policy = manifest.data.get("policy", {})
    agents_raw = policy.get("agents_path")
    if agents_raw:
        agents_path = manifest.expand_path(agents_raw)
        if not agents_path.is_file():
            results.append(CheckResult("agents_md_exists", False, f"Missing {agents_path}"))
        else:
            text = agents_path.read_text(encoding="utf-8")
            words = len(text.split())
            max_words = int(policy.get("agents_max_words", 400))
            results.append(
                CheckResult(
                    "agents_md_word_count",
                    words <= max_words,
                    f"{words}/{max_words} words in {agents_path}",
                )
            )

            headings = [int(m.group(1)) for m in _HEADING_RE.finditer(text)]
            if headings:
                expected = list(range(headings[0], headings[0] + len(headings)))
                seq_ok = headings == expected
                results.append(
                    CheckResult(
                        "agents_md_heading_numbering",
                        seq_ok,
                        f"headings={headings} expected={expected}",
                    )
                )

            immutable = policy.get("immutable_sections", [])
            for idx, section in enumerate(immutable):
                present = section in text
                results.append(
                    CheckResult(
                        f"agents_md_immutable_{idx}",
                        present,
                        "verbatim match" if present else f"immutable section {idx} modified or missing",
                    )
                )

    for group_key in ("instructions", "rules"):
        for entry in manifest.data.get(group_key, []):
            source = manifest.expand_path(entry["source"])
            target = manifest.expand_symlink_target(entry["target"])
            ok = target.is_symlink() and target.exists() and target.resolve() == source.resolve()
            results.append(
                CheckResult(
                    f"symlink:{target}",
                    ok,
                    f"-> {source}" if ok else f"expected symlink to {source}",
                )
            )

    return results
