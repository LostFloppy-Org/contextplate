"""Shared adapter context and helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from ..config import Config
from ..model import Agent, Rule, Skill


@dataclass
class Context:
    root: Path
    config: Config
    rules: list[Rule]
    skills: list[Skill]
    agents: list[Agent]
    warnings: list[str] = field(default_factory=list)

    def model_for(self, harness: str, tier: str) -> str | None:
        if tier in ("", "inherit"):
            return "inherit" if harness in ("claude", "cursor") else None
        # Only neutral tiers are translated. Harness-specific model ids belong in
        # per-harness overrides such as `claude.model: sonnet` so they never leak
        # into another tool's config.
        return self.config.models.get(harness, {}).get(tier)


def one_line(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


# ---------------------------------------------------------------- MCP translation


def mcp_claude(server: dict) -> dict:
    if "command" in server:
        out = {"type": "stdio", "command": server["command"]}
        if server.get("args"):
            out["args"] = list(server["args"])
        if server.get("env"):
            out["env"] = dict(server["env"])
        return out
    out = {"type": "http", "url": server["url"]}
    if server.get("headers"):
        out["headers"] = dict(server["headers"])
    return out


def _cursor_env(v: str) -> str:
    return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-[^}]*)?\}", r"${env:\1}", v)


def mcp_cursor(server: dict) -> dict:
    if "command" in server:
        out = {"command": server["command"]}
        if server.get("args"):
            out["args"] = [_cursor_env(str(a)) for a in server["args"]]
        if server.get("env"):
            out["env"] = {k: _cursor_env(str(v)) for k, v in server["env"].items()}
        return out
    out = {"url": _cursor_env(server["url"])}
    if server.get("headers"):
        out["headers"] = {k: _cursor_env(str(v)) for k, v in server["headers"].items()}
    return out


def _strip_default(v: str) -> str:
    return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*):-[^}]*\}", r"${\1}", v)


def mcp_gemini(server: dict) -> dict:
    if "command" in server:
        out = {"command": server["command"]}
        if server.get("args"):
            out["args"] = list(server["args"])
        if server.get("env"):
            out["env"] = {k: _strip_default(str(v)) for k, v in server["env"].items()}
        return out
    out = {"httpUrl": _strip_default(server["url"])}
    if server.get("headers"):
        out["headers"] = {k: _strip_default(str(v)) for k, v in server["headers"].items()}
    return out
