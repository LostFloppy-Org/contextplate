"""`ctxplate doctor`: health checks for agent context."""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from . import writer
from .adapters import build_context, build_outputs
from .config import Config
from .model import PORTABLE_SKILL_KEYS, SKILL_NAME_RE

PLACEHOLDER = re.compile(r"<(?:Add|One sentence|Delete|[A-Z][a-z]+ [a-z])[^>\n]{2,}>")


@dataclass
class Report:
    items: list[tuple[str, str]] = field(default_factory=list)  # (level, message)

    def ok(self, msg: str) -> None:
        self.items.append(("ok", msg))

    def warn(self, msg: str) -> None:
        self.items.append(("warn", msg))

    def fail(self, msg: str) -> None:
        self.items.append(("fail", msg))

    def has(self, level: str) -> bool:
        return any(lvl == level for lvl, _ in self.items)


def estimate_tokens(text: str) -> int:
    return (len(text) + 3) // 4


def always_on_text(root: Path, cfg: Config, rules) -> str:
    parts = []
    agents = root / "AGENTS.md"
    if agents.exists():
        parts.append(agents.read_text(encoding="utf-8"))
    claude = root / "CLAUDE.md"
    if "claude" in cfg.harnesses and claude.exists():
        text = claude.read_text(encoding="utf-8")
        parts.append("\n".join(line for line in text.splitlines() if not line.startswith("@")))
    parts.extend(r.body for r in rules if r.always)
    return re.sub(r"<!--.*?-->", "", "\n".join(parts), flags=re.S)


def run(root: Path, cfg: Config) -> Report:
    rep = Report()
    for w in cfg.warnings:
        rep.warn(f"config: {w}")

    if not (root / "AGENTS.md").exists():
        rep.fail("AGENTS.md is missing. Run `ctxplate sync` or create it.")

    try:
        ctx = build_context(root, cfg)
    except ValueError as e:
        rep.fail(str(e))
        return rep

    # drift
    try:
        result = writer.sync(root, build_outputs(ctx), dry_run=True)
    except ValueError as e:
        rep.fail(f"cannot render outputs: {e}")
        result = None
    if result is not None:
        pending = [a for a in result.actions if a.kind in ("create", "update", "delete")]
        conflicts = [a for a in result.actions if a.kind == "conflict"]
        if pending:
            rep.warn(f"{len(pending)} generated file(s) out of date. Run `ctxplate sync`.")
        if conflicts:
            rep.warn(
                "edited generated files: "
                + ", ".join(a.path for a in conflicts)
                + ". Move the change into .agents/, then `ctxplate sync --force`."
            )
        if not pending and not conflicts:
            rep.ok("generated files are in sync")
    for w in ctx.warnings:
        rep.warn(w)

    # budget
    tokens = estimate_tokens(always_on_text(root, cfg, ctx.rules))
    if tokens > cfg.budget_tokens:
        rep.warn(
            f"always-loaded context is about {tokens} tokens (budget {cfg.budget_tokens}). Move detail into rules, skills, or docs."
        )
    else:
        rep.ok(f"always-loaded context is about {tokens} tokens (budget {cfg.budget_tokens})")

    # placeholders
    for rel in ("AGENTS.md", "docs/architecture.md", "docs/glossary.md"):
        p = root / rel
        if p.exists():
            hits = PLACEHOLDER.findall(p.read_text(encoding="utf-8"))
            if hits:
                rep.warn(f"{rel} has {len(hits)} unfilled placeholder(s), e.g. {hits[0][:60]}")

    # skills
    for s in ctx.skills:
        where = f".agents/skills/{s.dir.name}"
        if not SKILL_NAME_RE.match(s.name) or len(s.name) > 64:
            rep.fail(
                f"{where}: skill name `{s.name}` must be lowercase letters, digits, and hyphens (max 64)"
            )
        if s.name != s.dir.name:
            rep.warn(
                f"{where}: name `{s.name}` differs from its folder name; some tools require them to match"
            )
        if not s.description:
            rep.fail(
                f"{where}: missing description (agents use it to decide when to load the skill)"
            )
        elif len(s.description) > 1024:
            rep.warn(f"{where}: description is over 1024 characters")
        extra = sorted(set(s.meta) - PORTABLE_SKILL_KEYS)
        if extra:
            rep.warn(
                f"{where}: non-portable frontmatter {extra}; put tool-specific hints under `metadata`"
            )

    for a in ctx.agents:
        if not a.description:
            rep.fail(f"{a.source}: missing description")
        if a.model not in ("inherit", "fast", "strong"):
            rep.warn(
                f"{a.source}: model `{a.model}` is not a neutral tier; use fast, strong, or inherit, or set `<harness>.model`"
            )

    for r in ctx.rules:
        if r.always:
            rep.warn(
                f"{r.source}: has no `paths`, so it loads every session; consider moving it into AGENTS.md or scoping it"
            )

    if (
        cfg.module("hooks")
        and any(h in cfg.harnesses for h in ("claude", "cursor", "copilot"))
        and not shutil.which(cfg.python)
    ):
        rep.warn(f"hook interpreter `{cfg.python}` not found on PATH; set [hooks].python")

    if not rep.has("warn") and not rep.has("fail"):
        rep.ok("no issues found")
    return rep
