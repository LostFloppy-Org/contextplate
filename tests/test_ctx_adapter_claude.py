"""Tests for the Claude Code adapter and the offline T1 probe plan and sanitizer.

Every payload below is a MOCK built from the Claude Code hooks documentation. None
was observed from a running harness. Each carries ``"_mock": "documented-not-observed"``,
which ``_unmock`` strips before parsing, and its constant name starts with ``MOCK_``.
"""

from __future__ import annotations

import copy
import io
import json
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
    DecisionKind,
    EventKind,
    HarnessAdapter,
    get_adapter,
    parse_hook_input,
)
from experiments.ctx.adapters import clear_adapters  # noqa: E402
from experiments.ctx.adapters.claude import (  # noqa: E402
    ADAPTER,
    EDIT_TOOLS,
    EVENT_KINDS,
    ClaudeAdapter,
)
from experiments.ctx.probes import claude as probe  # noqa: E402

_MOCK_LABEL = "documented-not-observed"

# Synthetic IDs and paths only. Nothing here comes from a real session.
_COMMON: dict[str, Any] = {
    "_mock": _MOCK_LABEL,
    "session_id": "mock-session-1",
    "transcript_path": "/mock/home/.claude/projects/mock/mock-session-1.jsonl",
    "cwd": "/mock/repo",
    "permission_mode": "default",
}

MOCK_SESSION_START = {**_COMMON, "hook_event_name": "SessionStart", "source": "startup"}
MOCK_PROMPT = {
    **_COMMON,
    "hook_event_name": "UserPromptSubmit",
    "prompt_id": "mock-prompt-1",
    "prompt": "Synthetic prompt text",
}
MOCK_PRE_EDIT = {
    **_COMMON,
    "hook_event_name": "PreToolUse",
    "prompt_id": "mock-prompt-1",
    "tool_name": "Edit",
    "tool_use_id": "mock-tool-1",
    "tool_input": {
        "file_path": "/mock/repo/src/a.py",
        "old_string": "x = 1",
        "new_string": "x = 2",
        "replace_all": False,
    },
}
MOCK_PRE_BASH = {
    **_COMMON,
    "hook_event_name": "PreToolUse",
    "prompt_id": "mock-prompt-1",
    "tool_name": "Bash",
    "tool_use_id": "mock-tool-2",
    "tool_input": {
        "command": 'ctx record <<\'CTX\'\n{"kind":"decision"}\nCTX',
        "description": "Record rationale",
        "timeout": 1000,
    },
}
MOCK_POST_WRITE = {
    **_COMMON,
    "hook_event_name": "PostToolUse",
    "prompt_id": "mock-prompt-1",
    "tool_name": "Write",
    "tool_use_id": "mock-tool-3",
    "tool_input": {"file_path": "/mock/repo/src/b.py", "content": "print('hi')\n"},
    "tool_response": {"filePath": "/mock/repo/src/b.py", "type": "create"},
}
MOCK_TOOL_FAILURE = {
    **_COMMON,
    "hook_event_name": "PostToolUseFailure",
    "prompt_id": "mock-prompt-1",
    "tool_name": "Bash",
    "tool_use_id": "mock-tool-4",
    "tool_input": {"command": "false"},
    "error": "Command exited with status 1",
}
# The documented Stop example omits prompt_id.
MOCK_STOP = {
    **_COMMON,
    "hook_event_name": "Stop",
    "stop_hook_active": False,
    "last_assistant_message": "Synthetic assistant reply",
}
MOCK_STOP_FAILURE = {**_COMMON, "hook_event_name": "StopFailure", "prompt_id": "mock-prompt-1"}
MOCK_CHILD_EDIT = {
    **MOCK_PRE_EDIT,
    "tool_use_id": "mock-tool-5",
    "agent_id": "mock-agent-1",
    "agent_type": "researcher",
}
MOCK_SUBAGENT_START = {
    **_COMMON,
    "hook_event_name": "SubagentStart",
    "agent_id": "mock-agent-1",
    "agent_type": "researcher",
}
MOCK_SUBAGENT_STOP = {
    **MOCK_SUBAGENT_START,
    "hook_event_name": "SubagentStop",
    "stop_hook_active": False,
    "agent_transcript_path": "/mock/home/.claude/projects/mock/subagents/a.jsonl",
}
MOCK_INTERRUPT = {
    **_COMMON,
    "hook_event_name": "Interrupt",
    "prompt_id": "mock-prompt-1",
    "source": "user",
    "reason": "stop",
}
MOCK_SESSION_END = {**_COMMON, "hook_event_name": "SessionEnd", "reason": "prompt_input_exit"}

