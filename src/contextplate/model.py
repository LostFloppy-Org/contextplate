"""Load canonical, harness-neutral content from .agents/."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import frontmatter
from .globs import expand_braces

NEUTRAL_TOOLS = ("read", "search", "web", "shell", "edit")
MODEL_TIERS = ("inherit", "fast", "strong")
SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
# Agent Skills spec fields allowed at top level of SKILL.md for portability.
PORTABLE_SKILL_KEYS = {
    "name",
    "description",
    "license",
    "compatibility",
    "metadata",
    "allowed-tools",
}


@dataclass
class Rule:
    name: str
    description: str
    paths: list[str]
    body: str
    source: str

    @property
    def always(self) -> bool:
        return not self.paths

    @property
    def expanded_paths(self) -> list[str]:
        out: list[str] = []
        for p in self.paths:
            for x in expand_braces(p):
                if x not in out:
                    out.append(x)
        return out


@dataclass
class Skill:
    name: str
    dir: Path
    meta: dict
    body: str
    files: list[Path] = field(default_factory=list)  # supporting files, relative to dir

    @property
    def description(self) -> str:
        return str(self.meta.get("description", ""))

    def neutral(self, key: str, default=None):
        """Neutral, harness-agnostic hints live in `metadata` (Agent Skills spec)."""
        md = self.meta.get("metadata") or {}
        return md.get(key, default)


@dataclass
class Agent:
    name: str
    description: str
    tools: list[str] | None
    model: str
    body: str
    overrides: dict[str, dict]  # harness -> {key: value}, from "claude.memory: project" style keys
    source: str

    @property
    def read_only(self) -> bool:
        return self.tools is not None and "edit" not in self.tools and "shell" not in self.tools


class ContentError(ValueError):
    pass


def _rel(p: Path, root: Path) -> str:
    return p.relative_to(root).as_posix()


def load_rules(root: Path) -> list[Rule]:
    base = root / ".agents" / "rules"
    rules: list[Rule] = []
    if not base.is_dir():
        return rules
    for f in sorted(base.rglob("*.md")):
        text = f.read_text(encoding="utf-8")
        try:
            meta, body = frontmatter.split(text)
        except frontmatter.FrontmatterError as e:
            raise ContentError(f"{_rel(f, root)}: {e}") from e
        meta = meta or {}
        paths = meta.get("paths") or []
        if isinstance(paths, str):
            paths = [p.strip() for p in paths.split(",") if p.strip()]
        name = f.relative_to(base).with_suffix("").as_posix().replace("/", "-")
        desc = str(meta.get("description") or _first_heading(body) or name)
        rules.append(
            Rule(
                name=name,
                description=desc,
                paths=[str(p) for p in paths],
                body=body,
                source=_rel(f, root),
            )
        )
    return rules


def load_skills(root: Path) -> list[Skill]:
    base = root / ".agents" / "skills"
    skills: list[Skill] = []
    if not base.is_dir():
        return skills
    for d in sorted(p for p in base.iterdir() if p.is_dir()):
        f = d / "SKILL.md"
        if not f.exists():
            continue
        try:
            meta, body = frontmatter.split(f.read_text(encoding="utf-8"))
        except frontmatter.FrontmatterError as e:
            raise ContentError(f"{_rel(f, root)}: {e}") from e
        meta = meta or {}
        files = sorted(
            p.relative_to(d) for p in d.rglob("*") if p.is_file() and p.name != "SKILL.md"
        )
        skills.append(
            Skill(name=str(meta.get("name") or d.name), dir=d, meta=meta, body=body, files=files)
        )
    return skills


def load_agents(root: Path) -> list[Agent]:
    base = root / ".agents" / "agents"
    agents: list[Agent] = []
    if not base.is_dir():
        return agents
    for f in sorted(base.glob("*.md")):
        try:
            meta, body = frontmatter.split(f.read_text(encoding="utf-8"))
        except frontmatter.FrontmatterError as e:
            raise ContentError(f"{_rel(f, root)}: {e}") from e
        meta = meta or {}
        tools = meta.get("tools")
        if isinstance(tools, str):
            tools = [t.strip() for t in tools.split(",") if t.strip()]
        if tools is not None:
            unknown = [t for t in tools if t not in NEUTRAL_TOOLS]
            if unknown:
                raise ContentError(
                    f"{_rel(f, root)}: unknown tools {unknown}; use {', '.join(NEUTRAL_TOOLS)}"
                )
        model = str(meta.get("model") or "inherit")
        overrides: dict[str, dict] = {}
        for k, v in meta.items():
            if "." in k:
                h, _, key = k.partition(".")
                overrides.setdefault(h, {})[key] = v
        agents.append(
            Agent(
                name=str(meta.get("name") or f.stem),
                description=str(meta.get("description") or ""),
                tools=tools,
                model=model,
                body=body,
                overrides=overrides,
                source=_rel(f, root),
            )
        )
    return agents


def _first_heading(body: str) -> str:
    for line in body.splitlines():
        if line.startswith("#"):
            return line.lstrip("#").strip()
    return ""
