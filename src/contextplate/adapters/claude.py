"""Claude Code: CLAUDE.md, .claude/{rules,skills,agents,settings.json}, .mcp.json."""

from __future__ import annotations

import re

from .. import frontmatter
from ..writer import Output
from .base import Context, mcp_claude

TOOLS = {
    "read": ["Read"],
    "search": ["Grep", "Glob"],
    "web": ["WebSearch", "WebFetch"],
    "shell": ["Bash"],
    "edit": ["Edit", "Write"],
}
SETTINGS_SCHEMA = "https://json.schemastore.org/claude-code-settings.json"


def _perm_path(p: str) -> str:
    neg = p.startswith("!")
    core = p[1:] if neg else p
    if "/" in core.rstrip("/"):
        if core.startswith("./"):
            core = core[2:]
        core = "./" + core.lstrip("/")
    return ("!" if neg else "") + core


def claude_md_block(ctx: Context) -> str:
    cfg = ctx.config
    lines = ["@AGENTS.md", "", "## Claude Code notes", ""]
    if cfg.module("hooks"):
        snap = "git state" + (", `work/handoff.md`, and active plans" if cfg.module("work") else "")
        lines.append(
            f"- A session snapshot ({snap}) is injected at start, after `/clear`, and after compaction."
        )
        lines.append(
            "- Edits to protected and generated files are blocked by a hook; edit the source in `.agents/` instead."
        )
    if ctx.skills:
        lines.append("- Skills: " + ", ".join(f"`/{s.name}`" for s in ctx.skills) + ".")
    if ctx.agents:
        lines.append(
            "- Subagents: "
            + ", ".join(f"`{a.name}`" for a in ctx.agents)
            + ". Delegate noisy work (test runs, broad searches, reviews) so only summaries return."
        )
    return "\n".join(lines)


def skill_meta(skill) -> dict:
    meta: dict = {"name": skill.name, "description": skill.description}
    md = dict(skill.meta.get("metadata") or {})
    if str(md.pop("invocation", "")).lower() == "manual":
        meta["disable-model-invocation"] = True
    if "argument-hint" in md:
        meta["argument-hint"] = md.pop("argument-hint")
    for k in list(md):
        if k.startswith("claude-"):
            v = md.pop(k)
            if isinstance(v, str) and v.lower() in ("true", "false"):
                v = (
                    v.lower() == "true"
                )  # metadata values are strings by spec; Claude wants booleans
            meta[k[len("claude-") :]] = v
    for k in ("allowed-tools", "license", "compatibility"):
        if k in skill.meta:
            meta[k] = skill.meta[k]
    if md:
        meta["metadata"] = md
    return meta


def settings(ctx: Context) -> dict:
    cfg = ctx.config
    deny = [f"Read({_perm_path(p)})" for p in cfg.no_read] + [
        f"Edit({_perm_path(p)})" for p in cfg.no_edit
    ]
    data: dict = {"$schema": SETTINGS_SCHEMA, "permissions": {"deny": deny}}
    check = cfg.check_command
    if check and re.fullmatch(r"[\w./-]+(?: [\w./=-]+)*", check):
        data["permissions"]["allow"] = [f"Bash({check})", f"Bash({check} *)"]
    if cfg.module("hooks"):
        py = cfg.python

        def cmd(script: str) -> dict:
            return {
                "type": "command",
                "command": f'{py} "$CLAUDE_PROJECT_DIR/.agents/hooks/{script}"',
            }

        hooks = {
            "SessionStart": [
                {"matcher": "startup|clear|compact", "hooks": [cmd("session_context.py")]}
            ],
            "PreToolUse": [
                {"matcher": "Edit|Write|MultiEdit|NotebookEdit", "hooks": [cmd("guard.py")]}
            ],
        }
        if cfg.format:
            hooks["PostToolUse"] = [
                {"matcher": "Edit|Write|MultiEdit", "hooks": [cmd("format.py")]}
            ]
        data["hooks"] = hooks
    return data


def outputs(ctx: Context) -> list[Output]:
    cfg = ctx.config
    outs = [
        Output(
            "CLAUDE.md",
            strategy="block",
            block_id="claude",
            content=claude_md_block(ctx),
            position="top",
            owner="claude",
        )
    ]

    for r in ctx.rules:
        body = r.body.lstrip("\n")
        content = frontmatter.compose({"paths": r.expanded_paths}, body) if not r.always else body
        outs.append(Output(f".claude/rules/{r.name}.md", content=content, owner="claude"))

    for s in ctx.skills:
        outs.append(
            Output(
                f".claude/skills/{s.name}/SKILL.md",
                content=frontmatter.compose(skill_meta(s), s.body),
                owner="claude",
            )
        )
        for rel in s.files:
            try:
                text = (s.dir / rel).read_text(encoding="utf-8")
            except UnicodeDecodeError:
                ctx.warnings.append(
                    f"skipped binary file {s.dir.name}/{rel.as_posix()} for Claude skills"
                )
                continue
            outs.append(
                Output(
                    f".claude/skills/{s.name}/{rel.as_posix()}",
                    content=text,
                    executable=rel.suffix in (".sh", ".py"),
                    owner="claude",
                )
            )

    for a in ctx.agents:
        meta: dict = {"name": a.name, "description": a.description}
        if a.tools is not None:
            meta["tools"] = ", ".join(t for tool in a.tools for t in TOOLS[tool])
        model = ctx.model_for("claude", a.model)
        if model:
            meta["model"] = model
        meta.update(a.overrides.get("claude", {}))
        outs.append(
            Output(
                f".claude/agents/{a.name}.md",
                content=frontmatter.compose(meta, a.body),
                owner="claude",
            )
        )

    outs.append(
        Output(".claude/settings.json", strategy="json", data=settings(ctx), owner="claude")
    )
    if cfg.mcp:
        outs.append(
            Output(
                ".mcp.json",
                strategy="json",
                data={"mcpServers": {n: mcp_claude(s) for n, s in cfg.mcp.items()}},
                owner="claude",
            )
        )
    return outs
