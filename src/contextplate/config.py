"""Load, validate, and render .agents/contextplate.toml."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import CONFIG_PATH
from .presets import PRESETS

HARNESSES: dict[str, str] = {
    "claude": "Claude Code",
    "codex": "OpenAI Codex",
    "copilot": "GitHub Copilot (VS Code, CLI, cloud agent)",
    "cursor": "Cursor",
    "gemini": "Gemini CLI",
    "aider": "Aider",
}

MODULES: dict[str, str] = {
    "docs": "docs/ (architecture, glossary, decisions) plus the adr skill",
    "work": "work/ (handoff, plans, scratch) plus plan-task and handoff skills",
    "ai_app": "prompts/, evals/, data/ for projects that ship LLM features",
    "hooks": "Hooks (Claude Code, Cursor, Copilot): protect files, session snapshot, auto-format",
    "check_script": "scripts/check.sh: one command for lint + types + tests",
}

DEFAULT_MODULES = {"docs": True, "work": True, "ai_app": False, "hooks": True, "check_script": True}

DEFAULT_NO_READ = [".env", ".env.*", "!.env.example"]
DEFAULT_NO_EDIT = [
    ".env",
    ".env.*",
    "!.env.example",
    ".git/**",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "bun.lock",
    "bun.lockb",
    "poetry.lock",
    "uv.lock",
    "Cargo.lock",
    "go.sum",
    "Gemfile.lock",
    "composer.lock",
]
AI_APP_NO_READ = ["data/raw/**", "evals/results/**"]
AI_APP_NO_EDIT = ["data/raw/**"]

# Neutral model tiers -> harness model ids. Unmapped tiers inherit the session model.
DEFAULT_MODELS = {"claude": {"fast": "haiku", "strong": "opus"}, "cursor": {"fast": "fast"}}

COMMAND_KEYS = ["install", "dev", "lint", "typecheck", "test", "format", "check"]


class ConfigError(ValueError):
    pass


@dataclass
class Config:
    harnesses: list[str]
    name: str
    description: str
    preset: str = "generic"
    modules: dict[str, bool] = field(default_factory=lambda: dict(DEFAULT_MODULES))
    commands: dict[str, str] = field(default_factory=dict)
    no_read: list[str] = field(default_factory=lambda: list(DEFAULT_NO_READ))
    no_edit: list[str] = field(default_factory=lambda: list(DEFAULT_NO_EDIT))
    format: dict[str, str] = field(default_factory=dict)
    budget_tokens: int = 1200
    index: str = "compact"
    python: str = "python3"
    models: dict[str, dict[str, str]] = field(
        default_factory=lambda: json.loads(json.dumps(DEFAULT_MODELS))
    )
    mcp: dict[str, dict] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def check_command(self) -> str:
        if self.commands.get("check"):
            return self.commands["check"]
        if self.modules.get("check_script"):
            return "./scripts/check.sh"
        return self.commands.get("test", "")

    def module(self, name: str) -> bool:
        return bool(self.modules.get(name, False))


def load(root: Path) -> Config:
    path = root / CONFIG_PATH
    if not path.exists():
        raise ConfigError(f"No {CONFIG_PATH} here. Run `ctxplate init` or `ctxplate adopt` first.")
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{CONFIG_PATH}: {e}") from e
    return from_dict(raw)


def _index(v) -> str:
    v = str(v)
    if v not in ("compact", "full", "off"):
        raise ConfigError("[context].index must be compact, full, or off")
    return v


def from_dict(raw: dict) -> Config:
    warnings: list[str] = []
    known_top = {
        "version",
        "harnesses",
        "project",
        "modules",
        "commands",
        "protect",
        "format",
        "context",
        "hooks",
        "models",
        "mcp",
    }
    for k in raw:
        if k not in known_top:
            warnings.append(f"unknown key `{k}` ignored")

    harnesses = raw.get("harnesses", [])
    if not isinstance(harnesses, list):
        raise ConfigError('`harnesses` must be a list, e.g. ["claude", "codex"]')
    bad = [h for h in harnesses if h not in HARNESSES]
    if bad:
        raise ConfigError(f"unknown harness {bad}. Valid: {', '.join(HARNESSES)}")

    project = raw.get("project", {})
    preset = project.get("preset", "generic")
    if preset not in PRESETS:
        raise ConfigError(f"unknown preset `{preset}`. Valid: {', '.join(PRESETS)}")

    modules = dict(DEFAULT_MODULES)
    for k, v in raw.get("modules", {}).items():
        if k not in MODULES:
            warnings.append(f"unknown module `{k}` ignored")
            continue
        modules[k] = bool(v)

    commands = {k: "" for k in COMMAND_KEYS}
    for k, v in raw.get("commands", {}).items():
        commands[k] = str(v)

    protect = raw.get("protect", {})
    models = json.loads(json.dumps(DEFAULT_MODELS))
    for h, mapping in raw.get("models", {}).items():
        models.setdefault(h, {}).update({k: str(v) for k, v in mapping.items()})

    mcp = raw.get("mcp", {}).get("servers", {})
    for name, server in mcp.items():
        if "command" not in server and "url" not in server:
            raise ConfigError(f"mcp server `{name}` needs `command` (stdio) or `url` (http)")

    return Config(
        harnesses=harnesses,
        name=project.get("name", "my-project"),
        description=project.get("description", ""),
        preset=preset,
        modules=modules,
        commands=commands,
        no_read=list(protect.get("no_read", DEFAULT_NO_READ)),
        no_edit=list(protect.get("no_edit", DEFAULT_NO_EDIT)),
        format=dict(raw.get("format", {})),
        budget_tokens=int(raw.get("context", {}).get("budget_tokens", 1200)),
        index=_index(raw.get("context", {}).get("index", "compact")),
        python=str(raw.get("hooks", {}).get("python", "python3")),
        models=models,
        mcp=mcp,
        warnings=warnings,
    )


# ---------------------------------------------------------------- rendering


def _s(v: str) -> str:
    return json.dumps(v, ensure_ascii=False)


def _list(items: list[str]) -> str:
    if not items:
        return "[]"
    inner = ",\n".join(f"  {_s(x)}" for x in items)
    return "[\n" + inner + ",\n]"


def render(cfg: Config) -> str:
    """Render a commented config file. Used by init and adopt."""
    cmd_lines = []
    comments = {
        "install": "install dependencies",
        "dev": "run locally",
        "lint": "lint (part of check)",
        "typecheck": "type check (part of check)",
        "test": "run tests (part of check)",
        "format": "format the whole repo",
        "check": "leave empty to use scripts/check.sh",
    }
    for k in COMMAND_KEYS:
        cmd_lines.append(f"{k} = {_s(cfg.commands.get(k, ''))}  # {comments[k]}")
    fmt_lines = [f"{_s(k)} = {_s(v)}" for k, v in cfg.format.items()] or [
        '# "*.py" = "ruff format -q {file}"'
    ]
    model_lines = []
    for h, mapping in cfg.models.items():
        model_lines.append(f"[models.{h}]")
        model_lines.extend(f"{k} = {_s(v)}" for k, v in mapping.items())
        model_lines.append("")
    mcp_lines = []
    for name, server in cfg.mcp.items():
        mcp_lines.append(f"[mcp.servers.{_toml_key(name)}]")
        for k, v in server.items():
            mcp_lines.append(f"{k} = {_toml_value(v)}")
        mcp_lines.append("")
    if not mcp_lines:
        mcp_lines = [
            "# [mcp.servers.docs]",
            '# url = "https://mcp.context7.com/mcp"',
            '# headers = { CONTEXT7_API_KEY = "${CONTEXT7_API_KEY}" }',
            "# [mcp.servers.local-tool]",
            '# command = "npx"',
            '# args = ["-y", "some-mcp-server"]',
            "",
        ]
    harness_list = ", ".join(_s(h) for h in cfg.harnesses)
    modules = "\n".join(
        f"{k} = {str(cfg.modules.get(k, False)).lower()}  # {MODULES[k]}" for k in MODULES
    )
    return f"""# ContextPlate configuration. Edit this file, then run `ctxplate sync`.
