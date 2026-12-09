"""Harness adapters. Each turns canonical content into one tool's native files.

To add a harness: create a module with `outputs(ctx) -> list[Output]`, register
it in ADAPTERS, add it to config.HARNESSES, and document it in docs/harnesses.md.
"""

from __future__ import annotations

from pathlib import Path

from ..config import Config
from ..model import load_agents, load_rules, load_skills
from ..writer import Output
from . import aider, claude, codex, copilot, core, cursor, gemini
from .base import Context

ADAPTERS = {
    "claude": claude.outputs,
    "codex": codex.outputs,
    "copilot": copilot.outputs,
    "cursor": cursor.outputs,
    "gemini": gemini.outputs,
    "aider": aider.outputs,
}


def build_context(root: Path, cfg: Config) -> Context:
    return Context(
        root=root,
        config=cfg,
        rules=load_rules(root, cfg.pack_roots),
        skills=load_skills(root, cfg.pack_roots),
        agents=load_agents(root, cfg.pack_roots),
    )


def build_outputs(ctx: Context) -> list[Output]:
    outs = core.outputs(ctx)
    for h in ctx.config.harnesses:
        outs.extend(ADAPTERS[h](ctx))
    if ctx.config.module("hooks"):
        owned = [o.path for o in outs if o.strategy == "owned"]
        outs.extend(core.hooks_runtime(ctx, owned))
    if ctx.config.preset == "node" or (ctx.root / ".prettierignore").exists():
        outs.append(
            core.formatter_ignore(
                ".prettierignore", [o.path for o in outs if o.strategy == "owned"]
            )
        )
    return outs
