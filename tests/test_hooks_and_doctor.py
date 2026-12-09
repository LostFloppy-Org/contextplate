import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from contextplate import doctor
from contextplate.config import load

from .conftest import read, run, set_config


def hook(project: Path, name: str, payload: dict) -> subprocess.CompletedProcess:
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
    return subprocess.run(
        [sys.executable, str(project / ".agents/hooks" / name)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
        cwd=project,
        check=False,
    )


@pytest.mark.parametrize(
    ("rel", "code"),
    [
        (".env", 2),
        (".env.example", 0),
        ("src/app.py", 0),
        ("uv.lock", 2),
        (".claude/rules/tests.md", 2),
        (".agents/rules/tests.md", 0),
    ],
)
def test_guard(project: Path, rel: str, code: int):
    r = hook(
        project, "guard.py", {"tool_name": "Edit", "tool_input": {"file_path": str(project / rel)}}
    )
    assert r.returncode == code, r.stderr
    if code:
        assert "Blocked" in r.stderr


def test_guard_ignores_garbage(project: Path):
    r = subprocess.run(
        [sys.executable, str(project / ".agents/hooks/guard.py")],
        input="not json",
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0


def test_guard_cursor_before_read_file(project: Path):
    r_deny = hook(
        project,
        "guard.py",
        {
            "hook_event_name": "beforeReadFile",
            "file_path": str(project / ".env"),
            "workspace_roots": [str(project)],
        },
    )
    assert r_deny.returncode == 2
    assert json.loads(r_deny.stdout)["permission"] == "deny"

    r_allow = hook(
        project,
        "guard.py",
        {
            "hook_event_name": "beforeReadFile",
            "file_path": str(project / ".env.example"),
            "workspace_roots": [str(project)],
        },
    )
    assert r_allow.returncode == 0
    assert json.loads(r_allow.stdout)["permission"] == "allow"


def test_guard_cursor_pre_tool_use(project: Path):
    r_edit = hook(
        project,
        "guard.py",
        {
            "hook_event_name": "preToolUse",
            "tool_name": "Edit",
            "tool_input": {"file_path": str(project / "uv.lock")},
            "workspace_roots": [str(project)],
        },
    )
    assert r_edit.returncode == 2
    assert json.loads(r_edit.stdout)["permissionDecision"] == "deny"

    r_read = hook(
        project,
        "guard.py",
        {
            "hook_event_name": "preToolUse",
            "tool_name": "Read",
            "tool_input": {"file_path": str(project / ".env")},
            "workspace_roots": [str(project)],
        },
    )
    assert r_read.returncode == 2
    assert json.loads(r_read.stdout)["permissionDecision"] == "deny"


def test_guard_copilot_pre_tool_use(project: Path):
    r_read = hook(
        project,
        "guard.py",
        {
            "toolName": "view",
            "toolArgs": json.dumps({"path": str(project / ".env")}),
            "cwd": str(project),
        },
    )
    assert r_read.returncode == 0
    assert json.loads(r_read.stdout)["permissionDecision"] == "deny"

    r_edit = hook(
        project,
        "guard.py",
        {
            "toolName": "edit",
            "toolArgs": {"file_path": str(project / ".github/instructions/tests.instructions.md")},
            "cwd": str(project),
        },
    )
    assert r_edit.returncode == 0
    assert json.loads(r_edit.stdout)["permissionDecision"] == "deny"

    r_ok = hook(
        project,
        "guard.py",
        {
            "toolName": "edit",
            "toolArgs": {"file_path": str(project / "src/app.py")},
            "cwd": str(project),
        },
    )
    assert r_ok.returncode == 0
    assert json.loads(r_ok.stdout)["permissionDecision"] == "allow"


def test_format_hook_cursor_after_file_edit(project: Path):
    set_config(
        project,
        '"*.py" = "ruff format -q {file}"',
        f'"*.py" = "{Path(sys.executable).as_posix()} -c \\"import sys; open(sys.argv[1] + \'.cursor.done\', \'w\').close()\\" {{file}}"',
    )
    run("sync", "-C", str(project))
    target = project / "cursor_src.py"
    target.write_text("x=1\n", encoding="utf-8")
    r = hook(
        project,
        "format.py",
        {
            "hook_event_name": "afterFileEdit",
            "file_path": str(target),
            "workspace_roots": [str(project)],
        },
    )
    assert r.returncode == 0
    assert (project / "cursor_src.py.cursor.done").exists()


def test_session_context(project: Path):
    plan = project / "work/plans/2026-01-01-demo.md"
    plan.write_text("---\nstatus: active\n---\n# Demo\n", encoding="utf-8")
    r = hook(project, "session_context.py", {"source": "startup"})
    assert r.returncode == 0
    assert "## work/handoff.md" in r.stdout and "Set up the project." in r.stdout
    assert "work/plans/2026-01-01-demo.md" in r.stdout
    assert "<!--" not in r.stdout


def test_format_hook_runs_configured_formatter(project: Path):
    marker = project / "formatted.txt"
    set_config(
        project,
        '"*.py" = "ruff format -q {file}"',
        f'"*.py" = "{Path(sys.executable).as_posix()} -c \\"import sys; open(sys.argv[1] + \'.done\', \'w\').close()\\" {{file}}"',
    )
    run("sync", "-C", str(project))
    target = project / "src.py"
    target.write_text("x=1\n", encoding="utf-8")
    r = hook(project, "format.py", {"tool_input": {"file_path": str(target)}})
    assert r.returncode == 0
    assert (project / "src.py.done").exists()
    assert not marker.exists()


@pytest.mark.skipif(os.name == "nt", reason="bash script")
def test_check_script(project: Path):
    set_config(project, 'lint = "ruff check ."', 'lint = "true"')
    set_config(project, 'test = "pytest -q"', 'test = "echo boom && false"')
    run("sync", "-C", str(project))
    r = subprocess.run(
        ["bash", str(project / "scripts/check.sh")], capture_output=True, text=True, check=False
    )
    assert r.returncode == 1
    assert "ok    lint" in r.stdout and "FAIL  test" in r.stdout and "boom" in r.stdout
    r = subprocess.run(
        ["bash", str(project / "scripts/check.sh"), "lint"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0 and "PASS (1 steps)" in r.stdout


def test_doctor_budget_and_skill_lint(project: Path):
    agents = project / "AGENTS.md"
    agents.write_text(read(agents) + ("filler " * 2000), encoding="utf-8")
    bad = project / ".agents/skills/Bad_Name"
    bad.mkdir()
    (bad / "SKILL.md").write_text("---\nname: Bad_Name\nwhen: always\n---\nx\n", encoding="utf-8")
    rep = doctor.run(project, load(project))
    msgs = " | ".join(m for _, m in rep.items)
    assert "budget" in msgs and rep.has("fail")
    assert "must be lowercase" in msgs and "missing description" in msgs and "non-portable" in msgs
