"""Manifest loading, variable expansion, and atomic file helpers."""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_VAR_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class LoadedManifest:
    config_dir: Path
    path: Path
    data: dict[str, Any]
    variables: dict[str, str]

    def expand_str(self, value: str) -> str:
        expanded = value
        for _ in range(4):
            def _sub(match: re.Match[str]) -> str:
                key = match.group(1)
                if key in self.variables:
                    return self.variables[key]
                return match.group(0)

            next_val = _VAR_PATTERN.sub(_sub, expanded)
            if next_val == expanded:
                break
            expanded = next_val
        return os.path.expanduser(expanded)

    def expand_path(self, value: str) -> Path:
        return Path(self.expand_str(value)).resolve(strict=False)

    def expand_symlink_target(self, value: str) -> Path:
        return Path(os.path.abspath(self.expand_str(value)))


def resolve_config_dir(cli_config: str | None) -> Path:
    candidates: list[Path] = []
    if cli_config:
        candidates.append(Path(os.path.expanduser(cli_config)))
    elif env_cfg := os.environ.get("AGENT_LOADOUT_CONFIG"):
        candidates.append(Path(os.path.expanduser(env_cfg)))
    else:
        candidates.append(Path.cwd())

    for cand in candidates:
        manifest_file = cand / "manifest.json"
        if manifest_file.is_file():
            return cand.resolve()

    tried = ", ".join(str(c / "manifest.json") for c in candidates)
    raise FileNotFoundError(f"Could not locate manifest.json (checked: {tried})")


def load_manifest(config_dir: Path) -> LoadedManifest:
    manifest_path = config_dir.resolve() / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")

    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("manifest.json root must be a JSON object")

    variables: dict[str, str] = {"CONFIG_DIR": str(config_dir.resolve())}
    raw_vars = raw.get("vars", {})
    if isinstance(raw_vars, dict):
        for key, val in raw_vars.items():
            env_override = os.environ.get(f"AGENT_LOADOUT_VAR_{key}")
            chosen = env_override if env_override is not None else str(val)
            temp_loaded = LoadedManifest(config_dir.resolve(), manifest_path, raw, variables)
            variables[key] = str(temp_loaded.expand_symlink_target(chosen))

    return LoadedManifest(
        config_dir=config_dir.resolve(),
        path=manifest_path,
        data=raw,
        variables=variables,
    )


def atomic_write_text(target: Path, content: str, dry_run: bool = False) -> bool:
    existing = target.read_text(encoding="utf-8") if target.is_file() else None
    if existing == content:
        return False
    if dry_run:
        return True

    target.parent.mkdir(parents=True, exist_ok=True)
    mode = target.stat().st_mode & 0o777 if target.exists() else None
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.name}.")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        if mode is not None:
            os.chmod(tmp_path, mode)
        os.replace(tmp_path, target)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return True


def atomic_write_json(target: Path, data: Any, dry_run: bool = False) -> bool:
    serialized = json.dumps(data, indent=2) + "\n"
    return atomic_write_text(target, serialized, dry_run=dry_run)


def read_json_object(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return {}
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return parsed


def ensure_symlink(source: Path, target: Path, dry_run: bool = False) -> str:
    resolved_src = source.resolve()
    if target.is_symlink():
        try:
            if target.resolve() == resolved_src and Path(os.readlink(target)) == resolved_src:
                return "unchanged"
        except OSError:
            pass
    if dry_run:
        return "would-link"

    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_symlink() or target.is_file():
        target.unlink()
    elif target.exists():
        raise IsADirectoryError(f"Refusing to overwrite directory with symlink: {target}")
    target.symlink_to(resolved_src)
    return "linked"