ALL_MOCKS: dict[str, dict[str, Any]] = {
    name: value for name, value in globals().items() if name.startswith("MOCK_")
}


def _unmock(payload: dict[str, Any]) -> dict[str, Any]:
    """Strip the mock label so the adapter sees a documented-shape payload."""
    assert payload.get("_mock") == _MOCK_LABEL, "fixtures must be labelled as mocks"
    clean = copy.deepcopy(payload)
    del clean["_mock"]
    return clean


@pytest.fixture(autouse=True)
def _isolate_adapter_registry() -> Any:
    clear_adapters()
    yield
    clear_adapters()


def test_every_fixture_is_labelled_as_mock() -> None:
    assert len(ALL_MOCKS) == 13
    for name, payload in ALL_MOCKS.items():
        assert isinstance(payload, dict), name
        assert payload.get("_mock") == _MOCK_LABEL, name


# ---------------------------------------------------------------------------
# Adapter registration
# ---------------------------------------------------------------------------


def test_adapter_is_discovered_lazily() -> None:
    assert isinstance(ADAPTER, ClaudeAdapter)
    assert isinstance(ADAPTER, HarnessAdapter)
    assert get_adapter("claude") is ADAPTER
    assert ADAPTER.name == "claude"


# ---------------------------------------------------------------------------
# Event parsing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mock", "kind"),
    [
        (MOCK_SESSION_START, EventKind.SESSION_START),
        (MOCK_PROMPT, EventKind.PROMPT),
        (MOCK_PRE_EDIT, EventKind.PRE_TOOL),
        (MOCK_POST_WRITE, EventKind.POST_TOOL),
        (MOCK_TOOL_FAILURE, EventKind.TOOL_FAILURE),
        (MOCK_STOP, EventKind.STOP),
        (MOCK_STOP_FAILURE, EventKind.STOP_FAILURE),
        (MOCK_SUBAGENT_START, EventKind.CHILD_START),
        (MOCK_SUBAGENT_STOP, EventKind.CHILD_STOP),
        (MOCK_INTERRUPT, EventKind.INTERRUPT),
        (MOCK_SESSION_END, EventKind.SESSION_END),
    ],
)
def test_documented_events_map_to_canonical_kinds(mock: dict[str, Any], kind: EventKind) -> None:
    payload = _unmock(mock)
    ev = ADAPTER.parse_event(payload)
    assert ev.kind is kind
    assert ev.harness == "claude"
    assert ev.raw_event_name == payload["hook_event_name"]
    assert ev.session_id == "mock-session-1"
    assert ev.worktree == "/mock/repo"
    assert ev.raw == payload
    assert "_mock" not in ev.raw
    assert ev.is_error is (kind in (EventKind.TOOL_FAILURE, EventKind.STOP_FAILURE))


def test_event_map_covers_every_subscribed_event() -> None:
    expected = {
        "UserPromptSubmit",
        "PreToolUse",
        "PostToolUse",
        "PostToolUseFailure",
        "Stop",
        "StopFailure",
        "SubagentStart",
        "SubagentStop",
        "Interrupt",
        "SessionStart",
        "SessionEnd",
    }
    assert set(EVENT_KINDS) == expected
    assert set(probe.DOCUMENTED_EVENTS) == expected


@pytest.mark.parametrize("name", ["Notification", "PreCompact", "", "pretooluse"])
def test_unknown_or_missing_event_names_map_to_unknown(name: str) -> None:
    payload = _unmock({**_COMMON, "hook_event_name": name})
    assert ADAPTER.parse_event(payload).kind is EventKind.UNKNOWN

    missing = _unmock(dict(_COMMON))
    ev = ADAPTER.parse_event(missing)
    assert ev.kind is EventKind.UNKNOWN
    assert ev.raw_event_name == ""


