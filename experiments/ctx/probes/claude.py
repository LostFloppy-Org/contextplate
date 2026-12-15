"""Offline plan, hook config and sanitizer for the Claude Code T1 probes (P1 to P12).

This module prepares the live run (M1 spec section 5) so the vendor-approved
session is short. It never launches a harness:

- ``build_plan`` returns the scripted P1 to P12 plan and the hook settings to use.
- ``write_hook_config`` writes those settings only into a disposable repository's
  ``.claude/settings.local.json``. It refuses any directory that lacks the
  disposable marker, so user and shared project settings are never touched.
- ``Sanitizer`` replaces prompts, paths, tool output and capabilities with
  placeholders. The ``--capture`` hook entry sanitizes each payload in memory
  before appending it, so raw payloads never reach disk; ``save_sanitized``
  likewise refuses to write anything that still leaks.
- ``main`` refuses ``--live`` unless ``--approved-scope`` is given, and even then
  stops: the live runner belongs to the live-probe issue, not this one.

Run as ``python -m experiments.ctx.probes.claude --help``.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

HARNESS = "claude"
CONFIG_RELPATH = Path(".claude") / "settings.local.json"
DISPOSABLE_MARKER = ".ctx-probe-disposable"
LAUNCHER_PLACEHOLDER = "<LAUNCHER>"
HOOK_TIMEOUT_S = 1  # Spec section 5: request 1 s. Fractional timeouts are undocumented.

#: Events to subscribe to in the probe repository (spec section 5).
DOCUMENTED_EVENTS: tuple[str, ...] = (
    "SessionStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "PostToolUseFailure",
    "Stop",
    "StopFailure",
    "SubagentStart",
    "SubagentStop",
    "Interrupt",
    "SessionEnd",
)

#: Default capture directory inside the disposable repository, and its files.
CAPTURE_DIRNAME = ".ctx-probe-captures"
SALT_NAME = "salt.hex"
EVENTS_NAME = "events.jsonl"
ERRORS_NAME = "errors.jsonl"


class ProbeError(Exception):
    """Raised when a probe preparation step would be unsafe."""


class LiveProbeRefused(ProbeError):
    """Raised when a live harness launch is requested without explicit approval."""


class SanitizationError(ProbeError):
    """Raised when a payload still contains sensitive values after sanitizing."""


# ---------------------------------------------------------------------------
# Probe plan
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Probe:
    """One scripted T1 probe: what to do, what to save, and what failure means."""

    id: str
    question: str
    steps: tuple[str, ...]
    record: tuple[str, ...]
    on_failure: str


PROBES: tuple[Probe, ...] = (
    Probe(
        "P1",
        "Does the block reason reach the model, and does the turn then finish?",
        (
            "Edit one file without recording a rationale.",
            "First Stop hook returns {decision: block, reason: <nonce>}.",
            "Ask the model to repeat the nonce; let the second Stop allow.",
        ),
        ("stop_count", "nonce_echoed", "turn_finished", "stop_hook_active_values"),
        "Stop. Capture is not viable on Claude Code.",
    ),
    Probe(
        "P2",
        "Is the turn ID stable across the continuation? Does the prompt hook fire again?",
        (
            "Reuse the P1 run.",
            "Compare prompt_id on UserPromptSubmit, tool events and both Stops.",
        ),
        ("prompt_id_present_by_event", "prompt_id_equal_across_continuation", "prompt_refired"),
        "Prove the alternate linkage in spec section 7 or fail the gate.",
    ),
    Probe(
        "P3",
        "Does the rewritten command run with the injected capability?",
        (
            "Model runs the exact `ctx record` heredoc from spec section 6.",
            "PreToolUse returns updatedInput with only command changed (adds --cap).",
            "Check the launcher saw --cap and whether a permission prompt was skipped.",
        ),
        ("launcher_saw_capability", "other_fields_preserved", "permission_prompt_bypassed"),
        "Stop CLI binding and follow spec section 6.",
    ),
    Probe(
        "P4",
        "Do child agents fire tool hooks with a distinct ID?",
        ("Ask for a subagent that edits one file.", "Compare agent_id on its tool events."),
        ("child_tool_events_seen", "agent_id_distinct", "agent_type_present"),
        "Mark child edits unsupported and count them.",
    ),
    Probe(
        "P5",
        "What is the exact edit input, including add, delete and move?",
        (
            "Create, edit, multi-edit, delete (via Bash) and rename (via Bash) one file each.",
            "Save sanitized PreToolUse and PostToolUse payloads per tool.",
        ),
        ("tool_input_keys_by_tool", "tool_response_keys_by_tool"),
        "Block T3 for Claude Code until a fixture exists.",
    ),
    Probe(
        "P6",
        "What fires after Esc, an API error and a background task?",
        (
            "Press Esc mid-tool; force an API error; start a background Bash task.",
            "Compare Interrupt (source user/session/system) with StopFailure and Stop.",
        ),
        ("events_after_esc", "events_after_api_error", "events_after_background_task"),
        "Close stale turns at the next prompt.",
    ),
    Probe(
        "P7",
        "Does a hook that sleeps 5 seconds release the harness after the 1 second timeout?",
        ("Point one PreToolUse hook at a launcher that sleeps 5 s.",),
        ("release_ms", "tool_proceeded"),
        "Report H3 as unmet.",
    ),
    Probe(
        "P8",
        "Does the rewrite survive a second PreToolUse hook on the same command?",
        ("Add a second no-op PreToolUse hook, then repeat P3.",),
        ("launcher_saw_capability_with_second_hook",),
        "Document the incompatibility.",
    ),
    Probe(
        "P9",
        "Can the real shell write and read back SQLite state in the approved private "
        "directory without a prompt under pilot permissions?",
        ("Run `ctx record` under the pilot permission mode; read back the row.",),
        ("write_ok", "read_ok", "permission_prompt_shown"),
        "Test a permitted private location or separately approved MCP path. "
        "Never relax sandbox settings.",
    ),
    Probe(
        "P10",
        "Do two sessions and a child in one worktree reject swapped, replayed and expired calls?",
        (
            "Open two sessions and one child in the disposable repo.",
            "Swap a capability between them, replay one, and use one after 15 s.",
        ),
        ("swapped_rejected", "replayed_rejected", "expired_rejected"),
        "Stop that binding path. A bearer token alone cannot prove caller identity.",
    ),
    Probe(
        "P11",
        "What are external startup and end-to-end no-op latencies on cold and warm runs?",
        ("Time a no-op hook on the first and tenth call.",),
        ("cold_ms", "warm_p95_ms"),
        "Missing data leaves P11 unverified.",
    ),
    Probe(
        "P12",
        "Can the launcher disable all capture before creating state, including for children?",
        ("Run with private mode set in the launcher; spawn a child; list new files.",),
        ("artifacts_created",),
        "Block capture until private mode produces zero artifacts.",
    ),
)


def _check_launcher(launcher: str) -> str:
    if launcher == LAUNCHER_PLACEHOLDER:
        return launcher
    if not launcher or any(ch.isspace() or ch in "\"'`$;&|<>" for ch in launcher):
        raise ProbeError("Launcher must be a single path with no whitespace or shell characters")
    return launcher


def capture_command(out_dir: Path, python: str | None = None) -> str:
    """Return the hook command that sanitizes stdin into ``out_dir`` (see ``capture``).

    Runs this file directly in isolated mode (``-I``); it imports only the
    standard library, so it does not depend on the hook's working directory.
    """
    argv = [python or sys.executable, "-I", str(Path(__file__).resolve()), "--capture"]
    argv += ["--out", str(out_dir)]
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


def build_hook_settings(
    launcher: str = LAUNCHER_PLACEHOLDER,
    *,
    capture: str | None = None,
    timeout_s: int = HOOK_TIMEOUT_S,
) -> dict[str, Any]:
    """Return a Claude Code settings object that routes every probed event to ``launcher``.

    When ``capture`` is given (see :func:`capture_command`), each event also runs
    that sanitizing capture hook, so raw payloads never reach disk. Hooks are
    synchronous (no ``async``) because state-changing hooks must be. No
    ``matcher`` is set, so tool events fire for every tool.
    """
    handlers = [
        {
            "type": "command",
            "command": f"{_check_launcher(launcher)} hook --harness {HARNESS}",
            "timeout": timeout_s,
        }
    ]
    if capture is not None:
        handlers.append({"type": "command", "command": capture, "timeout": timeout_s})
    return {"hooks": {event: [{"hooks": list(handlers)}] for event in DOCUMENTED_EVENTS}}


def build_plan(launcher: str = LAUNCHER_PLACEHOLDER) -> dict[str, Any]:
    """Return the full dry-run plan as JSON-serializable data."""
    return {
        "harness": HARNESS,
        "live": False,
        "config_target": CONFIG_RELPATH.as_posix(),
        "disposable_marker": DISPOSABLE_MARKER,
        "capture_dir": CAPTURE_DIRNAME,
        "settings": build_hook_settings(launcher, capture="<CAPTURE_COMMAND>"),
        "probes": [asdict(probe) for probe in PROBES],
        "placeholders": sorted(PLACEHOLDERS),
    }


# ---------------------------------------------------------------------------
# Disposable repository and hook config
# ---------------------------------------------------------------------------


def prepare_disposable_repo(parent: Path, name: str = "claude-probe") -> Path:
    """Create an empty directory under ``parent`` marked as safe for probe config."""
    repo = Path(parent) / name
    repo.mkdir(parents=False, exist_ok=False)
    (repo / DISPOSABLE_MARKER).write_text("ctx probe disposable repository\n", encoding="utf-8")
    return repo


def _assert_disposable(repo: Path) -> Path:
    resolved = Path(repo).resolve()
    if resolved == Path.home().resolve():
        raise ProbeError("Refusing to write probe config into the home directory")
    marker = resolved / DISPOSABLE_MARKER
    if marker.is_symlink() or not marker.is_file():
        raise ProbeError(
            f"{resolved.name!r} is not a disposable probe repository (missing {DISPOSABLE_MARKER})"
        )
    return resolved


def write_hook_config(repo: Path, settings: dict[str, Any], *, overwrite: bool = False) -> Path:
    """Write ``settings`` to ``<repo>/.claude/settings.local.json`` and return that path.

    Refuses unless ``repo`` carries the disposable marker, ``.claude`` stays inside
    ``repo`` (no symlink escape), and the target is new or ``overwrite`` is set.
    """
    resolved = _assert_disposable(repo)
    claude_dir = resolved / CONFIG_RELPATH.parent
    if claude_dir.is_symlink():
        raise ProbeError("Refusing to follow a symlinked .claude directory")
    claude_dir.mkdir(exist_ok=True)
    target = resolved / CONFIG_RELPATH
    if target.parent.resolve() != claude_dir:
        raise ProbeError("Probe config target escapes the disposable repository")
    if target.is_symlink():
        raise ProbeError("Refusing to write through a symlinked settings file")
    if target.exists() and not overwrite:
        raise ProbeError(f"{CONFIG_RELPATH.as_posix()} already exists; pass overwrite=True")

    tmp = target.with_name(target.name + ".tmp")
    _write_exclusive(tmp, json.dumps(settings, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, target)
    return target


def _write_exclusive(path: Path, text: str) -> None:
    """Create ``path`` with O_CREAT|O_EXCL (and O_NOFOLLOW where available).

    O_EXCL fails if anything, including a symlink, already sits at ``path``, so a
    planted link cannot redirect the write outside the disposable repository.
    """
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(text.encode("utf-8"))
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def prepare_capture_dir(repo: Path) -> Path:
    """Create ``<repo>/.ctx-probe-captures`` with a fresh random salt and return it.

    The salt keys ID pseudonyms so equal native IDs match across hook processes
    without the raw IDs ever being written.
    """
    resolved = _assert_disposable(repo)
    out_dir = resolved / CAPTURE_DIRNAME
    out_dir.mkdir(exist_ok=False)
    _write_exclusive(out_dir / SALT_NAME, secrets.token_hex(32) + "\n")
    return out_dir


# ---------------------------------------------------------------------------
# Sanitizer
# ---------------------------------------------------------------------------

PROMPT = "<PROMPT>"
PATH = "<PATH>"
OUTPUT = "<OUTPUT>"
COMMAND = "<COMMAND>"
COMMAND_WITH_CAP = "<COMMAND:cap>"
CAP = "<CAP>"
TEXT = "<TEXT>"
PLACEHOLDERS = frozenset({PROMPT, PATH, OUTPUT, COMMAND, COMMAND_WITH_CAP, CAP, TEXT, "<ID:n>"})

#: Native IDs are aliased, not dropped, so P2 and P4 can compare equality.
ID_KEYS = frozenset({"session_id", "prompt_id", "turn_id", "tool_use_id", "agent_id"})
#: Enum-like values worth keeping (event and tool names, modes, decisions).
SAFE_KEYS = frozenset(
    {
        "hook_event_name",
        "hookEventName",
        "tool_name",
        "permission_mode",
        "permissionDecision",
        "decision",
        "agent_type",
        "effort",
        "source",
        "type",
        "_mock",
    }
)
PROMPT_KEYS = frozenset(
    {
        "prompt",
        "last_assistant_message",
        "message",
        "reason",
        "permissionDecisionReason",
        "additionalContext",
        "systemMessage",
    }
)
PATH_KEYS = frozenset(
    {
        "cwd",
        "file_path",
        "notebook_path",
        "filePath",
        "path",
        "transcript_path",
        "agent_transcript_path",
        "scratchpad_dir",
    }
)
OUTPUT_KEYS = frozenset(
    {
        "tool_response",
        "content",
        "old_string",
        "new_string",
        "new_source",
        "output",
        "stdout",
        "stderr",
        "error",
        "result",
    }
)
COMMAND_KEYS = frozenset({"command"})

#: Enum values of ``reason`` (Interrupt, StopFailure, SessionEnd) kept verbatim. Any
#: other ``reason`` is free text and becomes ``<PROMPT>``. The list is from the hooks
#: docs and is a hypothesis until P6 records the real values.
REASON_ENUMS = frozenset(
    {
        # Interrupt
        "stop",
        "permission_denied",
        # StopFailure
        "rate_limit",
        "authentication_failed",
        "billing_error",
        "invalid_request",
        "server_error",
        "max_output_tokens",
        "unknown",
        # SessionEnd
        "clear",
        "logout",
        "prompt_input_exit",
        "bypass_permissions_disabled",
        "resume",
        "other",
    }
)

_CAP_RE = re.compile(r"--cap[\s=]+\S+|\b[0-9a-fA-F]{32,}\b")
# Absolute POSIX, home-relative, Windows drive or UNC path not glued to a word.
_ABS_PATH_RE = re.compile(r"(?<![\w.<>])(?:[A-Za-z]:[\\/]|\\\\|~/|/)[^\s\"'<>]*")
_PLACEHOLDER_RE = re.compile(r"^<[A-Z]+(?::[\w]+)?>$")


class Sanitizer:
    """Replace sensitive values with placeholders, keeping keys, types and ID equality.

    Without a salt, one instance should sanitize every payload of a run so that
    equal native IDs map to the same ``<ID:n>`` counter alias. With a salt (hook
    capture, one process per event), IDs become ``<ID:hmac12>`` pseudonyms that
    match across processes without the raw ID being stored.
    """

    def __init__(self, salt: bytes | None = None) -> None:
        if salt is not None and len(salt) < 16:
            raise ValueError("Sanitizer salt must be at least 16 bytes")
        self._salt = salt
        self._aliases: dict[str, str] = {}

    def alias(self, value: str) -> str:
        """Return a stable alias for ``value``."""
        if value not in self._aliases:
            if self._salt is None:
                self._aliases[value] = f"<ID:{len(self._aliases) + 1}>"
            else:
                digest = hmac.new(self._salt, value.encode("utf-8"), hashlib.sha256)
                self._aliases[value] = f"<ID:{digest.hexdigest()[:12]}>"
        return self._aliases[value]

    def sanitize(self, value: Any, key: str | None = None) -> Any:
        """Return a sanitized deep copy of ``value`` found under ``key``."""
        if key == "reason" and isinstance(value, str) and value in REASON_ENUMS:
            return value
        if key in PROMPT_KEYS:
            return PROMPT if value is not None else None
        if key in PATH_KEYS:
            return PATH if value is not None else None
        if key in OUTPUT_KEYS:
            return OUTPUT if value is not None else None
        if key in COMMAND_KEYS and isinstance(value, str):
            return COMMAND_WITH_CAP if _CAP_RE.search(value) else COMMAND
        if key in ID_KEYS and isinstance(value, str):
            return self.alias(value) if value else value
        if isinstance(value, dict):
            return {str(k): self.sanitize(v, str(k)) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.sanitize(item, key) for item in value]
        if isinstance(value, str):
            if key in SAFE_KEYS:
                return _ABS_PATH_RE.sub(PATH, _CAP_RE.sub(CAP, value))
            return TEXT if value else value
        # Numbers, booleans and null carry timings and flags; keep them.
        return value


def find_leaks(value: Any, key: str | None = None, where: str = "$") -> list[str]:
    """Return locations of strings that are not placeholders or clean safe values."""
    leaks: list[str] = []
    if isinstance(value, dict):
        for k, v in value.items():
            leaks.extend(find_leaks(v, str(k), f"{where}.{k}"))
    elif isinstance(value, list):
        for i, item in enumerate(value):
            leaks.extend(find_leaks(item, key, f"{where}[{i}]"))
    elif isinstance(value, str) and value:
        raw_secret = bool(_CAP_RE.search(value) or _ABS_PATH_RE.search(value))
        known_enum = key == "reason" and value in REASON_ENUMS
        unscrubbed = key not in SAFE_KEYS and not known_enum and not _PLACEHOLDER_RE.match(value)
        if raw_secret or unscrubbed:
            leaks.append(where)
    return leaks


def save_sanitized(path: Path, payloads: Iterable[Any], sanitizer: Sanitizer | None = None) -> Path:
    """Sanitize ``payloads`` and write them as a JSON list, refusing on any leak."""
    active = sanitizer or Sanitizer()
    cleaned = [active.sanitize(payload) for payload in payloads]
    leaks = find_leaks(cleaned)
    if leaks:
        raise SanitizationError(f"Refusing to save: unsanitized values at {', '.join(leaks)}")
    Path(path).write_text(json.dumps(cleaned, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return Path(path)


def _append_jsonl(path: Path, record: Mapping[str, Any]) -> None:
    line = json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line)


def capture(raw: str, out_dir: Path, now_ms: int | None = None) -> dict[str, Any]:
    """Sanitize one raw hook payload and append it to ``<out_dir>/events.jsonl``.

    Sanitizing happens in memory before any write, and the result must pass
    :func:`find_leaks`, so raw prompts, paths and output never reach disk.
    """
    out = Path(out_dir)
    try:
        salt = bytes.fromhex((out / SALT_NAME).read_text(encoding="utf-8").strip())
    except FileNotFoundError as exc:
        raise ProbeError("Capture salt missing; run --write-config first") from exc
    decoded = json.loads(raw)
    if not isinstance(decoded, dict):
        raise ProbeError("Hook payload must be a JSON object")
    event = Sanitizer(salt).sanitize(decoded)
    leaks = find_leaks(event)
    if leaks:
        raise SanitizationError(f"Unsanitized values at {', '.join(leaks)}")
    stamp = int(time.time() * 1000) if now_ms is None else now_ms
    record = {"captured_at_ms": stamp, "event": event}
    _append_jsonl(out / EVENTS_NAME, record)
    return record


def _run_capture(out_dir: Path, raw: str) -> int:
    # Fail open: a probe hook must never block Claude Code. Log only the error
    # type, never its message, because a message may echo payload content.
    try:
        capture(raw, out_dir)
    except Exception as exc:  # recorded below; the hook must still exit 0
        try:
            record = {"captured_at_ms": int(time.time() * 1000), "error": type(exc).__name__}
            _append_jsonl(Path(out_dir) / ERRORS_NAME, record)
        except OSError as log_exc:
            print(f"ctx probe capture: {type(log_exc).__name__}", file=sys.stderr)
    return 0


def _load_payloads(path: Path) -> list[Any]:
    text = Path(path).read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # Hook capture logs are one JSON object per line.
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    return data if isinstance(data, list) else [data]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def check_live_authorization(live: bool, approved_scope: str | None) -> None:
    """Raise :class:`LiveProbeRefused` unless a live run is explicitly approved."""
    if approved_scope is not None and not live:
        raise LiveProbeRefused("--approved-scope is only meaningful with --live")
    if live and not (approved_scope and approved_scope.strip()):
        raise LiveProbeRefused(
            "Refusing to launch Claude Code: --live needs --approved-scope <text> "
            "describing the vendor-approved scope"
        )


def build_parser() -> argparse.ArgumentParser:
    """Return the probe CLI parser."""
    parser = argparse.ArgumentParser(
        prog="python -m experiments.ctx.probes.claude",
        description="Dry-run plan, hook config and sanitizer for the Claude Code T1 probes.",
    )
    parser.add_argument("--launcher", default=LAUNCHER_PLACEHOLDER, help="Absolute ctx launcher.")
    parser.add_argument(
        "--capture", action="store_true", help="Hook entry: sanitize stdin into --out."
    )
    parser.add_argument("--repo", type=Path, help="Disposable probe repository.")
    parser.add_argument(
        "--write-config", action="store_true", help="Write the hook config into --repo."
    )
    parser.add_argument("--overwrite", action="store_true", help="Replace an existing config.")
    parser.add_argument("--sanitize", type=Path, metavar="IN", help="Raw capture (JSON or JSONL).")
    parser.add_argument("--out", type=Path, help="Where to save sanitized payloads.")
    parser.add_argument("--live", action="store_true", help="Launch the harness (needs approval).")
    parser.add_argument("--approved-scope", help="Text describing the vendor-approved scope.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point. Prints the plan by default; never launches a harness."""
    args = build_parser().parse_args(argv)
    try:
        check_live_authorization(args.live, args.approved_scope)
        if args.live:
            print(
                "ctx probe: live execution is not implemented here; it belongs to the "
                "live-probe runner. Nothing was launched.",
                file=sys.stderr,
            )
            return 3

        if args.capture:
            if args.out is None:
                raise ProbeError("--capture needs --out")
            return _run_capture(args.out, sys.stdin.read())

        if args.sanitize is not None:
            if args.out is None:
                raise ProbeError("--sanitize needs --out")
            save_sanitized(args.out, _load_payloads(args.sanitize))
            print(f"ctx probe: wrote sanitized payloads to {args.out.name}")
            return 0

        if args.write_config:
            if args.repo is None:
                raise ProbeError("--write-config needs --repo")
            if not Path(args.launcher).is_absolute():
                raise ProbeError("--write-config needs an absolute --launcher")
            out_dir = prepare_capture_dir(args.repo)
            settings = build_hook_settings(args.launcher, capture=capture_command(out_dir))
            write_hook_config(args.repo, settings, overwrite=args.overwrite)
            print(f"ctx probe: wrote {CONFIG_RELPATH.as_posix()} in the disposable repository")
            return 0

        plan = build_plan(args.launcher)
        print(json.dumps(plan, indent=2))
        return 0
    except (ProbeError, OSError, json.JSONDecodeError) as exc:
        print(f"ctx probe: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
