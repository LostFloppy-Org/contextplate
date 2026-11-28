import json
from pathlib import Path

import pytest

from contextplate import frontmatter

from .conftest import read, read_json, read_toml, run


@pytest.fixture
def legacy(tmp_path: Path) -> Path:
    root = tmp_path / "legacy"
    files = {
        "package.json": json.dumps({"scripts": {"test": "vitest", "lint": "eslint ."}}),
        "CLAUDE.md": "# Legacy app\n\n- Use pnpm.\n- Never touch billing/.\n",
        ".cursorrules": "Prefer small PRs.\n",
        ".claude/rules/api.md": '---\npaths: ["src/api/**/*.ts"]\n---\n# API\n- Validate input.\n',
        ".cursor/rules/style.mdc": "---\ndescription: Styling\nglobs: src/**/*.css\nalwaysApply: false\n---\nUse CSS modules.\n",
        ".cursor/rules/release.mdc": "---\ndescription: How to cut a release\nglobs:\nalwaysApply: false\n---\nTag, then publish.\n",
        ".github/instructions/docs.instructions.md": '---\napplyTo: "docs/**"\n---\nWrite plainly.\n',
        ".claude/agents/rev.md": "---\nname: rev\ndescription: Reviews code\ntools: Read, Grep, Bash\nmodel: sonnet\ncolor: blue\n---\nReview it.\n",
        ".claude/skills/deploy/SKILL.md": "---\nname: deploy\ndescription: Deploy the app\ndisable-model-invocation: true\n---\nRun deploy.\n",
        ".mcp.json": json.dumps(
            {"mcpServers": {"docs": {"type": "http", "url": "https://example.com/mcp"}}}
        ),
        ".claude/settings.json": json.dumps(
            {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "say done"}]}]}}
        ),
    }
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return root


def test_dry_run_writes_nothing(legacy: Path):
    before = sorted(p.relative_to(legacy).as_posix() for p in legacy.rglob("*"))
    assert run("adopt", str(legacy)) == 0
    after = sorted(p.relative_to(legacy).as_posix() for p in legacy.rglob("*"))
    assert before == after


def test_apply_imports_everything(legacy: Path):
    assert run("adopt", str(legacy), "--apply") == 0
    cfg = read_toml(legacy / ".agents/contextplate.toml")
    assert cfg["project"]["preset"] == "node"
    assert set(cfg["harnesses"]) == {"claude", "cursor", "copilot"}
    assert cfg["commands"]["test"] == "npm test" and cfg["commands"]["typecheck"] == ""
    assert cfg["mcp"]["servers"]["docs"]["url"] == "https://example.com/mcp"

    agents_md = read(legacy / "AGENTS.md")
    assert "Never touch billing/." in agents_md and "ctxplate:begin commands" in agents_md
    assert (legacy / ".agents/imported/CLAUDE.md.bak").exists()
    claude_md = read(legacy / "CLAUDE.md")
    assert "@AGENTS.md" in claude_md and "Never touch billing/." not in claude_md

    meta, _ = frontmatter.split(read(legacy / ".agents/rules/api.md"))
    assert meta["paths"] == ["src/api/**/*.ts"]
    meta, _ = frontmatter.split(read(legacy / ".agents/rules/style.md"))
    assert meta["paths"] == ["src/**/*.css"]
    meta, _ = frontmatter.split(read(legacy / ".agents/rules/docs.md"))
    assert meta["paths"] == ["docs/**"]
    assert (
        legacy / ".agents/skills/release/SKILL.md"
    ).exists()  # description-only cursor rule -> skill

    skill, _ = frontmatter.split(read(legacy / ".agents/skills/deploy/SKILL.md"))
    assert skill["metadata"]["invocation"] == "manual"
    regenerated, _ = frontmatter.split(read(legacy / ".claude/skills/deploy/SKILL.md"))
    assert regenerated["disable-model-invocation"] is True

    agent, _ = frontmatter.split(read(legacy / ".agents/agents/rev.md"))
    assert agent["tools"] == ["read", "search", "shell"]
    assert agent["claude.model"] == "sonnet" and agent["claude.color"] == "blue"
    regen, _ = frontmatter.split(read(legacy / ".claude/agents/rev.md"))
    assert regen["model"] == "sonnet" and regen["color"] == "blue"

    settings = read_json(legacy / ".claude/settings.json")
    assert settings["hooks"]["Stop"][0]["hooks"][0]["command"] == "say done"  # user hook kept
    assert "PreToolUse" in settings["hooks"]
    assert (legacy / ".cursorrules").exists()  # secondary sources are left for the user to merge
    assert (legacy / ".cursor/rules/style.mdc").exists()  # regenerated
    assert (legacy / ".agents/imported/cursor__rules__style.mdc.bak").exists()

    assert run("sync", "--check", "-C", str(legacy)) == 0
    assert run("doctor", "-C", str(legacy)) == 0


