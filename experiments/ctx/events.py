"""Shared normalized event types and hook output models for ``experiments.ctx``."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class EventKind(StrEnum):
    """Canonical harness-neutral hook event kinds (M1 spec sections 5 and 7)."""

    SESSION_START = "session_start"
    SESSION_END = "session_end"
    PROMPT = "prompt"
    PRE_TOOL = "pre_tool"
    POST_TOOL = "post_tool"
    TOOL_FAILURE = "tool_failure"
    STOP = "stop"
    STOP_FAILURE = "stop_failure"
    CHILD_START = "child_start"
    CHILD_STOP = "child_stop"
    INTERRUPT = "interrupt"
    UNKNOWN = "unknown"


class DecisionKind(StrEnum):
    """Canonical hook response decisions (M1 spec sections 5 and 6)."""

    ALLOW = "allow"
    BLOCK = "block"
    REWRITE = "rewrite"


@dataclass(frozen=True, slots=True)
class Event:
    """Normalized hook event produced by a harness adapter.

    Fields align with the M1 harness contract (section 5), capability binding
    (section 6), turn lifecycle (section 7), and SQLite schema (section 9).
    """

    harness: str
    kind: EventKind
    raw_event_name: str = ""
    worktree: str = ""
    session_id: str = ""
    turn_id: str | None = None
    agent_id: str = ""
    agent_type: str = ""
    tool_name: str | None = None
    tool_use_id: str | None = None
    tool_input: dict[str, Any] = field(default_factory=dict)
    file_path: str | None = None
    command: str | None = None
    prompt: str | None = None
    stop_hook_active: bool = False
    is_error: bool = False
    timestamp_ms: int | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_child(self) -> bool:
        """Return True when the event originated from a subagent."""
        return bool(self.agent_id)

    @property
    def is_tool_event(self) -> bool:
        """Return True for pre-tool, post-tool, and tool-failure events."""
        return self.kind in (
            EventKind.PRE_TOOL,
            EventKind.POST_TOOL,
            EventKind.TOOL_FAILURE,
        )


@dataclass(frozen=True, slots=True)
class HookOutput:
    """Encoded hook stdout payload and process exit code."""

    decision: DecisionKind = DecisionKind.ALLOW
    stdout: str = ""
    exit_code: int = 0

    def as_json(self) -> dict[str, Any] | None:
        """Decode ``stdout`` as a JSON object, or return ``None`` if empty."""
        if not self.stdout:
            return None
        parsed = json.loads(self.stdout)
        if not isinstance(parsed, dict):
            raise ValueError("HookOutput stdout must encode a JSON object")
        return parsed


__all__ = [
    "DecisionKind",
    "Event",
    "EventKind",
    "HookOutput",
]