def test_turn_id_comes_from_prompt_id_and_is_never_invented() -> None:
    assert ADAPTER.parse_event(_unmock(MOCK_PROMPT)).turn_id == "mock-prompt-1"
    assert ADAPTER.parse_event(_unmock(MOCK_PRE_EDIT)).turn_id == "mock-prompt-1"

    stop = ADAPTER.parse_event(_unmock(MOCK_STOP))
    assert stop.turn_id is None
    start = ADAPTER.parse_event(_unmock(MOCK_SESSION_START))
    assert start.turn_id is None

    empty = ADAPTER.parse_event({**_unmock(MOCK_STOP), "prompt_id": ""})
    assert empty.turn_id is None

    # A turn_id key (Codex spelling) must not be read as Claude's turn ID.
    codex_style = ADAPTER.parse_event({**_unmock(MOCK_STOP), "turn_id": "other"})
    assert codex_style.turn_id is None


def test_prompt_text_is_kept_only_on_prompt_events() -> None:
    assert ADAPTER.parse_event(_unmock(MOCK_PROMPT)).prompt == "Synthetic prompt text"
    stray = ADAPTER.parse_event({**_unmock(MOCK_STOP), "prompt": "not a prompt event"})
    assert stray.prompt is None


@pytest.mark.parametrize("tool", sorted(EDIT_TOOLS))
def test_edit_tools_expose_file_path(tool: str) -> None:
    payload = _unmock(MOCK_PRE_EDIT)
    payload["tool_name"] = tool
    ev = ADAPTER.parse_event(payload)
    assert ev.is_tool_event
    assert ev.tool_name == tool
    assert ev.tool_use_id == "mock-tool-1"
    assert ev.file_path == "/mock/repo/src/a.py"
    assert ev.command is None
    assert ev.tool_input == payload["tool_input"]


def test_bash_exposes_command_and_not_file_path() -> None:
    ev = ADAPTER.parse_event(_unmock(MOCK_PRE_BASH))
    assert ev.command == MOCK_PRE_BASH["tool_input"]["command"]
    assert ev.file_path is None


def test_other_tools_expose_neither_path_nor_command() -> None:
    payload = _unmock(MOCK_PRE_EDIT)
    payload["tool_name"] = "Read"
    payload["tool_input"] = {"file_path": "/mock/repo/src/a.py", "command": "ignored"}
    ev = ADAPTER.parse_event(payload)
    assert ev.file_path is None
    assert ev.command is None


def test_post_write_keeps_tool_input_and_raw_response() -> None:
    payload = _unmock(MOCK_POST_WRITE)
    ev = ADAPTER.parse_event(payload)
    assert ev.file_path == "/mock/repo/src/b.py"
    assert ev.raw["tool_response"] == {"filePath": "/mock/repo/src/b.py", "type": "create"}


def test_child_agent_fields() -> None:
    parent = ADAPTER.parse_event(_unmock(MOCK_PRE_EDIT))
    child = ADAPTER.parse_event(_unmock(MOCK_CHILD_EDIT))
    assert parent.is_child is False
    assert parent.agent_id == ""
    assert child.is_child is True
    assert child.agent_id == "mock-agent-1"
    assert child.agent_type == "researcher"

    start = ADAPTER.parse_event(_unmock(MOCK_SUBAGENT_START))
    assert start.kind is EventKind.CHILD_START
    assert start.agent_id == "mock-agent-1"


def test_stop_hook_active_is_parsed() -> None:
    assert ADAPTER.parse_event(_unmock(MOCK_STOP)).stop_hook_active is False
    active = ADAPTER.parse_event({**_unmock(MOCK_STOP), "stop_hook_active": True})
    assert active.stop_hook_active is True


def test_parse_hook_input_accepts_json_text() -> None:
    payload = _unmock(MOCK_PRE_BASH)
    ev = parse_hook_input("claude", json.dumps(payload))
    assert ev == ADAPTER.parse_event(payload)


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("session_id", 123),
        ("prompt_id", 7),
        ("hook_event_name", ["Stop"]),
        ("cwd", {"path": "/mock"}),
        ("agent_id", 1),
        ("tool_name", 5),
        ("tool_use_id", 9.5),
        ("tool_input", "not-an-object"),
        ("tool_input", ["list"]),
        ("stop_hook_active", "true"),
        ("stop_hook_active", 1),
    ],
)
def test_wrong_field_types_raise_payload_error(key: str, bad: Any) -> None:
    payload = _unmock(MOCK_PRE_BASH)
    payload[key] = bad
    with pytest.raises(AdapterPayloadError, match=key):
        ADAPTER.parse_event(payload)