def test_adopt_twice_is_refused(legacy: Path):
    assert run("adopt", str(legacy), "--apply") == 0
    assert run("adopt", str(legacy), "--apply") == 1


def test_keeps_existing_agents_md_and_check_script(tmp_path: Path):
    root = tmp_path / "r"
    (root / "scripts").mkdir(parents=True)
    (root / "AGENTS.md").write_text("# Mine\n\nKeep me.\n", encoding="utf-8")
    (root / "scripts/check.sh").write_text("#!/bin/sh\necho mine\n", encoding="utf-8")
    assert run("adopt", str(root), "--harness", "codex", "--apply") == 0
    text = read(root / "AGENTS.md")
    assert (
        text.startswith("# Mine\n\nKeep me.\n")
        and "- Check everything (lint, types, tests): `./scripts/check.sh`" in text
    )
    assert read(root / "scripts/check.sh") == "#!/bin/sh\necho mine\n"


def test_preserves_claude_only_tools_and_existing_formatter(tmp_path: Path):
    root = tmp_path / "r2"
    files = {
        "CLAUDE.md": "# R2\n",
        ".claude/agents/sec.md": "---\nname: sec\ndescription: Security review\ntools: Glob, Grep, Read, TodoWrite, KillBash\n---\nReview.\n",
        ".claude/commands/ship.md": "---\nargument-hint: <version>\ndescription: Ship a release\n---\nShip $ARGUMENTS now.\n",
        ".claude/settings.json": json.dumps(
            {
                "hooks": {
                    "PostToolUse": [
                        {"matcher": "Edit", "hooks": [{"type": "command", "command": "fmt"}]}
                    ]
                }
            }
        ),
    }
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    assert run("adopt", str(root), "--minimal", "--apply") == 0
    regen, _ = frontmatter.split(read(root / ".claude/agents/sec.md"))
    assert regen["tools"] == "Glob, Grep, Read, TodoWrite, KillBash"  # exact list kept for Claude
    neutral, _ = frontmatter.split(read(root / ".agents/agents/sec.md"))
    assert neutral["tools"] == ["search", "read"]
    skill, _ = frontmatter.split(read(root / ".claude/skills/ship/SKILL.md"))
    assert skill["disable-model-invocation"] is True and skill["argument-hint"] == "<version>"
    assert not (root / ".claude/commands/ship.md").exists()
    hooks = read_json(root / ".claude/settings.json")["hooks"]["PostToolUse"]
    assert all("format.py" not in h["hooks"][0]["command"] for h in hooks)  # no second formatter
    assert (
        not (root / "docs").exists() and not (root / ".agents/agents/reviewer.md").exists()
    )  # --minimal


@pytest.mark.parametrize("minimal", [False, True])
def test_detects_ai_app_folders(tmp_path: Path, minimal: bool):
    root = tmp_path / "ai"
    (root / "prompts").mkdir(parents=True)
    (root / "evals").mkdir()
    (root / "prompts/system.md").write_text("You are helpful.\n", encoding="utf-8")
    extra = ["--minimal"] if minimal else []
    assert run("adopt", str(root), "--harness", "claude", *extra, "--apply") == 0
    cfg = read_toml(root / ".agents/contextplate.toml")
    assert cfg["modules"]["ai_app"] is not minimal
    deny = read_json(root / ".claude/settings.json")["permissions"]["deny"]
    assert ("Read(./data/raw/**)" in deny) is not minimal
    assert read(root / "prompts/system.md") == "You are helpful.\n"
    assert run("sync", "--check", "-C", str(root)) == 0
