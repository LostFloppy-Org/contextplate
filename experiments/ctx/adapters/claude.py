"""Claude Code hook adapter for ``experiments.ctx``.

Every field name and event name below comes from the Claude Code hooks reference
(https://code.claude.com/docs/en/hooks) and is a hypothesis until the live T1
probes (M1 spec section 5, P1 to P12) confirm it against an installed version.

Rules this module follows:

- ``Event.turn_id`` comes only from ``prompt_id``. It is ``None`` when the harness
  omits it (the documented Stop example has none). IDs are never invented.
- Unknown or missing event names map to :attr:`EventKind.UNKNOWN`.
- A field with the wrong JSON type raises :class:`AdapterPayloadError`, so a
  schema change surfaces instead of being silently coerced.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from typing import Any

from experiments.ctx.adapters import AdapterPayloadError, BaseAdapter
from experiments.ctx.events import DecisionKind, Event, EventKind, HookOutput

HARNESS = "claude"

#: Claude Code ``hook_event_name`` to canonical kind. ``Interrupt`` is documented
#: (fires on Esc; matcher on ``source``: user, session or system); P6 confirms it.
EVENT_KINDS: dict[str, EventKind] = {
    "SessionStart": EventKind.SESSION_START,
    "SessionEnd": EventKind.SESSION_END,
    "UserPromptSubmit": EventKind.PROMPT,
    "PreToolUse": EventKind.PRE_TOOL,
    "PostToolUse": EventKind.POST_TOOL,
    "PostToolUseFailure": EventKind.TOOL_FAILURE,
    "Stop": EventKind.STOP,
    "StopFailure": EventKind.STOP_FAILURE,
    "SubagentStart": EventKind.CHILD_START,
    "SubagentStop": EventKind.CHILD_STOP,
    "Interrupt": EventKind.INTERRUPT,
}

#: Tools whose ``tool_input.file_path`` names the edited file.
EDIT_TOOLS: frozenset[str] = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})

#: Tools whose ``tool_input.command`` is a shell command (the rewrite target).
SHELL_TOOLS: frozenset[str] = frozenset({"Bash"})

_ERROR_KINDS = frozenset({EventKind.TOOL_FAILURE, EventKind.STOP_FAILURE})


def _opt_str(payload: Mapping[str, Any], key: str) -> str | None:
    """Return ``payload[key]`` as a string, ``None`` if absent or null."""
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise AdapterPayloadError(
            f"Claude hook field {key!r} must be a string, got {type(value).__name__}"
        )
    return value


def _opt_bool(payload: Mapping[str, Any], key: str) -> bool:
    value = payload.get(key)
    if value is None:
        return False
    # bool is checked explicitly: JSON 0/1 must not pass as a flag.
    if not isinstance(value, bool):
        raise AdapterPayloadError(
            f"Claude hook field {key!r} must be a boolean, got {type(value).__name__}"
        )
    return value


def _opt_mapping(payload: Mapping[str, Any], key: str) -> dict[str, Any]:
    value = payload.get(key)
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise AdapterPayloadError(
            f"Claude hook field {key!r} must be an object, got {type(value).__name__}"
        )
    return dict(value)


class ClaudeAdapter(BaseAdapter):
    """Normalize Claude Code hook stdin and encode its hook stdout."""

    name = HARNESS

    def parse_event(self, payload: Mapping[str, Any]) -> Event:
        """Normalize one Claude Code hook JSON object into an :class:`Event`."""
        if not isinstance(payload, Mapping):
            raise AdapterPayloadError(
                f"Claude hook payload must be an object, got {type(payload).__name__}"
            )

        raw_name = _opt_str(payload, "hook_event_name") or ""
        kind = EVENT_KINDS.get(raw_name, EventKind.UNKNOWN)

        tool_name = _opt_str(payload, "tool_name")
        tool_input = _opt_mapping(payload, "tool_input")

        file_path: str | None = None
        command: str | None = None
        if tool_name in EDIT_TOOLS:
            file_path = _opt_str(tool_input, "file_path")
        elif tool_name in SHELL_TOOLS:
            command = _opt_str(tool_input, "command")

        prompt = _opt_str(payload, "prompt") if kind is EventKind.PROMPT else None

        # An empty prompt_id is treated as absent so it can never key a turn.
        turn_id = _opt_str(payload, "prompt_id") or None

        return Event(
            harness=self.name,
            kind=kind,
            raw_event_name=raw_name,
            worktree=_opt_str(payload, "cwd") or "",
            session_id=_opt_str(payload, "session_id") or "",
            turn_id=turn_id,
            agent_id=_opt_str(payload, "agent_id") or "",
            agent_type=_opt_str(payload, "agent_type") or "",
            tool_name=tool_name,
            tool_use_id=_opt_str(payload, "tool_use_id"),
            tool_input=tool_input,
            file_path=file_path,
            command=command,
            prompt=prompt,
            stop_hook_active=_opt_bool(payload, "stop_hook_active"),
            is_error=kind in _ERROR_KINDS,
            raw=dict(payload),
        )

    def encode_rewrite(
        self,
        original_input: Mapping[str, Any],
        rewritten_command: str,
    ) -> HookOutput:
        """Encode a PreToolUse rewrite of a Bash ``command``.

        Claude Code's ``updatedInput`` replaces the whole tool input, so every
        original field is copied and only ``command`` changes. The documented
        rewrite requires ``permissionDecision: "allow"``; whether that bypasses a
        permission prompt the user would otherwise see is a P3 question (spec
        section 6 rejects any path that does).
        """
        if not isinstance(original_input, Mapping):
            raise AdapterPayloadError(
                f"Original tool input must be an object, got {type(original_input).__name__}"
            )
        if not isinstance(original_input.get("command"), str):
            raise AdapterPayloadError("Only a tool input with a string 'command' can be rewritten")
        if not isinstance(rewritten_command, str) or not rewritten_command.strip():
            raise ValueError("Rewritten command must be a non-empty string")

        updated = copy.deepcopy(dict(original_input))
        updated["command"] = rewritten_command
        payload = {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "allow",
                "updatedInput": updated,
            }
        }
        return HookOutput(
            decision=DecisionKind.REWRITE,
            stdout=json.dumps(payload, separators=(",", ":")),
            exit_code=0,
        )


ADAPTER = ClaudeAdapter()

__all__ = ["ADAPTER", "EDIT_TOOLS", "EVENT_KINDS", "HARNESS", "SHELL_TOOLS", "ClaudeAdapter"]