# Canonical content lives in AGENTS.md and .agents/ (rules, skills, agents).
# Everything harness-specific (.claude/, .cursor/, .github/..., .codex/, .gemini/) is generated.
version = 1

# Which tools to generate files for: {", ".join(HARNESSES)}
# Any other AGENTS.md-aware tool works with no entry here.
harnesses = [{harness_list}]

[project]
name = {_s(cfg.name)}
description = {_s(cfg.description)}
preset = {_s(cfg.preset)}  # {", ".join(PRESETS)}

[modules]
{modules}

[commands]
# Rendered into AGENTS.md and scripts/check.sh. Empty values are omitted.
{chr(10).join(cmd_lines)}

[protect]
# Gitignore-style patterns. Last match wins; "!" re-includes.
no_read = {_list(cfg.no_read)}   # agents may not read (Claude permissions + Cursor/Copilot guard hook)
no_edit = {_list(cfg.no_edit)}   # agents may not edit (Claude permissions + guard hook)

[format]
# Auto-format after each agent edit (Claude + Cursor hooks). First matching glob wins. {{file}} = edited file.
{chr(10).join(fmt_lines)}

[context]
budget_tokens = {cfg.budget_tokens}  # `ctxplate doctor` warns when always-loaded context exceeds this
index = {_s(cfg.index)}  # AGENTS.md pointer list: compact (names), full (with descriptions), off

[hooks]
python = {_s(cfg.python)}  # interpreter for hook scripts; use "python" or "py" on Windows

# Neutral model tiers used in .agents/agents/*.md (model: fast | strong | inherit).
# Map a tier to a harness model id; unmapped tiers inherit the session model.
{chr(10).join(model_lines)}
# MCP servers, rendered into each harness's MCP config.
{chr(10).join(mcp_lines)}"""


def _toml_key(k: str) -> str:
    return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else _s(k)


def _toml_value(v) -> str:
    if isinstance(v, bool):
        return str(v).lower()
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{_toml_key(k)} = {_toml_value(x)}" for k, x in v.items()) + " }"
    return _s(str(v))


def set_harnesses(text: str, harnesses: list[str]) -> str:
    line = "harnesses = [" + ", ".join(_s(h) for h in harnesses) + "]"
    new, n = re.subn(r"(?m)^harnesses\s*=\s*\[[^\]]*\]", line, text, count=1)
    if n == 0:
        new = re.sub(r"(?m)^(version\s*=.*)$", r"\1\n" + line.replace("\\", "\\\\"), text, count=1)
    return new
