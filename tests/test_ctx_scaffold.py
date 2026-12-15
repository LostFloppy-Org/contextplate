"""Unit tests for the ``experiments.ctx`` scaffold, event model, and adapter registry."""

from __future__ import annotations

import json
import subprocess
import sys
import types
from collections.abc import Mapping
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if not (REPO_ROOT / "experiments").is_dir():
    pytest.importorskip("experiments.ctx")

from experiments.ctx import (  # noqa: E402
    KNOWN_HARNESSES,
    AdapterError,
    AdapterNotImplementedError,
    AdapterPayloadError,
    BaseAdapter,
    DecisionKind,
    Event,
    EventKind,
    HarnessAdapter,
    HookOutput,
    UnknownHarnessError,
    available_harnesses,
    encode_allow,
    encode_block,
    encode_rewrite,
    get_adapter,
    parse_hook_input,
    register_adapter,
    unregister_adapter,
)
from experiments.ctx.__main__ import SUBCOMMANDS, main  # noqa: E402
from experiments.ctx.adapters import clear_adapters  # noqa: E402


class _FakeAdapter(BaseAdapter):
    """Minimal concrete adapter for testing registry and helper dispatch."""

    name = "fake"

    def parse_event(self, payload: Mapping[str, Any]) -> Event:
        tool_input = payload.get("tool_input") or {}
        return Event(
            harness=self.name,
            kind=EventKind(payload.get("kind", EventKind.PRE_TOOL)),
            raw_event_name=str(payload.get("hook_event_name", "PreToolUse")),
            worktree=str(payload.get("cwd", "")),
            session_id=str(payload.get("session_id", "")),
            turn_id=payload.get("turn_id"),
            agent_id=str(payload.get("agent_id", "")),
            tool_name=payload.get("tool_name"),
            tool_use_id=payload.get("tool_use_id"),
            tool_input=dict(tool_input),
            file_path=tool_input.get("file_path"),
            command=tool_input.get("command"),
            stop_hook_active=bool(payload.get("stop_hook_active", False)),
            raw=dict(payload),
        )

    def encode_rewrite(
        self,
        original_input: Mapping[str, Any],
        rewritten_command: str,
    ) -> HookOutput:
        updated = dict(original_input)
        updated["command"] = rewritten_command
        return HookOutput(
            decision=DecisionKind.REWRITE,
            stdout=json.dumps({"updatedInput": updated}, separators=(",", ":")),
            exit_code=0,
        )


@pytest.fixture(autouse=True)
def _isolate_adapter_registry() -> Any:
    """Keep the global adapter registry clean across tests."""
    clear_adapters()
    yield
    clear_adapters()


# ---------------------------------------------------------------------------
# CLI subcommands and lazy loading
# ---------------------------------------------------------------------------


def test_subcommands_match_spec() -> None:
    expected = {"hook", "record", "probe", "bench", "evaluate", "report"}
    assert set(SUBCOMMANDS) == expected


