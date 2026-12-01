"""Skill and pack symlinking, parity checking, frontmatter budget, and pack toggling."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from .manifest import CheckResult, LoadedManifest, ensure_symlink

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---", re.DOTALL)


def estimate_skill_frontmatter_tokens(skill_paths: dict[str, Path]) -> tuple[int, int]:
    total_chars = 0
    for skill_dir in skill_paths.values():
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.is_file():
            continue
        text = skill_md.read_text(encoding="utf-8", errors="replace")
        match = _FRONTMATTER_RE.match(text)
        if match:
            total_chars += len(match.group(1))
    return total_chars, total_chars // 4


def _collect_verified_sources(manifest: LoadedManifest) -> dict[str, Path]:
    verified: dict[str, Path] = {}
    skills_dir = manifest.config_dir / "skills"
    if skills_dir.is_dir():
        for child in skills_dir.iterdir():
            if child.is_dir() and (child / "SKILL.md").is_file():
                verified[child.name] = child.resolve()

    packs_dir = manifest.config_dir / "packs"
    if packs_dir.is_dir():
        for pack_dir in packs_dir.iterdir():
            if not pack_dir.is_dir():
                continue
            for child in pack_dir.iterdir():
                if child.is_dir() and (child / "SKILL.md").is_file():
                    verified.setdefault(child.name, child.resolve())

    external = manifest.data.get("skills", {}).get("external", {})
    if isinstance(external, dict):
        for name, raw_path in external.items():
            ext_path = manifest.expand_path(raw_path)
            if ext_path.is_dir() and (ext_path / "SKILL.md").is_file():
                verified[name] = ext_path.resolve()

    return verified


def resolve_active_skills(
    manifest: LoadedManifest, packs: list[str] | None = None
) -> dict[str, Path]:
    skills_cfg = manifest.data.get("skills", {})
    active: dict[str, Path] = {}

    for name in skills_cfg.get("core", []):
        src = (manifest.config_dir / "skills" / name).resolve()
        if not (src / "SKILL.md").is_file():
            raise FileNotFoundError(f"Core skill '{name}' missing SKILL.md at {src}")
        if name in active:
            raise ValueError(f"Duplicate skill name in core: {name}")
        active[name] = src

    external = skills_cfg.get("external", {})
    if isinstance(external, dict):
        for name, raw_path in external.items():
            src = manifest.expand_path(raw_path)
            if not (src / "SKILL.md").is_file():
                raise FileNotFoundError(f"External skill '{name}' missing SKILL.md at {src}")
            if name in active:
                raise ValueError(f"Duplicate skill name with external: {name}")
            active[name] = src

    packs_cfg = skills_cfg.get("packs", {})
    for pack_name in packs or []:
        if pack_name not in packs_cfg:
            raise KeyError(f"Unknown skill pack: {pack_name}")
        for name in packs_cfg[pack_name]:
            src = (manifest.config_dir / "packs" / pack_name / name).resolve()
            if not (src / "SKILL.md").is_file():
                raise FileNotFoundError(f"Pack '{pack_name}' skill '{name}' missing SKILL.md at {src}")
            if name in active:
                raise ValueError(f"Duplicate skill name from pack '{pack_name}': {name}")
            active[name] = src

    return active


def _replace_verified_dir(target_entry: Path, desired_src: Path, verified_sources: dict[str, Path], dry_run: bool) -> str:
    if target_entry.name not in verified_sources:
        raise RuntimeError(
            f"Refusing to remove unverified real directory {target_entry}; back it up into {desired_src.parent} first"
        )
    if dry_run:
        return "would-replace-dir"
    shutil.rmtree(target_entry)
    target_entry.symlink_to(desired_src)
    return "replaced-dir"


def sync_skills(
    manifest: LoadedManifest, packs: list[str] | None = None, dry_run: bool = False
) -> list[str]:
    active = resolve_active_skills(manifest, packs=packs)
    verified = _collect_verified_sources(manifest)
    targets = [manifest.expand_symlink_target(t) for t in manifest.data.get("skills", {}).get("targets", [])]
    actions: list[str] = []

    for target_dir in targets:
        if not dry_run:
            target_dir.mkdir(parents=True, exist_ok=True)
        if target_dir.is_dir():
            for existing in sorted(target_dir.iterdir()):
                if existing.name.startswith("."):
                    continue
                if existing.name not in active:
                    if existing.is_symlink():
                        if not dry_run:
                            existing.unlink()
                        actions.append(f"skills: unlinked stale {existing}")
                    elif existing.is_dir():
                        if existing.name in verified:
                            if not dry_run:
                                shutil.rmtree(existing)
                            actions.append(f"skills: pruned migrated dir {existing}")
                        else:
                            raise RuntimeError(
                                f"Refusing to remove unrecognized real directory: {existing}"
                            )
                elif existing.is_symlink() and not existing.exists():
                    if not dry_run:
                        existing.unlink()
                    actions.append(f"skills: removed broken symlink {existing}")

        for name, src in sorted(active.items()):
            dest = target_dir / name
            if dest.exists() and not dest.is_symlink() and dest.is_dir():
                status = _replace_verified_dir(dest, src, verified, dry_run=dry_run)
            else:
                status = ensure_symlink(src, dest, dry_run=dry_run)
            if status != "unchanged":
                actions.append(f"skills: {dest} -> {src} ({status})")

    return actions


def list_packs(manifest: LoadedManifest) -> list[tuple[str, int]]:
    packs_cfg = manifest.data.get("skills", {}).get("packs", {})
    return [(name, len(items)) for name, items in sorted(packs_cfg.items())]


def toggle_pack(
    manifest: LoadedManifest,
    pack_name: str,
    enable: bool,
    target_dir: Path | None = None,
    dry_run: bool = False,
) -> list[str]:
    packs_cfg = manifest.data.get("skills", {}).get("packs", {})
    if pack_name not in packs_cfg:
        raise KeyError(f"Unknown skill pack: {pack_name}")

    targets = (
        [target_dir.expanduser().resolve(strict=False)]
        if target_dir is not None
        else [manifest.expand_symlink_target(t) for t in manifest.data.get("skills", {}).get("targets", [])]
    )
    actions: list[str] = []
    for tdir in targets:
        if enable and not dry_run:
            tdir.mkdir(parents=True, exist_ok=True)
        for skill_name in packs_cfg[pack_name]:
            src = (manifest.config_dir / "packs" / pack_name / skill_name).resolve()
            dest = tdir / skill_name
            if enable:
                if not (src / "SKILL.md").is_file():
                    raise FileNotFoundError(f"Pack skill missing SKILL.md: {src}")
                status = ensure_symlink(src, dest, dry_run=dry_run)
                actions.append(f"pack {pack_name}: {dest} -> {src} ({status})")
            else:
                if dest.is_symlink():
                    try:
                        points_to_pack = dest.resolve() == src
                    except OSError:
                        points_to_pack = Path(os.readlink(dest)) == src
                    if points_to_pack:
                        if not dry_run:
                            dest.unlink()
                        actions.append(f"pack {pack_name}: removed {dest}")
    return actions


def check_skills(manifest: LoadedManifest) -> list[CheckResult]:
    results: list[CheckResult] = []
    core = resolve_active_skills(manifest, packs=None)
    targets = [manifest.expand_symlink_target(t) for t in manifest.data.get("skills", {}).get("targets", [])]

    fm_chars, fm_tokens = estimate_skill_frontmatter_tokens(core)
    max_tokens = manifest.data.get("policy", {}).get("skills_max_tokens")
    if max_tokens is not None:
        results.append(
            CheckResult(
                "skill_frontmatter_tokens",
                fm_tokens <= int(max_tokens),
                f"~{fm_tokens}/{max_tokens} tokens ({fm_chars} chars across {len(core)} core skills)",
            )
        )
    else:
        results.append(
            CheckResult(
                "skill_frontmatter_tokens",
                True,
                f"~{fm_tokens} tokens ({fm_chars} chars across {len(core)} core skills)",
            )
        )

    target_sets: dict[Path, set[str]] = {}
    for target_dir in targets:
        if not target_dir.is_dir():
            results.append(CheckResult(f"skill_dir:{target_dir}", False, "directory missing"))
            continue

        broken: list[str] = []
        present: set[str] = set()
        for entry in sorted(target_dir.iterdir()):
            if entry.name.startswith("."):
                continue
            if entry.is_symlink() and not entry.exists():
                broken.append(entry.name)
            elif (entry / "SKILL.md").is_file():
                present.add(entry.name)

        results.append(
            CheckResult(
                f"no_broken_symlinks:{target_dir}",
                len(broken) == 0,
                "0 broken" if not broken else f"broken={broken}",
            )
        )
        missing_core = sorted(set(core.keys()) - present)
        results.append(
            CheckResult(
                f"core_skills:{target_dir}",
                len(missing_core) == 0,
                f"{len(present)} present, all {len(core)} core skills linked"
                if not missing_core
                else f"missing core={missing_core}",
            )
        )
        target_sets[target_dir] = present

    if target_sets:
        unique_sets = {frozenset(s) for s in target_sets.values()}
        parity_ok = len(unique_sets) == 1
        detail = (
            f"all {len(target_sets)} targets have identical {len(next(iter(unique_sets)))} skills"
            if parity_ok
            else "; ".join(f"{k.name}:{len(v)}" for k, v in target_sets.items())
        )
        results.append(CheckResult("skills_cross_harness_parity", parity_ok, detail))

    return results
