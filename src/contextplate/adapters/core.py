"""Harness-neutral outputs: AGENTS.md blocks, .gitignore, check script, hook runtime."""

from __future__ import annotations

import json
from importlib import resources

from ..writer import Output
from .base import Context, one_line

COMMAND_LABELS = [
    ("install", "Install"),
    ("dev", "Run locally"),
    ("check", "Check everything (lint, types, tests)"),
    ("lint", "Lint"),
    ("typecheck", "Type check"),
    ("test", "Test"),
    ("format", "Format"),
]


def template(*parts: str) -> str:
    return resources.files("contextplate").joinpath("templates", *parts).read_text(encoding="utf-8")


def _shell_quote(s: str) -> str:
    return "'" + s.replace("'", "'\\''") + "'"


def commands_block(ctx: Context) -> str:
    cfg = ctx.config
    cmds = dict(cfg.commands)
    cmds["check"] = cfg.check_command
    lines = ["## Commands", ""]
    for key, label in COMMAND_LABELS:
        if cmds.get(key):
            lines.append(f"- {label}: `{cmds[key]}`")
    if len(lines) == 2:
        lines.append(
            "- None configured yet. Add them under `[commands]` in `.agents/contextplate.toml`, then run `ctxplate sync`."
        )
    return "\n".join(lines)


def _paths_hint(paths: list[str]) -> str:
    shown = ", ".join(f"`{p}`" for p in paths[:3])
    return shown + (", ..." if len(paths) > 3 else "")


def index_block(ctx: Context) -> str:
    """Pointers for tools without native rules, skills, or subagents.

    compact (default): names and paths only, because tools with native support
    already inject skill and role descriptions. full: include descriptions.
    """
    cfg = ctx.config
    full = cfg.index == "full"
    lines = ["## Load on demand", "", "Read only what your task needs.", ""]
    for r in ctx.rules:
        if r.always:
            lines.append(f"- Always follow `{r.source}`.")
        else:
            lines.append(f"- `{r.source}` when working on {_paths_hint(r.expanded_paths)}")
    if ctx.skills:
        if full:
            lines.append("- Skills (`.agents/skills/<name>/SKILL.md`):")
            lines.extend(f"  - `{s.name}`: {one_line(s.description)}" for s in ctx.skills)
        else:
            lines.append(
                "- Skills (`.agents/skills/<name>/SKILL.md`): "
                + ", ".join(f"`{s.name}`" for s in ctx.skills)
            )
    if ctx.agents:
        if full:
            lines.append(
                "- Roles to delegate to (`.agents/agents/<name>.md`; without subagents, follow the file yourself):"
            )
            lines.extend(f"  - `{a.name}`: {one_line(a.description)}" for a in ctx.agents)
        else:
            lines.append(
                "- Roles to delegate to (`.agents/agents/<name>.md`; without subagents, follow the file yourself): "
                + ", ".join(f"`{a.name}`" for a in ctx.agents)
            )
    docs = [
        f"`{p}`"
        for p in ("docs/architecture.md", "docs/glossary.md", "docs/decisions/")
        if (ctx.root / p).exists()
    ]
    if docs:
        lines.append("- Docs: " + ", ".join(docs))
    if cfg.harnesses:
        lines.append(
            "- Per-tool files (`.claude/`, `.cursor/`, `.github/instructions/`, ...) are generated: edit `.agents/`, then run `ctxplate sync`."
        )
    return "\n".join(lines)


def gitignore_block(ctx: Context) -> str:
    cfg = ctx.config
    lines = ["# secrets", ".env", ".env.*", "!.env.example"]
    if "claude" in cfg.harnesses:
        lines += [
            "# personal agent settings",
            "CLAUDE.local.md",
            ".claude/settings.local.json",
            ".claude/agent-memory-local/",
            ".claude/worktrees/",
        ]
    if cfg.module("work"):
        lines += ["# throwaway agent files", "work/scratch/*", "!work/scratch/.gitkeep"]
    if cfg.module("ai_app"):
        lines += [
            "# AI app data and eval outputs",
            "data/raw/*",
            "!data/raw/.gitkeep",
            "data/processed/",
            "evals/results/*",
            "!evals/results/.gitkeep",
        ]
    return "\n".join(lines)