@pytest.mark.parametrize("flag", ["-h", "--help"])
def test_cli_help_lists_all_subcommands_without_importing_them(
    flag: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rc = main([flag])
    captured = capsys.readouterr()

    assert rc == 0
    assert captured.err == ""
    for name, (module_name, _) in SUBCOMMANDS.items():
        assert name in captured.out
        assert module_name not in sys.modules


def test_cli_no_args_returns_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main([])
    captured = capsys.readouterr()

    assert rc == 2
    assert "COMMAND" in captured.err


def test_cli_unknown_subcommand_returns_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    rc = main(["bogus"])
    captured = capsys.readouterr()

    assert rc == 2
    assert "invalid command 'bogus'" in captured.err
    for name in SUBCOMMANDS:
        assert name in captured.err


@pytest.mark.parametrize("subcommand", sorted(SUBCOMMANDS))
def test_cli_unimplemented_subcommand_returns_clean_error(
    subcommand: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    module_name, _ = SUBCOMMANDS[subcommand]
    monkeypatch.delitem(sys.modules, module_name, raising=False)

    # Simulate missing module even if a later branch adds the file.
    def _raise_missing(name: str) -> Any:
        raise ModuleNotFoundError(f"No module named {name!r}", name=name)

    monkeypatch.setattr("experiments.ctx.__main__.importlib.import_module", _raise_missing)

    rc = main([subcommand, "--flag"])
    captured = capsys.readouterr()

    assert rc == 1
    assert captured.out == ""
    assert subcommand in captured.err
    assert "not implemented yet" in captured.err


def test_cli_lazy_dispatch_forwards_all_args_including_help(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    received: list[list[str]] = []
    fake_mod = types.ModuleType("experiments.ctx.probe")

    def _fake_main(argv: list[str]) -> int:
        received.append(argv)
        return 7

    fake_mod.main = _fake_main  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "experiments.ctx.probe", fake_mod)

    rc = main(["probe", "--harness", "all", "--assert", "--help"])

    assert rc == 7
    assert received == [["--harness", "all", "--assert", "--help"]]


def test_cli_dispatch_treats_none_return_as_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_mod = types.ModuleType("experiments.ctx.report")
    fake_mod.main = lambda argv: None  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "experiments.ctx.report", fake_mod)

    assert main(["report"]) == 0


def test_cli_dispatch_missing_main_callable(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake_mod = types.ModuleType("experiments.ctx.bench")
    monkeypatch.setitem(sys.modules, "experiments.ctx.bench", fake_mod)

    rc = main(["bench"])
    captured = capsys.readouterr()

    assert rc == 1
    assert "callable main()" in captured.err


def test_cli_dispatch_propagates_internal_import_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _raise_inner(name: str) -> Any:
        raise ModuleNotFoundError("No module named 'some_inner_dep'", name="some_inner_dep")

    monkeypatch.setattr("experiments.ctx.__main__.importlib.import_module", _raise_inner)

    with pytest.raises(ModuleNotFoundError, match="some_inner_dep"):
        main(["hook"])


def test_python_m_experiments_ctx_help() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "experiments.ctx", "--help"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    for name in SUBCOMMANDS:
        assert name in proc.stdout


# ---------------------------------------------------------------------------
# Event dataclass and HookOutput
# ---------------------------------------------------------------------------


def test_event_kinds_cover_m1_harness_contract() -> None:
    expected = {
        "session_start",
        "session_end",
        "prompt",
        "pre_tool",
        "post_tool",
        "tool_failure",
        "stop",
        "stop_failure",
        "child_start",
        "child_stop",
        "interrupt",
        "unknown",
    }
    assert {kind.value for kind in EventKind} == expected


def test_event_defaults_and_properties() -> None:
    ev = Event(harness="claude", kind=EventKind.STOP)

    assert ev.harness == "claude"
    assert ev.kind is EventKind.STOP
    assert ev.raw_event_name == ""
    assert ev.worktree == ""
    assert ev.session_id == ""
    assert ev.turn_id is None
    assert ev.agent_id == ""
    assert ev.agent_type == ""
    assert ev.tool_name is None
    assert ev.tool_use_id is None
    assert ev.tool_input == {}
    assert ev.file_path is None
    assert ev.command is None
    assert ev.prompt is None
    assert ev.stop_hook_active is False
    assert ev.is_error is False
    assert ev.timestamp_ms is None
    assert ev.raw == {}
    assert ev.is_child is False
    assert ev.is_tool_event is False


def test_event_full_fields_and_frozen() -> None:
    ev = Event(
        harness="codex",
        kind=EventKind.PRE_TOOL,
        raw_event_name="PreToolUse",
        worktree="/tmp/repo",
        session_id="sess-1",
        turn_id="turn-42",
        agent_id="child-7",
        agent_type="researcher",
        tool_name="Bash",
        tool_use_id="call-9",
        tool_input={"command": "ctx record <<'CTX'\n{}\nCTX"},
        file_path=None,
        command="ctx record <<'CTX'\n{}\nCTX",
        prompt=None,
        stop_hook_active=False,
        is_error=False,
        timestamp_ms=1_700_000_000_000,
        raw={"hook_event_name": "PreToolUse"},
    )

    assert ev.is_child is True
    assert ev.is_tool_event is True
    with pytest.raises(FrozenInstanceError):
        ev.session_id = "other"  # type: ignore[misc]


def test_hook_output_as_json() -> None:
    allow = HookOutput()
    assert allow.decision is DecisionKind.ALLOW
    assert allow.exit_code == 0
    assert allow.as_json() is None

    block = HookOutput(
        decision=DecisionKind.BLOCK,
        stdout='{"decision":"block","reason":"record rationale"}',
        exit_code=0,
    )
    assert block.as_json() == {"decision": "block", "reason": "record rationale"}

    bad = HookOutput(decision=DecisionKind.BLOCK, stdout="[1, 2]", exit_code=0)
    with pytest.raises(ValueError, match="JSON object"):
        bad.as_json()


# ---------------------------------------------------------------------------
# Adapter interface, registry, and lazy loading
# ---------------------------------------------------------------------------


def test_known_harnesses_include_claude_and_codex() -> None:
    assert KNOWN_HARNESSES == ("claude", "codex")


def test_base_adapter_allow_and_block_encoding() -> None:
    adapter = _FakeAdapter()
    assert isinstance(adapter, HarnessAdapter)

    allow = adapter.encode_allow()
    assert allow == HookOutput(decision=DecisionKind.ALLOW, stdout="", exit_code=0)

    block = adapter.encode_block("Uncovered edits in src/a.py")
    assert block.decision is DecisionKind.BLOCK
    assert block.exit_code == 0
    assert block.as_json() == {
        "decision": "block",
        "reason": "Uncovered edits in src/a.py",
    }

    with pytest.raises(ValueError, match="non-empty"):
        adapter.encode_block("   ")


def test_register_lookup_overwrite_and_unregister() -> None:
    adapter = _FakeAdapter()
    register_adapter(adapter)

    assert get_adapter("fake") is adapter
    assert get_adapter("  FAKE  ") is adapter
    assert "fake" in available_harnesses()

    with pytest.raises(ValueError, match="already registered"):
        register_adapter(adapter)

    replacement = _FakeAdapter()
    register_adapter(replacement, overwrite=True)
    assert get_adapter("fake") is replacement

    unregister_adapter("fake")
    with pytest.raises(UnknownHarnessError):
        get_adapter("fake")


def test_register_rejects_invalid_adapter_and_name() -> None:
    with pytest.raises(TypeError, match="HarnessAdapter"):
        register_adapter(object())  # type: ignore[arg-type]

    bad_name = _FakeAdapter()
    bad_name.name = "bad-name!"
    with pytest.raises(ValueError, match="Invalid harness name"):
        register_adapter(bad_name)


def test_unknown_and_unimplemented_harnesses(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(UnknownHarnessError):
        get_adapter("not-valid-name!")

    with pytest.raises(UnknownHarnessError):
        get_adapter("nonexistent_harness")

    def _raise_missing(name: str) -> Any:
        raise ModuleNotFoundError(f"No module named {name!r}", name=name)

    monkeypatch.setattr("experiments.ctx.adapters.importlib.import_module", _raise_missing)
    for harness in KNOWN_HARNESSES:
        with pytest.raises(AdapterNotImplementedError, match=harness):
            get_adapter(harness)


def test_lazy_adapter_discovery_via_adapter_constant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = _FakeAdapter()
    adapter.name = "lazy_const"
    mod = types.ModuleType("experiments.ctx.adapters.lazy_const")
    mod.ADAPTER = adapter  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "experiments.ctx.adapters.lazy_const", mod)

    resolved = get_adapter("lazy_const")
    assert resolved is adapter


def test_lazy_adapter_discovery_via_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = _FakeAdapter()
    adapter.name = "lazy_factory"
    mod = types.ModuleType("experiments.ctx.adapters.lazy_factory")
    mod.get_adapter = lambda: adapter  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "experiments.ctx.adapters.lazy_factory", mod)

    resolved = get_adapter("lazy_factory")
    assert resolved is adapter


def test_lazy_adapter_module_missing_export_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mod = types.ModuleType("experiments.ctx.adapters.broken")
    monkeypatch.setitem(sys.modules, "experiments.ctx.adapters.broken", mod)

    with pytest.raises(AdapterError, match="ADAPTER or get_adapter"):
        get_adapter("broken")


def test_lazy_adapter_propagates_internal_import_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _raise_inner(name: str) -> Any:
        raise ModuleNotFoundError("No module named 'missing_dep'", name="missing_dep")

    monkeypatch.setattr("experiments.ctx.adapters.importlib.import_module", _raise_inner)

    with pytest.raises(ModuleNotFoundError, match="missing_dep"):
        get_adapter("claude")


def test_parse_hook_input_and_encode_helpers() -> None:
    register_adapter(_FakeAdapter())

    payload = {
        "kind": "pre_tool",
        "hook_event_name": "PreToolUse",
        "cwd": "/tmp/work",
        "session_id": "s-1",
        "turn_id": "t-1",
        "tool_name": "Bash",
        "tool_use_id": "u-1",
        "tool_input": {"command": "echo hi", "timeout": 1000},
    }

    ev_from_str = parse_hook_input("fake", json.dumps(payload))
    ev_from_bytes = parse_hook_input("fake", json.dumps(payload).encode("utf-8"))
    ev_from_map = parse_hook_input("fake", payload)

    assert ev_from_str == ev_from_bytes == ev_from_map
    assert ev_from_str.harness == "fake"
    assert ev_from_str.kind is EventKind.PRE_TOOL
    assert ev_from_str.command == "echo hi"

    assert encode_allow("fake") == HookOutput(decision=DecisionKind.ALLOW, stdout="", exit_code=0)
    assert encode_block("fake", "Need rationale").as_json() == {
        "decision": "block",
        "reason": "Need rationale",
    }

    rewritten = encode_rewrite("fake", payload["tool_input"], "/abs/ctx record --cap abc")
    assert rewritten.decision is DecisionKind.REWRITE
    assert rewritten.exit_code == 0
    assert rewritten.as_json() == {
        "updatedInput": {"command": "/abs/ctx record --cap abc", "timeout": 1000}
    }


def test_parse_hook_input_rejects_malformed_payloads() -> None:
    register_adapter(_FakeAdapter())

    with pytest.raises(AdapterPayloadError, match="Invalid hook JSON"):
        parse_hook_input("fake", "{not json")

    with pytest.raises(AdapterPayloadError, match="must be an object"):
        parse_hook_input("fake", "[1, 2, 3]")

    with pytest.raises(AdapterPayloadError, match="Unsupported hook payload type"):
        parse_hook_input("fake", 123)  # type: ignore[arg-type]
