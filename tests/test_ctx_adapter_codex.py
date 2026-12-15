"""Tests for the Codex CLI adapter and the offline Codex probe script.

Every payload below is a MOCK built from an extracted summary of the Codex hooks
docs. None was captured from a real Codex run (vendor approval is pending).
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if not (REPO_ROOT / "experiments").is_dir():
    pytest.importorskip("experiments.ctx")

from experiments.ctx import (  # noqa: E402
    AdapterPayloadError,
    BaseAdapter,
    DecisionKind,
    EventKind,
    HarnessAdapter,
    get_adapter,
    parse_hook_input,
)
from experiments.ctx.adapters import clear_adapters, codex  # noqa: E402
from experiments.ctx.probes import codex as probe  # noqa: E402

PROBE_SCRIPT = REPO_ROOT / "experiments" / "ctx" / "probes" / "codex.py"
SALT = bytes(range(32))

# ---------------------------------------------------------------------------
# Mock payloads (MOCK: synthetic, not captured from Codex)
# ---------------------------------------------------------------------------

MOCK_BASE: dict[str, Any] = {
    "session_id": "mock-session-1",
    "transcript_path": "/mock/home/.codex/sessions/mock.jsonl",
    "cwd": "/mock/worktree",
    "model": "mock-model",
    "permission_mode": "default",
}

MOCK_PATCH_MULTI = (
    "*** Begin Patch\n"
    "*** Add File: src/new_mod.py\n"
    "+VALUE = 1\n"
    "*** Update File: src/a.py\n"
    "*** Move to: src/b.py\n"
    "@@ def add(a, b):\n"
    "-    return a\n"
    "+    return a + b\n"
    "*** Delete File: src/old.py\n"
    "*** End Patch\n"
)

MOCK_PATCH_SINGLE = (
    "*** Begin Patch\n*** Update File: src/a.py\n@@\n-x = 1\n+x = 2\n*** End of File\n*** End Patch"
)


def mock_payload(event: str, **fields: Any) -> dict[str, Any]:
    """Return a MOCK Codex hook payload for ``event``."""
    return {**MOCK_BASE, "hook_event_name": event, **fields}


def mock_tool(event: str, tool_name: str, command: str, **fields: Any) -> dict[str, Any]:
    """Return a MOCK Codex tool-event payload."""
    defaults = {"turn_id": "mock-turn-1", "tool_use_id": "mock-call-1"}
    return mock_payload(
        event,
        tool_name=tool_name,
        tool_input={"command": command},
        **{**defaults, **fields},
    )


@pytest.fixture(autouse=True)
def _isolate_adapter_registry() -> Any:
    clear_adapters()
    yield
    clear_adapters()


# ---------------------------------------------------------------------------
# Adapter: registry and event mapping
# ---------------------------------------------------------------------------


def test_adapter_resolves_through_registry() -> None:
    adapter = get_adapter("codex")
    assert adapter is codex.ADAPTER
    assert isinstance(adapter, BaseAdapter)
    assert isinstance(adapter, HarnessAdapter)
    assert adapter.name == "codex"


@pytest.mark.parametrize(
    ("raw_name", "kind"),
    [
        ("SessionStart", EventKind.SESSION_START),
        ("SessionEnd", EventKind.SESSION_END),
        ("UserPromptSubmit", EventKind.PROMPT),
        ("PreToolUse", EventKind.PRE_TOOL),
        ("PostToolUse", EventKind.POST_TOOL),
        ("Stop", EventKind.STOP),
        ("SubagentStart", EventKind.CHILD_START),
        ("SubagentStop", EventKind.CHILD_STOP),
        ("Interrupt", EventKind.INTERRUPT),
        ("PermissionRequest", EventKind.UNKNOWN),
        ("PreCompact", EventKind.UNKNOWN),
        ("PostCompact", EventKind.UNKNOWN),
        ("SomeFutureEvent", EventKind.UNKNOWN),
    ],
)
def test_event_names_map_to_kinds(raw_name: str, kind: EventKind) -> None:
    event = codex.ADAPTER.parse_event(mock_payload(raw_name))
    assert event.kind is kind
    assert event.raw_event_name == raw_name
    assert event.harness == "codex"


def test_missing_event_name_is_unknown() -> None:
    event = codex.ADAPTER.parse_event({"session_id": "mock-session-1"})
    assert event.kind is EventKind.UNKNOWN
    assert event.raw_event_name == ""


def test_prompt_event_fields() -> None:
    payload = mock_payload("UserPromptSubmit", turn_id="mock-turn-1", prompt="mock prompt")
    event = parse_hook_input("codex", json.dumps(payload))
    assert event.kind is EventKind.PROMPT
    assert event.session_id == "mock-session-1"
    assert event.turn_id == "mock-turn-1"
    assert event.worktree == "/mock/worktree"
    assert event.prompt == "mock prompt"
    assert event.raw == payload


def test_stop_event_keeps_turn_id_and_stop_flag() -> None:
    event = codex.ADAPTER.parse_event(
        mock_payload("Stop", turn_id="mock-turn-1", stop_hook_active=True)
    )
    assert event.kind is EventKind.STOP
    assert event.turn_id == "mock-turn-1"
    assert event.stop_hook_active is True


def test_ids_are_never_invented() -> None:
    event = codex.ADAPTER.parse_event({"hook_event_name": "Stop"})
    assert event.session_id == ""
    assert event.turn_id is None
    assert event.agent_id == ""
    assert event.tool_use_id is None
    assert event.stop_hook_active is False
    assert not event.is_child


def test_subagent_events_carry_agent_identity() -> None:
    event = codex.ADAPTER.parse_event(
        mock_payload("SubagentStart", agent_id="mock-agent-7", agent_type="mock-worker")
    )
    assert event.kind is EventKind.CHILD_START
    assert event.agent_id == "mock-agent-7"
    assert event.agent_type == "mock-worker"
    assert event.session_id == "mock-session-1"
    assert event.is_child


def test_bash_tool_event() -> None:
    event = codex.ADAPTER.parse_event(mock_tool("PreToolUse", "Bash", "ls -la"))
    assert event.kind is EventKind.PRE_TOOL
    assert event.is_tool_event
    assert event.tool_name == "Bash"
    assert event.tool_use_id == "mock-call-1"
    assert event.command == "ls -la"
    assert event.file_path is None
    assert codex.affected_paths(event) == []


def test_post_tool_event_keeps_response_in_raw() -> None:
    payload = mock_tool("PostToolUse", "Bash", "true", tool_response={"output": "mock"})
    event = codex.ADAPTER.parse_event(payload)
    assert event.kind is EventKind.POST_TOOL
    assert event.raw["tool_response"] == {"output": "mock"}


# ---------------------------------------------------------------------------
# Adapter: apply_patch parsing
# ---------------------------------------------------------------------------


def test_parse_patch_operations() -> None:
    assert codex.parse_patch(MOCK_PATCH_MULTI) == (
        codex.PatchOp("add", "src/new_mod.py"),
        codex.PatchOp("update", "src/a.py", move_to="src/b.py"),
        codex.PatchOp("delete", "src/old.py"),
    )


def test_patch_paths_include_move_source_and_target() -> None:
    assert codex.patch_paths(MOCK_PATCH_MULTI) == [
        "src/new_mod.py",
        "src/a.py",
        "src/b.py",
        "src/old.py",
    ]


def test_patch_paths_handle_crlf_and_dedupe() -> None:
    text = (
        "*** Begin Patch\r\n*** Update File: src/a.py\r\n+x\r\n"
        "*** Update File: src/a.py\r\n+y\r\n*** End Patch\r\n"
    )
    assert codex.patch_paths(text) == ["src/a.py"]


def test_orphan_move_header_is_kept_as_path() -> None:
    ops = codex.parse_patch("*** Begin Patch\n*** Move to: src/x.py\n*** End Patch\n")
    assert ops == (codex.PatchOp("move", "src/x.py"),)


def test_add_file_body_lines_are_not_headers() -> None:
    text = (
        "*** Begin Patch\n*** Add File: src/doc.md\n+*** Update File: not/a/header\n*** End Patch"
    )
    assert codex.patch_paths(text) == ["src/doc.md"]


@pytest.mark.parametrize("tool_name", ["apply_patch", "Edit", "Write"])
def test_single_file_patch_sets_file_path(tool_name: str) -> None:
    event = codex.ADAPTER.parse_event(mock_tool("PreToolUse", tool_name, MOCK_PATCH_SINGLE))
    assert event.file_path == "src/a.py"
    assert codex.affected_paths(event) == ["src/a.py"]


def test_multi_file_patch_leaves_file_path_empty() -> None:
    event = codex.ADAPTER.parse_event(mock_tool("PreToolUse", "apply_patch", MOCK_PATCH_MULTI))
    assert event.file_path is None
    assert len(codex.affected_paths(event)) == 4
    # The path list is not injected into tool_input (it may be echoed back).
    assert event.tool_input == {"command": MOCK_PATCH_MULTI}


def test_shell_heredoc_patch_is_detected() -> None:
    command = f"apply_patch <<'EOF'\n{MOCK_PATCH_SINGLE}\nEOF\n"
    event = codex.ADAPTER.parse_event(mock_tool("PreToolUse", "Bash", command))
    assert event.file_path == "src/a.py"


def test_shell_command_mentioning_header_is_not_patch() -> None:
    command = "echo '*** Update File: src/a.py'"
    event = codex.ADAPTER.parse_event(mock_tool("PreToolUse", "Bash", command))
    assert event.file_path is None
    assert codex.affected_paths(event) == []


# ---------------------------------------------------------------------------
# Adapter: payload type errors
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "payload",
    [
        mock_payload("Stop", turn_id=42),
        mock_payload("Stop", session_id=["mock"]),
        mock_payload("Stop", stop_hook_active="yes"),
        mock_payload(42),  # type: ignore[arg-type]
        mock_payload("PreToolUse", tool_input="not an object"),
        mock_payload("PreToolUse", tool_input={"command": ["ls"]}),
        mock_payload("PreToolUse", tool_name=7),
        mock_payload("SubagentStart", agent_id=1),
    ],
)
def test_wrong_types_raise_payload_error(payload: dict[str, Any]) -> None:
    with pytest.raises(AdapterPayloadError):
        codex.ADAPTER.parse_event(payload)


def test_non_mapping_payload_raises() -> None:
    with pytest.raises(AdapterPayloadError):
        codex.ADAPTER.parse_event(["not", "a", "mapping"])  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Adapter: output encoding
# ---------------------------------------------------------------------------


def test_encode_allow_is_empty() -> None:
    out = codex.ADAPTER.encode_allow()
    assert out.decision is DecisionKind.ALLOW
    assert out.stdout == ""
    assert out.exit_code == 0


def test_encode_block_shape() -> None:
    out = codex.ADAPTER.encode_block("Record a reason for src/a.py")
    assert out.decision is DecisionKind.BLOCK
    assert out.exit_code == 0
    assert out.as_json() == {"decision": "block", "reason": "Record a reason for src/a.py"}


def test_encode_rewrite_changes_only_command_with_allow() -> None:
    original = {"command": "ctx record <<'CTX'\n{}\nCTX", "workdir": "mock", "timeout_ms": 5}
    out = codex.ADAPTER.encode_rewrite(original, "/mock/launcher record --cap ab <<'CTX'")
    assert out.decision is DecisionKind.REWRITE
    assert out.exit_code == 0
    body = out.as_json()
    assert body is not None
    specific = body["hookSpecificOutput"]
    assert specific["hookEventName"] == "PreToolUse"
    assert specific["permissionDecision"] == "allow"
    assert specific["updatedInput"] == {
        "command": "/mock/launcher record --cap ab <<'CTX'",
        "workdir": "mock",
        "timeout_ms": 5,
    }
    assert original["command"].startswith("ctx record")  # input not mutated


@pytest.mark.parametrize(
    ("original", "command"),
    [
        ({"command": "ls"}, ""),
        ({"command": "ls"}, "   "),
        ({"file_path": "src/a.py"}, "ls"),
        ({"command": 3}, "ls"),
    ],
)
def test_encode_rewrite_rejects_bad_input(original: dict[str, Any], command: str) -> None:
    with pytest.raises(ValueError):
        codex.ADAPTER.encode_rewrite(original, command)


# ---------------------------------------------------------------------------
# Probe: plan and safety
# ---------------------------------------------------------------------------


def test_probes_cover_p1_to_p12() -> None:
    assert [p.id for p in probe.PROBES] == [f"P{i}" for i in range(1, 13)]
    for p in probe.PROBES:
        assert p.mode in ("exec", "interactive")
        assert p.question and p.on_fail and p.observe


def test_plan_writes_nothing(tmp_path: Path) -> None:
    root = tmp_path / "probe-root"
    plan = probe.build_plan(root, python="python3")
    assert not root.exists()
    assert plan["live"] is False
    assert Path(plan["hooks_path"]) == root.absolute() / "repo" / ".codex" / "hooks.json"
    assert len(plan["probes"]) == 12


def test_plan_hooks_subscribe_events_with_one_second_timeout(tmp_path: Path) -> None:
    config = probe.build_plan(tmp_path / "r", python="python3")["hooks_config"]
    assert set(config["hooks"]) == set(probe.HOOK_EVENTS)
    for groups in config["hooks"].values():
        (handler,) = groups[0]["hooks"]
        assert handler["type"] == "command"
        assert handler["timeout"] == 1
        assert " -I " in handler["command"] or '"-I"' in handler["command"]
        assert "capture" in handler["command"]


def _all_generated_tokens(plan: dict[str, Any]) -> list[str]:
    tokens: list[str] = []
    for step in plan["probes"]:
        tokens.extend(step["argv"])
    for groups in plan["hooks_config"]["hooks"].values():
        for group in groups:
            tokens.extend(handler["command"] for handler in group["hooks"])
    return tokens


def test_generated_commands_contain_no_bypass_flag(tmp_path: Path) -> None:
    plan = probe.build_plan(tmp_path / "r", python="python3")
    tokens = _all_generated_tokens(plan)
    assert tokens
    blob = "\n".join(tokens).lower()
    for flag in probe.FORBIDDEN_FLAGS:
        assert flag not in blob
    assert "--dangerously" not in blob
    assert "bypass" not in blob


@pytest.mark.parametrize(
    "token",
    [
        "--dangerously-bypass-hook-trust",
        "--dangerously-bypass-approvals-and-sandbox",
        "--yolo",
        "--sandbox=danger-full-access",
        "--some-new-bypass",
    ],
)
def test_assert_no_bypass_rejects(token: str) -> None:
    with pytest.raises(probe.ProbeError):
        probe.assert_no_bypass(["codex", token])


def test_hook_command_with_bypass_is_refused(tmp_path: Path) -> None:
    with pytest.raises(probe.ProbeError):
        probe.build_hooks_config("codex --dangerously-bypass-hook-trust")


def test_prepare_writes_hooks_only_inside_disposable_repo(tmp_path: Path) -> None:
    root = tmp_path / "probe-root"
    layout = probe.prepare(root, python="python3")
    written = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    assert written == [
        probe.MARKER_NAME,
        probe.SALT_NAME,
        "repo/.codex/hooks.json",
    ]
    config = json.loads(layout.hooks_path.read_text(encoding="utf-8"))
    assert set(config["hooks"]) == set(probe.HOOK_EVENTS)


def test_prepare_refuses_non_empty_root(tmp_path: Path) -> None:
    (tmp_path / "keep.txt").write_text("user file", encoding="utf-8")
    with pytest.raises(probe.ProbeError):
        probe.prepare(tmp_path)
    assert not (tmp_path / "repo").exists()


def test_write_hooks_requires_marker(tmp_path: Path) -> None:
    layout = probe.ProbeLayout(tmp_path)
    with pytest.raises(probe.ProbeError, match="disposable"):
        probe.write_hooks_config(layout, {"hooks": {}})
    assert not layout.hooks_path.exists()


@pytest.mark.skipif(os.name == "nt", reason="symlink creation needs privileges on Windows")
def test_write_hooks_refuses_symlinked_codex_dir(tmp_path: Path) -> None:
    root = tmp_path / "root"
    layout = probe.prepare(root, python="python3")
    layout.hooks_path.unlink()
    layout.hooks_path.parent.rmdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    layout.hooks_path.parent.symlink_to(outside, target_is_directory=True)
    with pytest.raises(probe.ProbeError):
        probe.write_hooks_config(layout, {"hooks": {}})
    assert not any(outside.iterdir())


# ---------------------------------------------------------------------------
# Probe: CLI live gate
# ---------------------------------------------------------------------------


def test_run_without_live_is_dry_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "r"
    assert probe.main(["run", "--root", str(root), "--python", "python3"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["live"] is False
    assert not root.exists()


@pytest.mark.parametrize(
    "extra",
    [
        ["--live"],
        ["--live", "--approved-scope", "   "],
        ["--approved-scope", "P1 only"],
    ],
)
def test_run_live_refuses_without_approved_scope(
    tmp_path: Path, extra: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert probe.main(["run", "--root", str(tmp_path / "r"), *extra]) == 2
    assert capsys.readouterr().out == ""


def test_run_live_with_scope_still_launches_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def _no_subprocess(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("live harness must not be launched")

    monkeypatch.setattr(subprocess, "run", _no_subprocess)
    monkeypatch.setattr(subprocess, "Popen", _no_subprocess)
    rc = probe.main(
        ["run", "--root", str(tmp_path / "r"), "--live", "--approved-scope", "P1 mock scope"]
    )
    assert rc == 2
    assert "Nothing was launched" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Probe: sanitizer
# ---------------------------------------------------------------------------


def _flatten(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


def test_sanitizer_replaces_prompt_paths_output_and_ids() -> None:
    raw = mock_tool(
        "PostToolUse",
        "Bash",
        "cat /mock/worktree/secret.txt",
        prompt="mock secret prompt",
        tool_response={"output": "mock secret output", "exit_code": 0},
    )
    clean = probe.Sanitizer(SALT).sanitize(raw)
    text = _flatten(clean)
    for secret in ("mock secret", "/mock/", "mock-session-1", "mock-turn-1", "secret.txt"):
        assert secret not in text
    assert clean["hook_event_name"] == "PostToolUse"
    assert clean["tool_name"] == "Bash"
    assert clean["model"] == "mock-model"
    assert clean["prompt"] == probe.PLACEHOLDER_PROMPT
    assert clean["tool_response"] == probe.PLACEHOLDER_OUTPUT
    assert clean["tool_input"]["command"] == probe.PLACEHOLDER_COMMAND
    assert clean["session_id"].startswith("<id:")
    assert clean["cwd"].startswith("<path:")
    assert set(clean) == set(raw)  # field names preserved


def test_sanitizer_preserves_id_equality_only() -> None:
    sanitizer = probe.Sanitizer(SALT)
    first = sanitizer.sanitize(mock_payload("Stop", turn_id="mock-turn-1"))
    second = sanitizer.sanitize(mock_payload("Stop", turn_id="mock-turn-1"))
    third = sanitizer.sanitize(mock_payload("Stop", turn_id="mock-turn-2"))
    assert first["turn_id"] == second["turn_id"] != third["turn_id"]
    other_salt = probe.Sanitizer(bytes(32)).sanitize(mock_payload("Stop", turn_id="mock-turn-1"))
    assert other_salt["turn_id"] != first["turn_id"]


def test_sanitizer_keeps_booleans_and_numbers() -> None:
    clean = probe.Sanitizer(SALT).sanitize(
        mock_payload("Stop", stop_hook_active=True, duration_ms=12, ratio=0.5, extra=None)
    )
    assert clean["stop_hook_active"] is True
    assert clean["duration_ms"] == 12
    assert clean["ratio"] == 0.5
    assert clean["extra"] is None


def test_sanitizer_scrubs_capabilities_and_free_text() -> None:
    cap = "ab" * 32
    raw = mock_tool(
        "PreToolUse",
        "Bash",
        f"/mock/launcher record --cap {cap} <<'CTX'",
        reason=f"mock reason {cap}",
        model=cap,
        nested={"note": "mock note", "items": ["/mock/a", 3]},
    )
    clean = probe.Sanitizer(SALT).sanitize(raw)
    assert cap not in _flatten(clean)
    assert clean["model"] == probe.PLACEHOLDER_CAPABILITY
    assert clean["reason"] == probe.PLACEHOLDER_TEXT
    assert clean["nested"] == {"note": probe.PLACEHOLDER_TEXT, "items": ["<redacted>", 3]}


def test_sanitizer_redacts_unsafe_keys() -> None:
    clean = probe.Sanitizer(SALT).sanitize({"/mock/path key": "x", "ok_key": True})
    assert "/mock/path key" not in _flatten(clean)
    assert clean["ok_key"] is True


def test_sanitizer_keeps_patch_grammar_without_content() -> None:
    sanitizer = probe.Sanitizer(SALT)
    clean = sanitizer.command(MOCK_PATCH_MULTI)
    lines = clean.split("\n")
    assert lines[0] == "*** Begin Patch"
    assert lines[1] == f"*** Add File: {sanitizer.pseudonym('path', 'src/new_mod.py')}"
    assert lines[2] == "+<line>"
    assert lines[3].startswith("*** Update File: <path:")
    assert lines[4].startswith("*** Move to: <path:")
    assert lines[5] == "@@ <context>"
    assert lines[6:8] == ["-<line>", "+<line>"]
    assert lines[8].startswith("*** Delete File: <path:")
    assert lines[9] == "*** End Patch"
    assert clean.endswith("\n")
    for secret in ("src/", "VALUE", "return"):
        assert secret not in clean


def test_sanitizer_patch_preserves_crlf() -> None:
    clean = probe.Sanitizer(SALT).command("*** Begin Patch\r\n+x\r\n*** End Patch")
    assert clean == "*** Begin Patch\r\n+<line>\r\n*** End Patch"


def test_sanitizer_and_adapter_agree_on_patch_paths() -> None:
    sanitizer = probe.Sanitizer(SALT)
    for text in (MOCK_PATCH_MULTI, MOCK_PATCH_SINGLE):
        expected = [sanitizer.pseudonym("path", p) for p in codex.patch_paths(text)]
        clean = sanitizer.command(text)
        found: list[str] = []
        for line in clean.splitlines():
            if line.startswith("*** ") and "<path:" in line:
                pseudo = line[line.index("<path:") :]
                if pseudo not in found:
                    found.append(pseudo)
        assert found == expected


def test_sanitizer_rejects_short_salt() -> None:
    with pytest.raises(ValueError):
        probe.Sanitizer(b"short")


# ---------------------------------------------------------------------------
# Probe: capture
# ---------------------------------------------------------------------------


def test_capture_writes_only_sanitized_records(tmp_path: Path) -> None:
    layout = probe.prepare(tmp_path / "root", python="python3")
    raw = json.dumps(mock_payload("UserPromptSubmit", turn_id="t", prompt="mock secret prompt"))
    record = probe.capture(raw, layout.captures, layout.salt, now_ms=1234)
    assert record["captured_at_ms"] == 1234
    saved = (layout.captures / probe.EVENTS_NAME).read_text(encoding="utf-8")
    assert "mock secret prompt" not in saved
    assert "/mock/" not in saved
    assert json.loads(saved) == record


def test_capture_cli_fails_open_and_logs_error_type_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "captures"  # no salt: capture must fail open
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"prompt": "mock secret prompt"}'))
    salt = tmp_path / probe.SALT_NAME
    assert probe.main(["capture", "--out", str(out), "--salt", str(salt)]) == 0
    assert capsys.readouterr().out == ""
    errors = (out / probe.ERRORS_NAME).read_text(encoding="utf-8")
    assert json.loads(errors)["error"] == "ProbeError"
    assert "mock secret" not in errors
    assert not (out / probe.EVENTS_NAME).exists()


def test_capture_script_runs_isolated_as_hook(tmp_path: Path) -> None:
    layout = probe.prepare(tmp_path / "root", python=sys.executable)
    payload = json.dumps(mock_tool("PreToolUse", "apply_patch", MOCK_PATCH_SINGLE))
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            str(PROBE_SCRIPT),
            "capture",
            "--out",
            str(layout.captures),
            "--salt",
            str(layout.salt),
        ],
        input=payload,
        capture_output=True,
        text=True,
        cwd=layout.repo,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    (line,) = (layout.captures / probe.EVENTS_NAME).read_text(encoding="utf-8").splitlines()
    event = json.loads(line)["event"]
    assert event["tool_name"] == "apply_patch"
    assert "src/a.py" not in event["tool_input"]["command"]


# ---------------------------------------------------------------------------
# Review fixes
# ---------------------------------------------------------------------------


def test_empty_turn_and_tool_use_ids_become_none() -> None:
    event = codex.ADAPTER.parse_event(
        mock_tool("PreToolUse", "Bash", "ls", turn_id="", tool_use_id="")  # MOCK
    )
    assert event.turn_id is None
    assert event.tool_use_id is None


@pytest.mark.parametrize(
    "response",
    [
        {"exit_code": 1},
        {"exitCode": 2},
        {"exit_status": -1},
        {"error": "mock failure"},
        {"is_error": True},
        {"success": False},
    ],
)
def test_post_tool_error_response_is_tool_failure(response: dict[str, Any]) -> None:
    event = codex.ADAPTER.parse_event(
        mock_tool("PostToolUse", "Bash", "false", tool_response=response)  # MOCK
    )
    assert event.is_error is True
    assert event.kind is EventKind.TOOL_FAILURE
    assert event.is_tool_event
    assert event.raw_event_name == "PostToolUse"


@pytest.mark.parametrize(
    "response",
    [
        None,
        "mock plain output",
        {"exit_code": 0, "output": "mock"},
        {"exit_code": True},
        {"exit_code": "1"},
        {"error": ""},
        {"error": None, "success": True},
    ],
)
def test_post_tool_without_error_stays_post_tool(response: Any) -> None:
    fields = {} if response is None else {"tool_response": response}
    event = codex.ADAPTER.parse_event(mock_tool("PostToolUse", "Bash", "true", **fields))  # MOCK
    assert event.is_error is False
    assert event.kind is EventKind.POST_TOOL


def test_error_response_on_pre_tool_is_ignored() -> None:
    event = codex.ADAPTER.parse_event(
        mock_tool("PreToolUse", "Bash", "ls", tool_response={"exit_code": 1})  # MOCK
    )
    assert event.is_error is False
    assert event.kind is EventKind.PRE_TOOL


def test_sanitizer_ids_share_one_namespace() -> None:
    clean = probe.Sanitizer(SALT).sanitize(
        {  # MOCK
            "session_id": "mock-thread-1",
            "parent_session_id": "mock-thread-1",
            "thread_id": "mock-thread-1",
            "agent_id": "mock-agent-1",
        }
    )
    assert clean["session_id"] == clean["parent_session_id"] == clean["thread_id"]
    assert clean["session_id"].startswith("<id:")
    assert clean["agent_id"] != clean["session_id"]


def test_salt_lives_outside_captures_and_is_not_exported(tmp_path: Path) -> None:
    layout = probe.prepare(tmp_path / "root", python="python3")
    assert layout.salt.parent == layout.root
    assert not (layout.captures / probe.SALT_NAME).exists()
    if os.name != "nt":
        assert layout.salt.stat().st_mode & 0o777 == 0o600
    hook_command = json.loads(layout.hooks_path.read_text(encoding="utf-8"))["hooks"]["Stop"][0]
    assert str(layout.salt) in hook_command["hooks"][0]["command"]

    probe.capture(json.dumps(mock_payload("Stop")), layout.captures, layout.salt)  # MOCK
    (layout.captures / probe.SALT_NAME).write_text("00" * 32, encoding="utf-8")
    (layout.captures / ".hidden").write_text("x", encoding="utf-8")
    exported = [p.name for p in probe.export_files(layout.captures)]
    assert exported == [probe.EVENTS_NAME]


def test_capture_refuses_salt_inside_captures(tmp_path: Path) -> None:
    out = tmp_path / "captures"
    out.mkdir()
    salt = out / probe.SALT_NAME
    salt.write_text("00" * 32, encoding="utf-8")
    with pytest.raises(probe.ProbeError, match="outside"):
        probe.capture(json.dumps(mock_payload("Stop")), out, salt)  # MOCK
    assert not (out / probe.EVENTS_NAME).exists()


@pytest.mark.parametrize("sep", ["\u2028", "\u2029", "\x0b", "\x0c", "\x1c", "\x85"])
def test_unicode_line_separator_in_body_cannot_forge_header(sep: str) -> None:
    # MOCK patch: an added line embeds a separator followed by a fake header.
    text = (
        "*** Begin Patch\n*** Add File: src/real.py\n"
        f"+x = 1{sep}*** Delete File: src/forged.py\n*** End Patch\n"
    )
    assert codex.patch_paths(text) == ["src/real.py"]
    sanitizer = probe.Sanitizer(SALT)
    clean = sanitizer.command(text)
    assert sanitizer.pseudonym("path", "src/forged.py") not in clean
    assert clean.split("\n")[2] == "+<line>"
    assert codex.split_patch_lines(text) == probe.split_patch_lines(text)
