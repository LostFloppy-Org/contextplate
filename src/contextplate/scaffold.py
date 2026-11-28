"""Canonical starter content written by `init` (and by `adopt` for missing pieces).

These files belong to the user after creation. contextplate never overwrites them.
"""

from __future__ import annotations

import datetime as _dt
from importlib import resources

from . import frontmatter
from .config import Config
from .presets import PRESETS

GITKEEP = ""


def _tmpl_root():
    return resources.files("contextplate").joinpath("templates", "scaffold")


def _walk(trav, prefix=""):
    for entry in sorted(trav.iterdir(), key=lambda e: e.name):
        rel = f"{prefix}{entry.name}"
        if entry.is_dir():
            yield from _walk(entry, rel + "/")
        else:
            yield rel, entry.read_text(encoding="utf-8")


def _templates() -> dict[str, str]:
    return dict(_walk(_tmpl_root()))


def layout_lines(cfg: Config) -> str:
    lines = [
        "- `.agents/`: agent sources (rules, skills, roles, hooks) and `contextplate.toml`. Per-tool files are generated from here."
    ]
    if cfg.module("docs"):
        lines.append("- `docs/`: reference (`architecture.md`, `glossary.md`, `decisions/`).")
    if cfg.module("work"):
        lines.append(
            "- `work/`: session state (`handoff.md`, `plans/`; `scratch/` is throwaway and gitignored)."
        )
    if cfg.module("check_script"):
        lines.append(
            "- `scripts/`: deterministic tooling. Prefer running a script over improvising commands."
        )
    if cfg.module("ai_app"):
        lines.append(
            "- `prompts/`, `evals/`, `data/`: assets for LLM features (see each folder's README)."
        )
    lines.append("- <Add your source and test folders, one line each.>")
    return "\n".join(lines)


def workflow_lines(cfg: Config) -> str:
    steps = []
    if cfg.module("work"):
        steps.append("Read `work/handoff.md` for current state.")
        steps.append(
            "For multi-step work, write a plan in `work/plans/` first (`plan-task` skill)."
        )
    steps.append(
        'Work in small steps. Run the "Check everything" command before calling a task done.'
    )
    if cfg.module("docs"):
        steps.append("Record non-obvious decisions in `docs/decisions/` (`adr` skill).")
    if cfg.module("work"):
        steps.append("Before ending a session, update `work/handoff.md` (`handoff` skill).")
    return "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1))


def _rule(description: str, paths: list[str], title: str, bullets: list[str]) -> str:
    body = f"# {title}\n\n" + "\n".join(f"- {b}" for b in bullets) + "\n"
    return frontmatter.compose({"description": description, "paths": paths}, body)


def starter_rules(cfg: Config) -> dict[str, str]:
    p = PRESETS[cfg.preset]
    source = _rule(
        "Source code conventions",
        p["source_paths"],
        "Source code rules",
        [
            "Follow the existing pattern in the nearest sibling file before inventing a new one.",
            "Public functions get a one-line docstring that states intent, not mechanics.",
            "Fail loudly at boundaries. Never swallow errors silently.",
            "No new dependency without asking. Prefer the standard library.",
            *p["source_rules"],
            "<Add stack-specific rules here. Delete this line when done.>",
        ],
    )
    tests = _rule(
        "Test conventions",
        p["test_paths"],
        "Test rules",
        [
            "One behavior per test. Name tests after the behavior, not the function.",
            "Arrange, act, assert, separated by blank lines.",
            "No network or real clock in unit tests. Use fixtures and fakes.",
            "Never weaken or delete an assertion to make a test pass. Fix the code or ask.",
            "Run the narrowest test first, then the full check.",
            *p["test_rules"],
        ],
    )
    return {".agents/rules/source.md": source, ".agents/rules/tests.md": tests}


def canonical_files(cfg: Config) -> dict[str, str]:
    t = _templates()
    subs = {
        "{{name}}": cfg.name,
        "{{description}}": cfg.description
        or "<One sentence: what this project does and who it is for.>",
        "{{layout}}": layout_lines(cfg),
        "{{workflow}}": workflow_lines(cfg),
        "{{date}}": _dt.date.today().isoformat(),
    }

    def render(s: str) -> str:
        for k, v in subs.items():
            s = s.replace(k, v)
        return s

    files: dict[str, str] = {"AGENTS.md": render(t["AGENTS.md"])}
    files.update(starter_rules(cfg))
    for name in ("researcher", "test-runner", "reviewer"):
        files[f".agents/agents/{name}.md"] = t[f"agents/agents/{name}.md"]

    if cfg.module("docs"):
        files[".agents/rules/docs.md"] = t["agents/rules/docs.md"]
        for rel in (
            "architecture.md",
            "glossary.md",
            "agent-context.md",
            "decisions/0001-record-architecture-decisions.md",
        ):
            files[f"docs/{rel}"] = render(t[f"docs/{rel}"])
        files[".agents/skills/adr/SKILL.md"] = t["agents/skills/adr/SKILL.md"]
        files[".agents/skills/adr/template.md"] = t["agents/skills/adr/template.md"]

    if cfg.module("work"):
        files["work/handoff.md"] = t["work/handoff.md"]
        files["work/plans/.gitkeep"] = GITKEEP
        files["work/scratch/.gitkeep"] = GITKEEP
        files[".agents/skills/plan-task/SKILL.md"] = t["agents/skills/plan-task/SKILL.md"]
        files[".agents/skills/plan-task/template.md"] = t["agents/skills/plan-task/template.md"]
        files[".agents/skills/handoff/SKILL.md"] = t["agents/skills/handoff/SKILL.md"]

    if cfg.module("ai_app"):
        files[".agents/rules/ai-assets.md"] = t["agents/rules/ai-assets.md"]
        files["prompts/README.md"] = t["ai_app/prompts/README.md"]
        files["evals/README.md"] = t["ai_app/evals/README.md"]
        files["data/README.md"] = t["ai_app/data/README.md"]
        for d in ("evals/datasets", "evals/graders", "evals/results", "data/raw"):
            files[f"{d}/.gitkeep"] = GITKEEP

    files[".env.example"] = (
        "# Copy to .env and fill in. .env is gitignored and blocked from agent reads.\n"
    )
    return files