def test_wrong_nested_types_raise_payload_error() -> None:
    edit = _unmock(MOCK_PRE_EDIT)
    edit["tool_input"]["file_path"] = ["a.py"]
    with pytest.raises(AdapterPayloadError, match="file_path"):
        ADAPTER.parse_event(edit)

    bash = _unmock(MOCK_PRE_BASH)
    bash["tool_input"]["command"] = 42
    with pytest.raises(AdapterPayloadError, match="command"):
        ADAPTER.parse_event(bash)

    with pytest.raises(AdapterPayloadError, match="must be an object"):
        ADAPTER.parse_event(["not", "a", "mapping"])  # type: ignore[arg-type]


def test_null_optional_fields_are_treated_as_absent() -> None:
    payload = {**_unmock(MOCK_STOP), "prompt_id": None, "agent_id": None, "tool_input": None}
    ev = ADAPTER.parse_event(payload)
    assert ev.turn_id is None
    assert ev.agent_id == ""
    assert ev.tool_input == {}


# ---------------------------------------------------------------------------
# Output encoding
# ---------------------------------------------------------------------------


def test_allow_is_empty_exit_zero() -> None:
    out = ADAPTER.encode_allow()
    assert out.decision is DecisionKind.ALLOW
    assert out.stdout == ""
    assert out.exit_code == 0


def test_block_encodes_decision_and_reason() -> None:
    out = ADAPTER.encode_block("Record a rationale for src/a.py")
    assert out.decision is DecisionKind.BLOCK
    assert out.exit_code == 0
    assert out.as_json() == {"decision": "block", "reason": "Record a rationale for src/a.py"}


def test_rewrite_replaces_whole_input_and_changes_only_command() -> None:
    original = _unmock(MOCK_PRE_BASH)["tool_input"]
    snapshot = copy.deepcopy(original)
    new_cmd = "/mock/launcher record --cap 00ff <<'CTX'\n{}\nCTX"

    out = ADAPTER.encode_rewrite(original, new_cmd)

    assert out.decision is DecisionKind.REWRITE
    assert out.exit_code == 0
    body = out.as_json()
    assert body is not None
    assert set(body) == {"hookSpecificOutput"}
    hso = body["hookSpecificOutput"]
    assert hso["hookEventName"] == "PreToolUse"
    assert hso["permissionDecision"] == "allow"
    expected = {**snapshot, "command": new_cmd}
    assert hso["updatedInput"] == expected
    assert set(hso["updatedInput"]) == set(snapshot)
    assert original == snapshot, "encode_rewrite must not mutate the caller's input"


def test_rewrite_deep_copies_nested_fields() -> None:
    original = {"command": "echo", "extra": {"nested": [1, 2]}}
    out = ADAPTER.encode_rewrite(original, "echo hi")
    original["extra"]["nested"].append(3)
    body = out.as_json()
    assert body is not None
    assert body["hookSpecificOutput"]["updatedInput"]["extra"] == {"nested": [1, 2]}


def test_rewrite_rejects_bad_inputs() -> None:
    with pytest.raises(AdapterPayloadError, match="command"):
        ADAPTER.encode_rewrite({"file_path": "/mock/a.py"}, "echo")
    with pytest.raises(AdapterPayloadError, match="object"):
        ADAPTER.encode_rewrite("command", "echo")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="non-empty"):
        ADAPTER.encode_rewrite({"command": "echo"}, "  ")


# ---------------------------------------------------------------------------
# Probe plan and hook config
# ---------------------------------------------------------------------------


def test_plan_covers_p1_to_p12_in_order() -> None:
    plan = probe.build_plan()
    ids = [p["id"] for p in plan["probes"]]
    assert ids == [f"P{i}" for i in range(1, 13)]
    for entry in plan["probes"]:
        assert entry["question"]
        assert entry["steps"]
        assert entry["record"]
        assert entry["on_failure"]
    assert plan["live"] is False
    assert plan["config_target"] == ".claude/settings.local.json"
    json.dumps(plan)  # serializable


