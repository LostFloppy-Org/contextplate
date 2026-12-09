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
    try:
        return p.relative_to(root).as_posix()
    except ValueError:
        return p.as_posix()


def _content_dirs(
    root: Path, pack_roots: tuple[Path, ...] | list[Path], kind: str
) -> list[tuple[Path, Path]]:
    """Return (content_dir, base_root) pairs in layering order: packs first, then repo."""
    dirs: list[tuple[Path, Path]] = []
    for pack in pack_roots:
        for candidate in (pack / ".agents" / kind, pack / kind):
            if candidate.is_dir():
                dirs.append((candidate, pack))
                break
    repo_dir = root / ".agents" / kind
    if repo_dir.is_dir():
        dirs.append((repo_dir, root))
    return dirs


def load_rules(root: Path, pack_roots: tuple[Path, ...] | list[Path] = ()) -> list[Rule]:
    by_name: dict[str, Rule] = {}
    for base, owner_root in _content_dirs(root, pack_roots, "rules"):
        for f in sorted(base.rglob("*.md")):
            text = f.read_text(encoding="utf-8")
            try:
                meta, body = frontmatter.split(text)
            except frontmatter.FrontmatterError as e:
                raise ContentError(f"{_rel(f, owner_root)}: {e}") from e
            meta = meta or {}
            paths = meta.get("paths") or []
            if isinstance(paths, str):
                paths = [p.strip() for p in paths.split(",") if p.strip()]
            name = f.relative_to(base).with_suffix("").as_posix().replace("/", "-")
            desc = str(meta.get("description") or _first_heading(body) or name)
            src = (
                _rel(f, root) if owner_root == root else f"{owner_root.name}/{_rel(f, owner_root)}"
            )
            by_name[name] = Rule(
                name=name,
                description=desc,
                paths=[str(p) for p in paths],
                body=body,
                source=src,
            )
    return list(by_name.values())


def load_skills(root: Path, pack_roots: tuple[Path, ...] | list[Path] = ()) -> list[Skill]:
    by_name: dict[str, Skill] = {}
    for base, owner_root in _content_dirs(root, pack_roots, "skills"):
        for d in sorted(p for p in base.iterdir() if p.is_dir()):
            f = d / "SKILL.md"
            if not f.exists():
                continue
            try:
                meta, body = frontmatter.split(f.read_text(encoding="utf-8"))
            except frontmatter.FrontmatterError as e:
                raise ContentError(f"{_rel(f, owner_root)}: {e}") from e
            meta = meta or {}
            files = sorted(
                p.relative_to(d) for p in d.rglob("*") if p.is_file() and p.name != "SKILL.md"
            )
            name = str(meta.get("name") or d.name)
            by_name[name] = Skill(name=name, dir=d, meta=meta, body=body, files=files)
    return list(by_name.values())


def load_agents(root: Path, pack_roots: tuple[Path, ...] | list[Path] = ()) -> list[Agent]:
    by_name: dict[str, Agent] = {}
    for base, owner_root in _content_dirs(root, pack_roots, "agents"):
        for f in sorted(base.glob("*.md")):
            try:
                meta, body = frontmatter.split(f.read_text(encoding="utf-8"))
            except frontmatter.FrontmatterError as e:
                raise ContentError(f"{_rel(f, owner_root)}: {e}") from e
            meta = meta or {}
            tools = meta.get("tools")
            if isinstance(tools, str):
                tools = [t.strip() for t in tools.split(",") if t.strip()]
            if tools is not None:
                unknown = [t for t in tools if t not in NEUTRAL_TOOLS]
                if unknown:
                    raise ContentError(
                        f"{_rel(f, owner_root)}: unknown tools {unknown}; use {', '.join(NEUTRAL_TOOLS)}"
                    )
            model = str(meta.get("model") or "inherit")
            overrides: dict[str, dict] = {}
            for k, v in meta.items():
                if "." in k:
                    h, _, key = k.partition(".")
                    overrides.setdefault(h, {})[key] = v
            name = str(meta.get("name") or f.stem)
            src = (
                _rel(f, root) if owner_root == root else f"{owner_root.name}/{_rel(f, owner_root)}"
            )
            by_name[name] = Agent(
                name=name,
                description=str(meta.get("description") or ""),
                tools=tools,
                model=model,
                body=body,
                overrides=overrides,
                source=src,
            )
    return list(by_name.values())


def _first_heading(body: str) -> str:
    for line in body.splitlines():
        if line.startswith("#"):
            return line.lstrip("#").strip()
    return ""
