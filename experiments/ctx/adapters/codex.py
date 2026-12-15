"""Codex CLI hook adapter for ``experiments.ctx`` (M1 spec sections 5 to 7).

Every payload fact here comes from an extracted summary of the Codex hooks page
(https://learn.chatgpt.com/docs/hooks) and is a hypothesis until the T1 probes
(``experiments/ctx/probes/codex.py``) confirm it against an installed build:

- stdin carries ``session_id``, ``turn_id`` (turn-scoped events, including
  Stop), ``transcript_path`` (format not stable), ``cwd``, ``hook_event_name``,
  ``model`` and ``permission_mode``. Tool events add ``tool_name``,
  ``tool_use_id`` and ``tool_input``; PostToolUse adds ``tool_response``.
- Shell and ``apply_patch`` both use ``tool_input.command``. ``apply_patch`` is
  also matchable as ``Edit``/``Write`` and its command holds patch text with
  ``*** Add File:``, ``*** Update File:``, ``*** Delete File:`` and
  ``*** Move to:`` headers. P5 confirms the exact grammar.
- SubagentStart/SubagentStop carry ``agent_id`` and ``agent_type`` and reuse the
  parent ``session_id``. ``agent_id`` on tool events is undocumented (P4).
- A rewrite is PreToolUse ``hookSpecificOutput`` with
  ``permissionDecision: "allow"`` and ``updatedInput``; Codex rejects
  ``updatedInput`` without allow.

The adapter never invents IDs: absent ``turn_id`` stays ``None`` and absent
``session_id``/``agent_id`` stay empty strings.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from experiments.ctx.adapters import AdapterPayloadError, BaseAdapter
from experiments.ctx.events import DecisionKind, Event, EventKind, HookOutput

HARNESS = "codex"

#: Codex ``hook_event_name`` to canonical kind. Events with no M1 role
#: (PermissionRequest, PreCompact, PostCompact, Pre/PostModelRequest) and any
#: name not listed map to ``EventKind.UNKNOWN`` with the raw name preserved.
EVENT_KINDS: Mapping[str, EventKind] = {
    "SessionStart": EventKind.SESSION_START,
    "SessionEnd": EventKind.SESSION_END,
    "UserPromptSubmit": EventKind.PROMPT,
    "PreToolUse": EventKind.PRE_TOOL,
    "PostToolUse": EventKind.POST_TOOL,
    "Stop": EventKind.STOP,
    "SubagentStart": EventKind.CHILD_START,
    "SubagentStop": EventKind.CHILD_STOP,
    "Interrupt": EventKind.INTERRUPT,
}

#: Tool names whose ``tool_input.command`` is ``apply_patch`` text.
PATCH_TOOL_NAMES: frozenset[str] = frozenset({"apply_patch", "Edit", "Write"})

PATCH_BEGIN = "*** Begin Patch"
_FILE_HEADER_RE = re.compile(r"^\*\*\* (Add|Update|Delete) File: (.+)$")
_MOVE_HEADER_RE = re.compile(r"^\*\*\* Move to: (.+)$")


@dataclass(frozen=True, slots=True)
class PatchOp:
    """One file operation parsed from ``apply_patch`` text.

    ``action`` is ``add``, ``update`` or ``delete``. A ``*** Move to:`` header
    sets ``move_to`` on the preceding update; an orphan move header (no
    preceding update) is kept as ``action="move"`` so the path still counts.
    """

    action: str
    path: str
    move_to: str | None = None


def parse_patch(text: str) -> tuple[PatchOp, ...]:
    """Parse ``apply_patch`` headers from ``text`` into ordered operations.

    Only header lines are read; hunk bodies are ignored. Body lines in the
    documented grammar start with ``+``, ``-``, space or ``@@``, so they cannot
    collide with ``*** `` headers. Unknown ``*** `` lines are skipped.
    """
    ops: list[PatchOp] = []
    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r")
        header = _FILE_HEADER_RE.match(line)
        if header:
            ops.append(PatchOp(action=header.group(1).lower(), path=header.group(2).strip()))
            continue
        move = _MOVE_HEADER_RE.match(line)
        if move:
            target = move.group(1).strip()
            last = ops[-1] if ops else None
            if last is not None and last.action == "update" and last.move_to is None:
                ops[-1] = PatchOp(action="update", path=last.path, move_to=target)
            else:
                ops.append(PatchOp(action="move", path=target))
    return tuple(ops)


def patch_paths(text: str) -> list[str]:
    """Return every path a patch touches, in first-seen order, without duplicates.

    A move contributes both its source and its destination.
    """
    seen: dict[str, None] = {}
    for op in parse_patch(text):
        seen.setdefault(op.path, None)
        if op.move_to is not None:
            seen.setdefault(op.move_to, None)
    return list(seen)


def is_patch_command(tool_name: str | None, command: str | None) -> bool:
    """Return True when ``command`` should be read as ``apply_patch`` text.

    True for the patch tool names, and for any command containing a
    ``*** Begin Patch`` line (shell-invoked ``apply_patch`` heredocs).
    """
    if not command:
        return False
    if tool_name in PATCH_TOOL_NAMES:
        return True
    return any(line.rstrip("\r") == PATCH_BEGIN for line in command.splitlines())


def affected_paths(event: Event) -> list[str]:
    """Return all paths an ``apply_patch`` tool event touches (empty otherwise).

    This is the documented home for the full path list. ``Event.file_path`` is
    set only when exactly one path is affected. The list is not stored in
    ``Event.tool_input`` because that dict may be echoed back to Codex in a
    rewrite.
    """
    if not is_patch_command(event.tool_name, event.command):
        return []
    return patch_paths(event.command or "")


def _opt_str(payload: Mapping[str, Any], key: str) -> str | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise AdapterPayloadError(
            f"Codex field {key!r} must be a string, got {type(value).__name__}"
        )
    return value


def _opt_bool(payload: Mapping[str, Any], key: str) -> bool:
    value = payload.get(key)
    if value is None:
        return False
    if not isinstance(value, bool):
        raise AdapterPayloadError(
            f"Codex field {key!r} must be a boolean, got {type(value).__name__}"
        )
    return value


class CodexAdapter(BaseAdapter):
    """Normalize Codex CLI hook payloads and encode Codex hook output."""

    name = HARNESS

    def parse_event(self, payload: Mapping[str, Any]) -> Event:
        """Normalize a Codex hook JSON object into an :class:`Event`."""
        if not isinstance(payload, Mapping):
            raise AdapterPayloadError(
                f"Codex hook payload must be an object, got {type(payload).__name__}"
            )
        raw_name = _opt_str(payload, "hook_event_name") or ""
        kind = EVENT_KINDS.get(raw_name, EventKind.UNKNOWN)

        raw_tool_input = payload.get("tool_input")
        if raw_tool_input is None:
            tool_input: dict[str, Any] = {}
        elif isinstance(raw_tool_input, Mapping):
            tool_input = dict(raw_tool_input)
        else:
            raise AdapterPayloadError(
                f"Codex field 'tool_input' must be an object, got {type(raw_tool_input).__name__}"
            )

        tool_name = _opt_str(payload, "tool_name")
        command = _opt_str(tool_input, "command")
        file_path: str | None = None
        if is_patch_command(tool_name, command):
            paths = patch_paths(command or "")
            if len(paths) == 1:
                file_path = paths[0]

        return Event(
            harness=HARNESS,
            kind=kind,
            raw_event_name=raw_name,
            worktree=_opt_str(payload, "cwd") or "",
            session_id=_opt_str(payload, "session_id") or "",
            turn_id=_opt_str(payload, "turn_id"),
            agent_id=_opt_str(payload, "agent_id") or "",
            agent_type=_opt_str(payload, "agent_type") or "",
            tool_name=tool_name,
            tool_use_id=_opt_str(payload, "tool_use_id"),
            tool_input=tool_input,
            file_path=file_path,
            command=command,
            prompt=_opt_str(payload, "prompt"),
            stop_hook_active=_opt_bool(payload, "stop_hook_active"),
            raw=dict(payload),
        )

    def encode_rewrite(
        self,
        original_input: Mapping[str, Any],
        rewritten_command: str,
    ) -> HookOutput:
        """Encode a PreToolUse rewrite that changes only ``command``.

        Codex accepts ``updatedInput`` only together with
        ``permissionDecision: "allow"``. The full original input is echoed back
        with only ``command`` replaced (spec section 6, step 3).
        """
        if not isinstance(original_input, Mapping):
            raise ValueError("original_input must be a mapping")
        if not isinstance(original_input.get("command"), str):
            raise ValueError("Codex rewrite requires a string 'command' in the original input")
        if not isinstance(rewritten_command, str) or not rewritten_command.strip():
            raise ValueError("rewritten_command must be a non-empty string")
        updated = dict(original_input)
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


ADAPTER = CodexAdapter()

__all__ = [
    "ADAPTER",
    "EVENT_KINDS",
    "HARNESS",
    "PATCH_TOOL_NAMES",
    "CodexAdapter",
    "PatchOp",
    "affected_paths",
    "is_patch_command",
    "parse_patch",
    "patch_paths",
]