def test_hook_settings_shape() -> None:
    settings = probe.build_hook_settings("/mock/launcher")
    hooks = settings["hooks"]
    assert set(hooks) == set(probe.DOCUMENTED_EVENTS)
    assert "Interrupt" in hooks
    for groups in hooks.values():
        (group,) = groups
        assert "matcher" not in group
        (handler,) = group["hooks"]
        assert handler == {
            "type": "command",
            "command": "/mock/launcher hook --harness claude",
            "timeout": 1,
        }
        assert "async" not in handler

    with_capture = probe.build_hook_settings("/mock/launcher", capture="mock-capture")
    for groups in with_capture["hooks"].values():
        (group,) = groups
        assert [h["command"] for h in group["hooks"]] == [
            "/mock/launcher hook --harness claude",
            "mock-capture",
        ]


@pytest.mark.parametrize("launcher", ["", "/a b/ctx", "/ctx;rm", "/ctx|x", "$(x)", "/ctx>out"])
def test_hook_settings_reject_unsafe_launchers(launcher: str) -> None:
    with pytest.raises(probe.ProbeError, match="Launcher"):
        probe.build_hook_settings(launcher)


def test_write_hook_config_only_into_disposable_repo(tmp_path: Path) -> None:
    repo = probe.prepare_disposable_repo(tmp_path)
    settings = probe.build_hook_settings("/mock/launcher")

    target = probe.write_hook_config(repo, settings)

    assert target == repo.resolve() / ".claude" / "settings.local.json"
    assert json.loads(target.read_text(encoding="utf-8")) == settings
    # Nothing else was written: no shared settings.json, no temp file.
    assert sorted(p.name for p in (repo / ".claude").iterdir()) == ["settings.local.json"]

    with pytest.raises(probe.ProbeError, match="already exists"):
        probe.write_hook_config(repo, settings)
    probe.write_hook_config(repo, {"hooks": {}}, overwrite=True)
    assert json.loads(target.read_text(encoding="utf-8")) == {"hooks": {}}


def test_write_hook_config_refuses_unmarked_directory(tmp_path: Path) -> None:
    plain = tmp_path / "project"
    plain.mkdir()
    with pytest.raises(probe.ProbeError, match="not a disposable"):
        probe.write_hook_config(plain, {"hooks": {}})
    assert not (plain / ".claude").exists()


