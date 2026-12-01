"""Unified doctor checks across instructions, skills, MCP, binaries, and hooks."""

from __future__ import annotations

import shutil
from typing import Any

from .hooks import check_hooks
from .instructions import check_instructions
from .manifest import CheckResult, LoadedManifest
from .mcp import check_mcp
from .skills import check_skills


def check_binaries(manifest: LoadedManifest) -> list[CheckResult]:
    results: list[CheckResult] = []
    for name in manifest.data.get("required_binaries", []):
        resolved = shutil.which(name)
        results.append(CheckResult(f"binary:{name}", resolved is not None, resolved or "MISSING on PATH"))
    return results


def run_doctor(manifest: LoadedManifest) -> list[CheckResult]:
    results: list[CheckResult] = []
    results.extend(check_instructions(manifest))
    results.extend(check_skills(manifest))
    results.extend(check_mcp(manifest))
    results.extend(check_binaries(manifest))
    results.extend(check_hooks(manifest))
    return results


def format_doctor_json(results: list[CheckResult]) -> dict[str, Any]:
    failed = sum(1 for r in results if not r.passed)
    return {
        "passed": failed == 0,
        "total": len(results),
        "failed": failed,
        "checks": [{"name": r.name, "passed": r.passed, "detail": r.detail} for r in results],
    }
