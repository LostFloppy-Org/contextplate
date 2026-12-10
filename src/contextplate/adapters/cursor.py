"""Cursor: reads AGENTS.md and .agents/skills natively.

Generates .cursor/rules/*.mdc (description, globs, alwaysApply),
.cursor/agents/*.md subagents, and .cursor/mcp.json.
"""

from __future__ import annotations

from .. import frontmatter
from ..writer import Output
from .base import Context, mcp_cursor, one_line


def mdc(r) -> str:
    # Cursor's own editor writes globs unquoted and comma-separated; match that.
    globs = ",".join(r.expanded_paths)
    head = (
        "---\n"
        f"description: {frontmatter.fmt_scalar(one_line(r.description))}\n"
        f"globs: {globs}\n"
        f"alwaysApply: {'true' if r.always else 'false'}\n"
        "---\n"
    )
    return head + "\n" + r.body.lstrip("\n")


def hooks_json(ctx: Context) -> dict:
    py = ctx.config.python
    hooks: dict = {
        "beforeReadFile": [{"command": f"{py} .agents/hooks/guard.py"}],
        "preToolUse": [{"command": f"{py} .agents/hooks/guard.py"}],
    }
    if ctx.config.format:
        hooks["afterFileEdit"] = [{"command": f"{py} .agents/hooks/format.py"}]
    return {"version": 1, "hooks": hooks}


def outputs(ctx: Context) -> list[Output]:
    outs = [
        Output(f".cursor/rules/{r.name}.mdc", content=mdc(r), owner="cursor") for r in ctx.rules
    ]
    for a in ctx.agents:
        meta: dict = {"name": a.name, "description": a.description}
        model = ctx.model_for("cursor", a.model)
        if model:
            meta["model"] = model
        if a.read_only:
            meta["readonly"] = True
        meta.update(a.overrides.get("cursor", {}))
        outs.append(
            Output(
                f".cursor/agents/{a.name}.md",
                content=frontmatter.compose(meta, a.body),
                owner="cursor",
            )
        )
    if ctx.config.module("hooks"):
        outs.append(
            Output(".cursor/hooks.json", strategy="json", data=hooks_json(ctx), owner="cursor")
        )
    if ctx.config.mcp:
        outs.append(
            Output(
                ".cursor/mcp.json",
                strategy="json",
                data={"mcpServers": {n: mcp_cursor(s) for n, s in ctx.config.mcp.items()}},
                owner="cursor",
            )
        )
    return outs
