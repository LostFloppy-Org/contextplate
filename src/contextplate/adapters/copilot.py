"""GitHub Copilot: reads AGENTS.md and .agents/skills natively.

Generates path-scoped .github/instructions/*.instructions.md (applyTo),
custom agents in .github/agents/*.agent.md, and shares .mcp.json.
"""

from __future__ import annotations

import json

from .. import frontmatter
from ..writer import Output
from .base import Context, mcp_claude, one_line

TOOLS = {"read": "read", "search": "search", "web": "web", "shell": "execute", "edit": "edit"}


def instructions(r) -> str:
    apply_to = ",".join(r.expanded_paths) if r.paths else "**"
    head = f"---\napplyTo: {json.dumps(apply_to)}\ndescription: {json.dumps(one_line(r.description))}\n---\n"
    return head + "\n" + r.body.lstrip("\n")


def hooks_json(ctx: Context) -> str:
    py = ctx.config.python
    data = {
        "version": 1,
        "hooks": {
            "preToolUse": [
                {
                    "type": "command",
                    "command": f"{py} .agents/hooks/guard.py",
                }
            ]
        },
    }
    return json.dumps(data, indent=2) + "\n"


def outputs(ctx: Context) -> list[Output]:
    outs = [
        Output(
            f".github/instructions/{r.name}.instructions.md",
            content=instructions(r),
            owner="copilot",
        )
        for r in ctx.rules
    ]
    for a in ctx.agents:
        meta: dict = {"name": a.name, "description": a.description}
        if a.tools is not None:
            meta["tools"] = [TOOLS[t] for t in a.tools]
        model = ctx.model_for("copilot", a.model)
        if model:
            meta["model"] = model
        meta.update(a.overrides.get("copilot", {}))
        outs.append(
            Output(
                f".github/agents/{a.name}.agent.md",
                content=frontmatter.compose(meta, a.body),
                owner="copilot",
            )
        )
    if ctx.config.module("hooks"):
        outs.append(
            Output(
                ".github/hooks/contextplate.json",
                content=hooks_json(ctx),
                owner="copilot",
            )
        )
    if ctx.config.mcp:
        outs.append(
            Output(
                ".mcp.json",
                strategy="json",
                data={"mcpServers": {n: mcp_claude(s) for n, s in ctx.config.mcp.items()}},
                owner="copilot",
            )
        )
    return outs
