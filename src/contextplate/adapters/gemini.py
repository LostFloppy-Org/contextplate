"""Gemini CLI: point context.fileName at AGENTS.md; skills come from .agents/skills.

Generates .gemini/settings.json (merged) and .gemini/agents/*.md subagents.
"""

from __future__ import annotations

from .. import frontmatter
from ..writer import Output
from .base import Context, mcp_gemini


def outputs(ctx: Context) -> list[Output]:
    data: dict = {"context": {"fileName": ["AGENTS.md", "GEMINI.md"]}}
    if ctx.config.mcp:
        data["mcpServers"] = {n: mcp_gemini(s) for n, s in ctx.config.mcp.items()}
    outs = [Output(".gemini/settings.json", strategy="json", data=data, owner="gemini")]
    for a in ctx.agents:
        meta: dict = {"name": a.name, "description": a.description}
        model = ctx.model_for("gemini", a.model)
        if model:
            meta["model"] = model
        meta.update(a.overrides.get("gemini", {}))
        outs.append(
            Output(
                f".gemini/agents/{a.name}.md",
                content=frontmatter.compose(meta, a.body),
                owner="gemini",
            )
        )
    return outs