def test_write_hook_config_refuses_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    repo = probe.prepare_disposable_repo(tmp_path)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: repo))
    with pytest.raises(probe.ProbeError, match="home"):
        probe.write_hook_config(repo, {"hooks": {}})


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_write_hook_config_refuses_symlinked_claude_dir(tmp_path: Path) -> None:
    repo = probe.prepare_disposable_repo(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (repo / ".claude").symlink_to(outside, target_is_directory=True)
    with pytest.raises(probe.ProbeError, match="symlink"):
        probe.write_hook_config(repo, {"hooks": {}})
    assert list(outside.iterdir()) == []


def test_prepare_disposable_repo_refuses_existing_dir(tmp_path: Path) -> None:
    probe.prepare_disposable_repo(tmp_path)
    with pytest.raises(FileExistsError):
        probe.prepare_disposable_repo(tmp_path)


# ---------------------------------------------------------------------------
# Sanitizer
# ---------------------------------------------------------------------------

_CAP_HEX = "ab" * 32  # synthetic 32-byte capability


def test_sanitizer_replaces_prompts_paths_output_and_capabilities() -> None:
    s = probe.Sanitizer()
    prompt = s.sanitize(_unmock(MOCK_PROMPT))
    assert prompt["prompt"] == probe.PROMPT
    assert prompt["cwd"] == probe.PATH
    assert prompt["transcript_path"] == probe.PATH
    assert prompt["hook_event_name"] == "UserPromptSubmit"
    assert prompt["permission_mode"] == "default"

    post = s.sanitize(_unmock(MOCK_POST_WRITE))
    assert post["tool_input"] == {"file_path": probe.PATH, "content": probe.OUTPUT}
    assert post["tool_response"] == probe.OUTPUT
    assert post["tool_name"] == "Write"

    edit = s.sanitize(_unmock(MOCK_PRE_EDIT))
    assert edit["tool_input"]["old_string"] == probe.OUTPUT
    assert edit["tool_input"]["replace_all"] is False

    bash = _unmock(MOCK_PRE_BASH)
    assert s.sanitize(bash)["tool_input"]["command"] == probe.COMMAND
    bash["tool_input"]["command"] = f"/mock/launcher record --cap {_CAP_HEX} <<'CTX'\n{{}}\nCTX"
    cleaned = s.sanitize(bash)
    assert cleaned["tool_input"]["command"] == probe.COMMAND_WITH_CAP
    assert cleaned["tool_input"]["timeout"] == 1000
    assert cleaned["tool_input"]["description"] == probe.TEXT

    stop = s.sanitize(_unmock(MOCK_STOP))
    assert stop["last_assistant_message"] == probe.PROMPT
    assert stop["stop_hook_active"] is False


def test_sanitizer_aliases_ids_preserving_equality() -> None:
    s = probe.Sanitizer()
    events = [s.sanitize(_unmock(m)) for m in (MOCK_PROMPT, MOCK_PRE_EDIT, MOCK_CHILD_EDIT)]
    assert events[0]["session_id"] == events[1]["session_id"] == events[2]["session_id"]
    assert events[0]["prompt_id"] == events[1]["prompt_id"]
    assert events[0]["session_id"] != events[0]["prompt_id"]
    assert events[1]["tool_use_id"] != events[2]["tool_use_id"]
    assert events[2]["agent_id"].startswith("<ID:")
    assert "mock-session-1" not in json.dumps(events)


def test_sanitizer_scrubs_unknown_strings_and_safe_value_leaks() -> None:
    s = probe.Sanitizer()
    out = s.sanitize(
        {
            "hook_event_name": "PreToolUse",
            "agent_type": f"/mock/home/agent {_CAP_HEX}",
            "background_tasks": [{"label": "secret job", "pid": 4}],
            "nested": {"path": "C:\\mock\\file.txt", "flag": True},
        }
    )
    assert out["agent_type"] == f"{probe.PATH} {probe.CAP}"
    assert out["background_tasks"] == [{"label": probe.TEXT, "pid": 4}]
    assert out["nested"] == {"path": probe.PATH, "flag": True}
    assert probe.find_leaks(out) == []


def test_find_leaks_flags_raw_values() -> None:
    leaks = probe.find_leaks(
        {
            "hook_event_name": "Stop",
            "tool_name": "/mock/abs/path",
            "free": "plain text",
            "ok": "<PROMPT>",
            "cap": _CAP_HEX,
        }
    )
    assert sorted(leaks) == ["$.cap", "$.free", "$.tool_name"]


def test_save_sanitized_writes_only_clean_output(tmp_path: Path) -> None:
    out = tmp_path / "claude-events.json"
    payloads = [_unmock(m) for m in ALL_MOCKS.values()]
    probe.save_sanitized(out, payloads)

    text = out.read_text(encoding="utf-8")
    saved = json.loads(text)
    assert len(saved) == len(payloads)
    assert probe.find_leaks(saved) == []
    for raw in ("Synthetic prompt text", "/mock/", "mock-session-1", "x = 1", "researcher "):
        assert raw not in text
    assert {e["hook_event_name"] for e in saved} >= set(EVENT_KINDS)


def test_save_sanitized_refuses_on_leak(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "leak.json"
    monkeypatch.setattr(probe.Sanitizer, "sanitize", lambda self, value, key=None: value)
    with pytest.raises(probe.SanitizationError, match="Refusing to save"):
        probe.save_sanitized(out, [_unmock(MOCK_PROMPT)])
    assert not out.exists()


# ---------------------------------------------------------------------------
# CLI: dry-run, config, sanitize, and live refusal
# ---------------------------------------------------------------------------


@pytest.fixture
def no_subprocess(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail the test if anything tries to spawn a process (a harness launch)."""

    def _forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("probe must not spawn processes in these paths")

    for name in ("run", "Popen", "call", "check_call", "check_output"):
        monkeypatch.setattr(subprocess, name, _forbidden)


def test_cli_default_prints_dry_run_plan(
    no_subprocess: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert probe.main([]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["live"] is False
    assert len(plan["probes"]) == 12


@pytest.mark.parametrize(
    "argv",
    [["--live"], ["--live", "--approved-scope", "   "], ["--approved-scope", "P1 only"]],
)
def test_cli_refuses_live_without_explicit_scope(
    argv: list[str], no_subprocess: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert probe.main(argv) == 2
    err = capsys.readouterr().err
    assert "--approved-scope" in err or "--live" in err


def test_cli_live_with_scope_still_launches_nothing(
    no_subprocess: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert probe.main(["--live", "--approved-scope", "P1 to P12, disposable repo"]) == 3
    assert "Nothing was launched" in capsys.readouterr().err


def test_check_live_authorization() -> None:
    probe.check_live_authorization(False, None)
    probe.check_live_authorization(True, "approved scope text")
    with pytest.raises(probe.LiveProbeRefused):
        probe.check_live_authorization(True, None)


def test_cli_write_config(tmp_path: Path, no_subprocess: None) -> None:
    repo = probe.prepare_disposable_repo(tmp_path)
    launcher = tmp_path / "ctx-launcher"
    rc = probe.main(["--repo", str(repo), "--write-config", "--launcher", str(launcher)])
    assert rc == 0
    settings = json.loads((repo / ".claude" / "settings.local.json").read_text(encoding="utf-8"))
    assert set(settings["hooks"]) == set(probe.DOCUMENTED_EVENTS)


@pytest.mark.parametrize(
    "extra",
    [["--launcher", "relative/ctx"], []],
)
def test_cli_write_config_needs_absolute_launcher(
    tmp_path: Path, extra: list[str], no_subprocess: None
) -> None:
    repo = probe.prepare_disposable_repo(tmp_path)
    assert probe.main(["--repo", str(repo), "--write-config", *extra]) == 2
    assert not (repo / ".claude").exists()


def test_cli_write_config_refuses_unmarked_repo(tmp_path: Path, no_subprocess: None) -> None:
    launcher = tmp_path / "ctx-launcher"
    assert probe.main(["--repo", str(tmp_path), "--write-config", "--launcher", str(launcher)]) == 2
    assert not (tmp_path / ".claude").exists()


def test_cli_sanitize_jsonl(tmp_path: Path, no_subprocess: None) -> None:
    raw = tmp_path / "raw.jsonl"
    raw.write_text(
        "\n".join(json.dumps(_unmock(m)) for m in (MOCK_PROMPT, MOCK_STOP)) + "\n",
        encoding="utf-8",
    )
    out = tmp_path / "clean.json"
    assert probe.main(["--sanitize", str(raw), "--out", str(out)]) == 0
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert [e["hook_event_name"] for e in saved] == ["UserPromptSubmit", "Stop"]
    assert saved[0]["session_id"] == saved[1]["session_id"]
    assert probe.find_leaks(saved) == []


def test_cli_sanitize_needs_out(tmp_path: Path, no_subprocess: None) -> None:
    raw = tmp_path / "raw.json"
    raw.write_text(json.dumps(_unmock(MOCK_STOP)), encoding="utf-8")
    assert probe.main(["--sanitize", str(raw)]) == 2


# ---------------------------------------------------------------------------
# Review fixes: reason enums, exclusive temp file, capture-time sanitizing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("reason", ["stop", "permission_denied", "rate_limit", "prompt_input_exit"])
def test_sanitizer_keeps_known_reason_enums(reason: str) -> None:
    out = probe.Sanitizer().sanitize({"hook_event_name": "Interrupt", "reason": reason})
    assert out["reason"] == reason
    assert probe.find_leaks(out) == []


def test_sanitizer_redacts_free_text_reason() -> None:
    out = probe.Sanitizer().sanitize({"reason": "Record a rationale for /mock/a.py"})
    assert out["reason"] == probe.PROMPT
    assert probe.find_leaks({"reason": "free text"}) == ["$.reason"]


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_write_hook_config_refuses_symlinked_tmp(tmp_path: Path) -> None:
    repo = probe.prepare_disposable_repo(tmp_path)
    (repo / ".claude").mkdir()
    victim = tmp_path / "victim.txt"
    victim.write_text("original", encoding="utf-8")
    (repo / ".claude" / "settings.local.json.tmp").symlink_to(victim)
    with pytest.raises(FileExistsError):
        probe.write_hook_config(repo, {"hooks": {}})
    assert victim.read_text(encoding="utf-8") == "original"
    assert not (repo / ".claude" / "settings.local.json").exists()


def test_prepare_capture_dir_needs_marker_and_writes_salt(tmp_path: Path) -> None:
    with pytest.raises(probe.ProbeError, match="not a disposable"):
        probe.prepare_capture_dir(tmp_path)
    repo = probe.prepare_disposable_repo(tmp_path)
    out = probe.prepare_capture_dir(repo)
    assert out == repo.resolve() / probe.CAPTURE_DIRNAME
    assert len(bytes.fromhex((out / probe.SALT_NAME).read_text(encoding="utf-8"))) == 32
    with pytest.raises(FileExistsError):
        probe.prepare_capture_dir(repo)


def test_capture_sanitizes_before_writing(tmp_path: Path) -> None:
    out = probe.prepare_capture_dir(probe.prepare_disposable_repo(tmp_path))
    for mock in (MOCK_PROMPT, MOCK_PRE_EDIT, MOCK_STOP, MOCK_INTERRUPT):
        probe.capture(json.dumps(_unmock(mock)), out, now_ms=1)

    text = (out / probe.EVENTS_NAME).read_text(encoding="utf-8")
    for raw in ("Synthetic prompt text", "/mock/", "mock-session-1", "mock-prompt-1", "x = 1"):
        assert raw not in text
    records = [json.loads(line) for line in text.splitlines()]
    events = [r["event"] for r in records]
    assert [e["hook_event_name"] for e in events] == [
        "UserPromptSubmit",
        "PreToolUse",
        "Stop",
        "Interrupt",
    ]
    # Pseudonyms match across separate capture calls (separate hook processes).
    assert len({e["session_id"] for e in events}) == 1
    assert events[0]["prompt_id"] == events[1]["prompt_id"] == events[3]["prompt_id"]
    assert events[3]["reason"] == "stop"
    assert events[3]["source"] == "user"
    assert all(r["captured_at_ms"] == 1 for r in records)
    assert probe.find_leaks(events) == []


def test_capture_hook_fails_open_and_logs_only_error_type(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out = probe.prepare_capture_dir(probe.prepare_disposable_repo(tmp_path))
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json /mock/secret"))
    assert probe.main(["--capture", "--out", str(out)]) == 0
    assert not (out / probe.EVENTS_NAME).exists()
    errors = (out / probe.ERRORS_NAME).read_text(encoding="utf-8")
    assert "JSONDecodeError" in errors
    assert "/mock/secret" not in errors
    assert capsys.readouterr().out == ""


def test_capture_refuses_without_salt(tmp_path: Path) -> None:
    with pytest.raises(probe.ProbeError, match="salt"):
        probe.capture(json.dumps(_unmock(MOCK_STOP)), tmp_path)
    assert not (tmp_path / probe.EVENTS_NAME).exists()


def test_capture_command_runs_this_file_isolated(tmp_path: Path) -> None:
    cmd = probe.capture_command(tmp_path / "caps", python="/mock/python")
    assert cmd.startswith("/mock/python -I ")
    assert "--capture --out" in cmd
    assert Path(probe.__file__).name in cmd


def test_cli_write_config_wires_sanitizing_capture(tmp_path: Path, no_subprocess: None) -> None:
    repo = probe.prepare_disposable_repo(tmp_path)
    launcher = tmp_path / "ctx-launcher"
    assert probe.main(["--repo", str(repo), "--write-config", "--launcher", str(launcher)]) == 0
    settings = json.loads((repo / ".claude" / "settings.local.json").read_text(encoding="utf-8"))
    handlers = settings["hooks"]["Interrupt"][0]["hooks"]
    assert len(handlers) == 2
    assert "--capture" in handlers[1]["command"]
    assert (repo / probe.CAPTURE_DIRNAME / probe.SALT_NAME).is_file()