def check_script(ctx: Context) -> str:
    cfg = ctx.config
    steps = [(k, cfg.commands[k]) for k in ("lint", "typecheck", "test") if cfg.commands.get(k)]
    step_lines = "\n".join(f"step {k} {_shell_quote(v)}" for k, v in steps)
    if not step_lines:
        step_lines = 'echo "No checks configured. Set [commands] lint, typecheck, test in .agents/contextplate.toml, then run ctxplate sync."'
    return template("check.sh").replace("{{steps}}", step_lines)


def hooks_runtime(ctx: Context, owned_paths: list[str]) -> list[Output]:
    cfg = ctx.config
    outs = [
        Output(f".agents/hooks/{name}", content=template("hooks", name), executable=True)
        for name in ("guard.py", "session_context.py", "format.py")
    ]
    session = {"max_lines": 40}
    if cfg.module("work"):
        session.update({"handoff": "work/handoff.md", "plans": "work/plans"})
    hook_cfg = {
        "no_read": cfg.no_read,
        "no_edit": cfg.no_edit,
        "generated": sorted(
            set(owned_paths) | {o.path for o in outs} | {".agents/hooks/config.json"}
        ),
        "format": cfg.format,
        "session": session,
    }
    outs.append(Output(".agents/hooks/config.json", content=json.dumps(hook_cfg, indent=2) + "\n"))
    return outs


def generated_prefixes(owned_paths: list[str]) -> list[str]:
    """Collapse owned output paths into directory prefixes for ignore files."""
    out: list[str] = []
    for p in sorted(owned_paths):
        parts = p.split("/")
        entry = "/".join(parts[:2]) + "/" if len(parts) > 2 else p
        if entry not in out:
            out.append(entry)
    return out


def formatter_ignore(path: str, owned_paths: list[str]) -> Output:
    body = "# files generated by ctxplate (formatting them only creates drift)\n" + "\n".join(
        generated_prefixes(owned_paths)
    )
    return Output(path, strategy="block", block_id="generated", content=body)


def pack_outputs(ctx: Context) -> list[Output]:
    """Materialize inherited pack rules, skills, and agents into .agents/ as owned outputs."""
    outs: list[Output] = []
    for r in ctx.rules:
        if r.from_pack:
            outs.append(Output(f".agents/rules/{r.name}.md", content=r.raw_text, owner="pack"))
    for s in ctx.skills:
        if not s.from_pack:
            continue
        skill_md = (s.dir / "SKILL.md").read_text(encoding="utf-8")
        outs.append(Output(f".agents/skills/{s.dir.name}/SKILL.md", content=skill_md, owner="pack"))
        for rel in s.files:
            try:
                text = (s.dir / rel).read_text(encoding="utf-8")
            except UnicodeDecodeError:
                ctx.warnings.append(
                    f"skipped binary file {s.dir.name}/{rel.as_posix()} from inherited pack skill"
                )
                continue
            outs.append(
                Output(
                    f".agents/skills/{s.dir.name}/{rel.as_posix()}",
                    content=text,
                    executable=rel.suffix in (".sh", ".py"),
                    owner="pack",
                )
            )
    for a in ctx.agents:
        if a.from_pack:
            outs.append(Output(f".agents/agents/{a.name}.md", content=a.raw_text, owner="pack"))
    return outs


def outputs(ctx: Context) -> list[Output]:
    cfg = ctx.config
    outs = pack_outputs(ctx)
    outs.append(
        Output(
            "AGENTS.md",
            strategy="block",
            block_id="commands",
            content=commands_block(ctx),
            position="bottom",
        )
    )
    if cfg.index != "off":
        outs.append(
            Output(
                "AGENTS.md",
                strategy="block",
                block_id="index",
                content=index_block(ctx),
                position="bottom",
            )
        )
    outs += [
        Output(".gitignore", strategy="block", block_id="agents", content=gitignore_block(ctx)),
    ]
    if cfg.module("check_script"):
        outs.append(Output("scripts/check.sh", content=check_script(ctx), executable=True))
    return outs
