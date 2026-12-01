"""Declarative harness metadata registry."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class HarnessSpec:
    name: str
    default_mcp_path: str | None
    mcp_format: str
    supports_http_mcp: bool
    default_hooks_path: str | None
    supports_pre_command_hook: bool


HARNESS_REGISTRY: dict[str, HarnessSpec] = {
    "codex": HarnessSpec(
        name="codex",
        default_mcp_path="~/.codex/config.toml",
        mcp_format="codex_toml",
        supports_http_mcp=True,
        default_hooks_path="~/.codex/hooks.json",
        supports_pre_command_hook=True,
    ),
    "claude": HarnessSpec(
        name="claude",
        default_mcp_path="~/.claude.json",
        mcp_format="claude_json",
        supports_http_mcp=False,
        default_hooks_path="~/.claude/settings.json",
        supports_pre_command_hook=True,
    ),
    "claude_workspace": HarnessSpec(
        name="claude_workspace",
        default_mcp_path="${WORKSPACE}/.mcp.json",
        mcp_format="mcp_servers_json",
        supports_http_mcp=False,
        default_hooks_path="${WORKSPACE}/.claude/settings.json",
        supports_pre_command_hook=False,
    ),
    "antigravity": HarnessSpec(
        name="antigravity",
        default_mcp_path="~/.gemini/config/mcp_config.json",
        mcp_format="mcp_servers_json",
        supports_http_mcp=True,
        default_hooks_path="~/.gemini/config/hooks.json",
        supports_pre_command_hook=True,
    ),
    "opencode": HarnessSpec(
        name="opencode",
        default_mcp_path="~/.config/opencode/opencode.json",
        mcp_format="opencode_json",
        supports_http_mcp=False,
        default_hooks_path=None,
        supports_pre_command_hook=False,
    ),
    "cursor": HarnessSpec(
        name="cursor",
        default_mcp_path="~/.cursor/mcp.json",
        mcp_format="mcp_servers_json",
        supports_http_mcp=True,
        default_hooks_path="~/.cursor/hooks.json",
        supports_pre_command_hook=True,
    ),
    "gemini_cli": HarnessSpec(
        name="gemini_cli",
        default_mcp_path="~/.gemini/settings.json",
        mcp_format="mcp_servers_json",
        supports_http_mcp=True,
        default_hooks_path=None,
        supports_pre_command_hook=False,
    ),
}
