"""Manifest loading, schema validation, variable expansion, backups, and diffs."""

from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .harnesses import HARNESS_REGISTRY

_VAR_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

_ALLOWED_TOP_KEYS = {
    "$schema",
    "schema_version",
    "vars",
    "instructions",
    "rules",
    "skills",
    "harnesses",
    "mcp_servers",
    "required_binaries",
    "policy",
}


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    detail: str


class BackupManager:
    """Writes pre-write file snapshots once per sync run before modification."""

    def __init__(self, state_dir: Path | None = None, enabled: bool = True) -> None:
        self.enabled = enabled
        if state_dir is None:
            env_dir = os.environ.get("AGENT_LOADOUT_STATE_DIR")
            state_dir = Path(env_dir).expanduser() if env_dir else Path("~/.local/state/agent-loadout").expanduser()
        self.state_dir = state_dir
        self._run_dir: Path | None = None
        self._backed_up: set[Path] = set()

    @property
    def run_dir(self) -> Path:
        if self._run_dir is None:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            self._run_dir = self.state_dir / "backups" / stamp
        return self._run_dir

    def snapshot(self, target: Path) -> Path | None:
        if not self.enabled or not target.exists() or target.is_dir():
            return None
        resolved = target.resolve(strict=False)
        if resolved in self._backed_up:
            return None
        rel = str(target).lstrip("/").replace("/", "__")
        dest = self.run_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, dest)
        self._backed_up.add(resolved)
        return dest


def validate_manifest_data(raw: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    unknown_top = set(raw.keys()) - _ALLOWED_TOP_KEYS
    if unknown_top:
        errors.append(f"Unknown top-level keys: {sorted(unknown_top)}")

    if raw.get("schema_version") != 1:
        errors.append(f"Unsupported or missing schema_version: {raw.get('schema_version')!r} (expected 1)")

    if "vars" in raw and not isinstance(raw["vars"], dict):
        errors.append("'vars' must be an object")

    for list_key in ("instructions", "rules"):
        if list_key in raw:
            val = raw[list_key]
            if not isinstance(val, list):
                errors.append(f"'{list_key}' must be an array")
            else:
                for idx, item in enumerate(val):
                    if not isinstance(item, dict) or not item.get("source") or not item.get("target"):
                        errors.append(f"'{list_key}[{idx}]' must define 'source' and 'target'")

    if "skills" in raw:
        sk = raw["skills"]
        if not isinstance(sk, dict):
            errors.append("'skills' must be an object")
        else:
            for k in ("core", "targets"):
                if k in sk and not isinstance(sk[k], list):
                    errors.append(f"'skills.{k}' must be an array")
            for k in ("external", "packs"):
                if k in sk and not isinstance(sk[k], dict):
                    errors.append(f"'skills.{k}' must be an object")

    if "harnesses" in raw:
        hr = raw["harnesses"]
        if not isinstance(hr, dict):
            errors.append("'harnesses' must be an object")
        else:
            unknown_harnesses = set(hr.keys()) - set(HARNESS_REGISTRY.keys())
            if unknown_harnesses:
                errors.append(f"Unknown harness names: {sorted(unknown_harnesses)}")
            for hname, hcfg in hr.items():
                if not isinstance(hcfg, dict):
                    errors.append(f"'harnesses.{hname}' must be an object")

    if "mcp_servers" in raw:
        mcps = raw["mcp_servers"]
        if not isinstance(mcps, dict):
            errors.append("'mcp_servers' must be an object")
        else:
            for sname, spec in mcps.items():
                if not isinstance(spec, dict):
                    errors.append(f"'mcp_servers.{sname}' must be an object")
                    continue
                if "url" not in spec and "command" not in spec:
                    errors.append(f"'mcp_servers.{sname}' must define either 'command' or 'url'")
                if "harnesses" in spec:
                    if not isinstance(spec["harnesses"], list):
                        errors.append(f"'mcp_servers.{sname}.harnesses' must be an array")
                    else:
                        bad = set(spec["harnesses"]) - set(HARNESS_REGISTRY.keys())
                        if bad:
                            errors.append(f"'mcp_servers.{sname}.harnesses' has unknown entries: {sorted(bad)}")

    if "required_binaries" in raw and not isinstance(raw["required_binaries"], list):
        errors.append("'required_binaries' must be an array")

    if "policy" in raw:
        pol = raw["policy"]
        if not isinstance(pol, dict):
            errors.append("'policy' must be an object")
        else:
            for int_key in ("agents_max_words", "skills_max_tokens"):
                if int_key in pol and (not isinstance(pol[int_key], int) or pol[int_key] <= 0):
                    errors.append(f"'policy.{int_key}' must be a positive integer")

    return errors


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

    errors = validate_manifest_data(raw)
    if errors:
        joined = "\n  - ".join(errors)
        raise ValueError(f"Invalid manifest {manifest_path}:\n  - {joined}")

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


def compute_unified_diff(target: Path, new_content: str) -> str:
    old_lines = target.read_text(encoding="utf-8").splitlines(keepends=True) if target.is_file() else []
    new_lines = new_content.splitlines(keepends=True)
    return "".join(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"a/{target}",
            tofile=f"b/{target}",
        )
    )


def atomic_write_text(
    target: Path,
    content: str,
    dry_run: bool = False,
    backup_manager: BackupManager | None = None,
) -> tuple[bool, str]:
    existing = target.read_text(encoding="utf-8") if target.is_file() else None
    if existing == content:
        return False, ""
    diff_text = compute_unified_diff(target, content)
    if dry_run:
        return True, diff_text

    if backup_manager is not None:
        backup_manager.snapshot(target)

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
    return True, diff_text


def atomic_write_json(
    target: Path,
    data: Any,
    dry_run: bool = False,
    backup_manager: BackupManager | None = None,
) -> tuple[bool, str]:
    serialized = json.dumps(data, indent=2) + "\n"
    return atomic_write_text(target, serialized, dry_run=dry_run, backup_manager=backup_manager)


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
