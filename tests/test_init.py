from pathlib import Path

import pytest

from contextplate import frontmatter

from .conftest import read, read_json, read_toml, run


def test_creates_canonical_layout(project: Path):
    for rel in (
        "AGENTS.md",
        ".agents/contextplate.toml",
        ".agents/contextplate.lock.json",
        ".agents/rules/source.md",
        ".agents/rules/tests.md",
        ".agents/skills/plan-task/SKILL.md",
        ".agents/agents/reviewer.md",
        "docs/architecture.md",
        "work/handoff.md",
        "scripts/check.sh",
    ):
        assert (project / rel).exists(), rel
    assert "Test project" in read(project / "AGENTS.md")
    assert "- Test: `pytest -q`" in read(project / "AGENTS.md")


def test_claude_outputs(project: Path):
    claude_md = read(project / "CLAUDE.md")
    assert claude_md.splitlines()[2] == "@AGENTS.md"
    settings = read_json(project / ".claude/settings.json")
    assert "Read(.env)" in settings["permissions"]["deny"]
    assert "Read(!.env.example)" in settings["permissions"]["deny"]
    assert "Edit(./.git/**)" in settings["permissions"]["deny"]
    assert {"SessionStart", "PreToolUse", "PostToolUse"} <= set(settings["hooks"])
    meta, _ = frontmatter.split(read(project / ".claude/rules/tests.md"))
    assert meta["paths"][0] == "tests/**/*.py"
    skill, _ = frontmatter.split(read(project / ".claude/skills/plan-task/SKILL.md"))
    assert skill["disable-model-invocation"] is True
    assert "metadata" not in skill  # neutral hints were translated, not copied
    agent, _ = frontmatter.split(read(project / ".claude/agents/test-runner.md"))
    assert agent["model"] == "haiku"
    assert agent["tools"] == "Bash, Read, Grep, Glob"
    reviewer, _ = frontmatter.split(read(project / ".claude/agents/reviewer.md"))
    assert reviewer["memory"] == "project"


def test_other_harness_outputs(project: Path):
    mdc = read(project / ".cursor/rules/tests.mdc")
    assert "globs: tests/**/*.py,**/test_*.py,**/*_test.py" in mdc
    assert "alwaysApply: false" in mdc
    cursor_agent, _ = frontmatter.split(read(project / ".cursor/agents/researcher.md"))
    assert cursor_agent["readonly"] is True

    instr, _ = frontmatter.split(read(project / ".github/instructions/tests.instructions.md"))
    assert instr["applyTo"] == "tests/**/*.py,**/test_*.py,**/*_test.py"
    gh_agent, _ = frontmatter.split(read(project / ".github/agents/test-runner.agent.md"))
    assert gh_agent["tools"] == ["execute", "read", "search"]

    codex = read_toml(project / ".codex/agents/researcher.toml")
    assert codex["name"] == "researcher" and codex["sandbox_mode"] == "read-only"
    assert "research assistant" in codex["developer_instructions"]
    assert "model" not in read_toml(
        project / ".codex/agents/test-runner.toml"
    )  # no codex tier mapping

    assert read_json(project / ".gemini/settings.json")["context"]["fileName"] == [
        "AGENTS.md",
        "GEMINI.md",
    ]
    assert (project / ".gemini/agents/reviewer.md").exists()
    assert "  - AGENTS.md" in read(project / ".aider.conf.yml")


def test_sync_is_idempotent(project: Path):
    assert run("sync", "--check", "-C", str(project)) == 0
    lock = read(project / ".agents/contextplate.lock.json")
    assert run("sync", "-C", str(project)) == 0
    assert read(project / ".agents/contextplate.lock.json") == lock


def test_without_modules(tmp_path: Path):
    root = tmp_path / "lean"
    assert (
        run(
            "init",
            str(root),
            "--harness",
            "codex",
            "--without",
            "docs,work,hooks,check_script",
            "--no-git",
        )
        == 0
    )
    assert not (root / "docs").exists()
    assert not (root / "work").exists()
    assert not (root / "scripts").exists()
    assert not (root / ".agents/hooks").exists()
    assert not (root / ".agents/skills/plan-task").exists()
    assert (root / ".codex/agents/reviewer.toml").exists()


def test_refuses_non_empty_dir(tmp_path: Path):
    (tmp_path / "x.txt").write_text("hi")
    assert run("init", str(tmp_path), "--no-git") == 1


@pytest.mark.parametrize("preset", ["generic", "node", "go", "rust", "jvm"])
def test_every_preset_renders(tmp_path: Path, preset: str):
    root = tmp_path / preset
    assert run("init", str(root), "--harness", "all", "--preset", preset, "--no-git") == 0
    assert run("sync", "--check", "-C", str(root)) == 0
    assert run("doctor", "-C", str(root)) == 0
