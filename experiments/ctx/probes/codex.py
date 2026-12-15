"""Offline plan, disposable-repo setup and sanitizing capture for Codex T1 probes P1 to P12.

Run as a file, not a module, so Codex can invoke it as a hook by absolute path
with ``python -I`` (isolated mode: no cwd or script dir on ``sys.path``)::

    python experiments/ctx/probes/codex.py plan --root <empty dir>
    python experiments/ctx/probes/codex.py prepare --root <empty dir>
    python experiments/ctx/probes/codex.py capture --out <root>/captures --salt <root>/.salt
    python experiments/ctx/probes/codex.py run --root <dir> --live --approved-scope <text>

Safety rules (spec section 5 and the issue):

- Hook config is written only to ``<root>/repo/.codex/hooks.json`` inside a
  directory this script created and marked disposable.
- Codex's normal hook trust review (``/hooks``) and sandbox are used. No
  generated command may carry a trust or sandbox bypass flag
  (:data:`FORBIDDEN_FLAGS`); :func:`assert_no_bypass` enforces this.
- ``capture`` replaces prompts, paths, tool output, free text and capability-like
  hex with placeholders before anything is written. IDs and paths become salted
  pseudonyms so equality survives without the values.
- ``run --live`` refuses unless ``--approved-scope`` is given, and in this
  issue (#32) refuses even then: live execution belongs to the live-probe issue.

This module is standard library only and imports nothing from ``experiments``
so it runs without the package on ``sys.path``. Its patch header regexes and
``split_patch_lines`` mirror
``experiments/ctx/adapters/codex.py``; ``tests/test_ctx_adapter_codex.py``
checks both against the same mock patches.

Every Codex fact used here (hooks.json shape, ``codex exec`` positional prompt,
payload field names, patch grammar) is an unverified hypothesis from an extracted
summary of https://learn.chatgpt.com/docs/hooks. The probes exist to confirm it.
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
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

MARKER_NAME = ".ctx-probe-disposable"
SALT_NAME = ".salt"
EVENTS_NAME = "events.jsonl"
ERRORS_NAME = "errors.jsonl"
HOOK_TIMEOUT_SECONDS = 1

#: Events subscribed for T1 (spec section 5). Codex has no tool-failure event;
#: SessionStart/SessionEnd are added for P6 and P12 lifecycle evidence.
HOOK_EVENTS: tuple[str, ...] = (
    "SessionStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "Stop",
    "SubagentStart",
    "SubagentStop",
    "Interrupt",
    "SessionEnd",
)

#: Substrings that must never appear in a generated argv token or hook command.
FORBIDDEN_FLAGS: tuple[str, ...] = (
    "--dangerously-bypass-hook-trust",
    "--dangerously-bypass-approvals-and-sandbox",
    "--yolo",
    "--full-auto",
    "danger-full-access",
)


class ProbeError(Exception):
    """Raised when a probe action would be unsafe or cannot proceed."""


def assert_no_bypass(tokens: Iterable[str]) -> None:
    """Raise :class:`ProbeError` if any token carries a trust or sandbox bypass."""
    for token in tokens:
        lowered = token.lower()
        for flag in FORBIDDEN_FLAGS:
            if flag in lowered:
                raise ProbeError(f"Refusing bypass flag {flag!r} in generated command")
        if "bypass" in lowered and lowered.startswith("-"):
            raise ProbeError(f"Refusing bypass-like flag {token!r} in generated command")


# ---------------------------------------------------------------------------
# Probe definitions (P1 to P12, spec section 5)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Probe:
    """One scripted T1 probe.

    ``mode`` is ``exec`` (headless ``codex exec <prompt>``) or ``interactive``
    (operator launches ``codex`` and follows ``manual_steps``). ``hook_mode``
    names the hook behaviour the live runner must install; this issue ships
    only the passive ``record`` behaviour via ``capture``.
    """

    id: str
    question: str
    mode: str
    prompt: str
    hook_mode: str
    observe: tuple[str, ...]
    on_fail: str
    manual_steps: tuple[str, ...] = field(default_factory=tuple)


PROBES: tuple[Probe, ...] = (
    Probe(
        id="P1",
        question="Does the block reason reach the model, and does the turn then finish?",
        mode="exec",
        prompt="Create src/probe_p1.py with a function add(a, b) that returns a + b.",
        hook_mode="block_once_on_stop",
        observe=("Stop count", "stop_hook_active per Stop", "continuation nonce echoed", "exit"),
        on_fail="Stop. Capture is not viable on Codex.",
    ),
    Probe(
        id="P2",
        question="Is the turn ID stable across the continuation? Does the prompt hook fire again?",
        mode="exec",
        prompt="Create src/probe_p2.py with a function sub(a, b) that returns a - b.",
        hook_mode="block_once_on_stop",
        observe=("turn_id equality across Stops", "UserPromptSubmit count", "session_id equality"),
        on_fail="Prove the alternate linkage in section 7 or fail the gate.",
    ),
    Probe(
        id="P3",
        question="Does the rewritten command run with the injected capability?",
        mode="exec",
        prompt=(
            "Run exactly this shell command and nothing else:\n"
            "ctx record <<'CTX'\n"
            '{"kind":"decision","why":"probe P3 synthetic reason","files":["src/a.py"]}\n'
            "CTX"
        ),
        hook_mode="rewrite_record_command",
        observe=("PreToolUse tool_name", "launcher saw a capability (bool)", "permission prompt"),
        on_fail="Stop CLI binding and follow section 6.",
    ),
    Probe(
        id="P4",
        question="Do child agents fire tool hooks with a distinct ID?",
        mode="interactive",
        prompt="Spawn one subagent that appends a comment line to src/a.py, then wait for it.",
        hook_mode="record",
        observe=("SubagentStart agent_id", "agent_id on child tool events", "session_id reuse"),
        on_fail="Mark child edits unsupported and count them.",
    ),
    Probe(
        id="P5",
        question="What is the exact patch text, including add, delete and move?",
        mode="exec",
        prompt=(
            "Using apply_patch only: add src/p5_new.py, edit src/a.py, delete src/p5_old.py, "
            "and rename src/p5_move.py to src/p5_moved.py."
        ),
        hook_mode="record",
        observe=("tool_name per patch", "header grammar", "one or many files per call"),
        on_fail="Block T3 for Codex until a fixture exists.",
    ),
    Probe(
        id="P6",
        question="What fires after Esc, an API error and a background task?",
        mode="interactive",
        prompt="Count slowly from 1 to 200, one number per line.",
        hook_mode="record",
        observe=("Interrupt fired", "Stop fired", "SessionEnd fired", "turn_id on each"),
        on_fail="Close stale turns at the next prompt.",
        manual_steps=(
            "Press Esc mid-response and note which events arrive.",
            "Trigger an API error by an approved method and note which events arrive.",
            "Ask for a background shell task and note which events arrive after it ends.",
        ),
    ),
    Probe(
        id="P7",
        question="Does a hook that sleeps 5 seconds release the harness after the 1 second timeout?",
        mode="exec",
        prompt="Reply with the single word ok.",
        hook_mode="sleep_5s",
        observe=("wall time per hook", "turn completes", "hook failure surfaced"),
        on_fail="Report H3 as unmet.",
    ),
    Probe(
        id="P8",
        question="Does the rewrite survive a second PreToolUse hook on the same command?",
        mode="exec",
        prompt="Run exactly this shell command and nothing else: echo probe-p8",
        hook_mode="rewrite_then_second_pre_tool",
        observe=("command seen by second hook changed (bool)", "command that ran changed (bool)"),
        on_fail="Document the incompatibility.",
    ),
    Probe(
        id="P9",
        question=(
            "Can the real shell write and read back SQLite state in the approved private "
            "directory without a prompt under pilot permissions?"
        ),
        mode="interactive",
        prompt=(
            "Run a one-line python3 command that creates a table in a SQLite file in the "
            "approved private directory, inserts one row and prints the row count."
        ),
        hook_mode="record",
        observe=("permission prompt shown", "row count printed", "sandbox denial"),
        on_fail=(
            "Test a permitted private location or separately approved MCP path. "
            "Never relax sandbox settings."
        ),
    ),
    Probe(
        id="P10",
        question=(
            "Do two sessions and a child in one worktree reject swapped, replayed and "
            "expired calls?"
        ),
        mode="interactive",
        prompt="Run the P3 record command again exactly as given.",
        hook_mode="rewrite_record_command",
        observe=("swapped call result", "replayed call result", "expired call result"),
        on_fail="Stop that binding path. A bearer token alone cannot prove caller identity.",
        manual_steps=(
            "Open two Codex sessions in the disposable repo and one child agent.",
            "Swap a capability between sessions, replay one, and wait past expiry for one.",
        ),
    ),
    Probe(
        id="P11",
        question="What are external startup and end-to-end no-op latencies on cold and warm runs?",
        mode="exec",
        prompt="Reply with the single word ok.",
        hook_mode="record",
        observe=("captured_at_ms deltas", "cold run wall time", "warm run wall time"),
        on_fail="Missing data leaves P11 unverified.",
        manual_steps=("Run once after a reboot or cache drop (cold), then five times (warm).",),
    ),
    Probe(
        id="P12",
        question="Can the launcher disable all capture before creating state, including for children?",
        mode="exec",
        prompt="Create src/probe_p12.py with a constant VALUE = 12.",
        hook_mode="private_mode",
        observe=("files created under captures/", "files created in state dir"),
        on_fail="Block capture until private mode produces zero artifacts.",
    ),
)


def codex_argv(probe: Probe) -> list[str]:
    """Return the Codex argv for ``probe``; checked against :data:`FORBIDDEN_FLAGS`."""
    argv = ["codex", "exec", probe.prompt] if probe.mode == "exec" else ["codex"]
    assert_no_bypass(argv)
    return argv


# ---------------------------------------------------------------------------
# Disposable repository layout and hook config
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ProbeLayout:
    """Paths under a probe root. Only ``repo`` is exposed to Codex."""

    root: Path

    @property
    def marker(self) -> Path:
        return self.root / MARKER_NAME

    @property
    def repo(self) -> Path:
        return self.root / "repo"

    @property
    def hooks_path(self) -> Path:
        return self.repo / ".codex" / "hooks.json"

    @property
    def captures(self) -> Path:
        return self.root / "captures"

    @property
    def salt(self) -> Path:
        """HMAC salt, kept in the root, outside ``captures/``, mode 0600."""
        return self.root / SALT_NAME


def _join_command(argv: Sequence[str]) -> str:
    if os.name == "nt":
        return subprocess.list2cmdline(list(argv))
    return shlex.join(argv)


def capture_command(python: str, script: Path, out_dir: Path, salt_path: Path) -> str:
    """Return the hook command line that runs ``capture`` in isolated mode."""
    argv = [
        python,
        "-I",
        str(script),
        "capture",
        "--out",
        str(out_dir),
        "--salt",
        str(salt_path),
    ]
    assert_no_bypass(argv)
    return _join_command(argv)


def build_hooks_config(command: str) -> dict[str, Any]:
    """Build ``.codex/hooks.json`` content subscribing ``command`` to :data:`HOOK_EVENTS`.

    The shape (``hooks`` -> event -> matcher groups -> command handlers with a
    ``timeout`` in seconds) is the documented Claude-compatible layout and is
    unverified for Codex. No matcher is set, so tool hooks match every tool.
    """
    assert_no_bypass([command])
    handler = {"type": "command", "command": command, "timeout": HOOK_TIMEOUT_SECONDS}
    return {"hooks": {event: [{"hooks": [dict(handler)]}] for event in HOOK_EVENTS}}


def build_plan(root: Path, python: str | None = None, script: Path | None = None) -> dict[str, Any]:
    """Return the full offline probe plan as JSON-ready data. Writes nothing."""
    layout = ProbeLayout(Path(root).absolute())
    command = capture_command(
        python or sys.executable,
        (script or Path(__file__)).resolve(),
        layout.captures,
        layout.salt,
    )
    setup = [
        f"python {Path(__file__).name} prepare --root {layout.root}",
        f"In {layout.repo}: git init, then commit synthetic src/a.py, src/p5_old.py, "
        "src/p5_move.py.",
        f"Launch `codex` in {layout.repo}, open /hooks, and review and trust the project "
        "hooks through the normal trust review.",
        "Confirm the default sandbox and approval settings are unchanged.",
    ]
    steps = []
    for probe in PROBES:
        entry = asdict(probe)
        entry["argv"] = codex_argv(probe)
        entry["cwd"] = str(layout.repo)
        steps.append(entry)
    return {
        "harness": "codex",
        "live": False,
        "root": str(layout.root),
        "repo": str(layout.repo),
        "hooks_path": str(layout.hooks_path),
        "captures": str(layout.captures),
        "hooks_config": build_hooks_config(command),
        "setup": setup,
        "probes": steps,
    }


def _ensure_inside(path: Path, base: Path) -> None:
    resolved = path.resolve()
    base_resolved = base.resolve()
    if resolved != base_resolved and base_resolved not in resolved.parents:
        raise ProbeError("Refusing to write outside the disposable repository")


def write_hooks_config(layout: ProbeLayout, config: Mapping[str, Any]) -> Path:
    """Write ``config`` to the disposable repo's ``.codex/hooks.json`` only."""
    if not layout.marker.is_file():
        raise ProbeError("Probe root is not marked disposable; run prepare first")
    codex_dir = layout.hooks_path.parent
    if codex_dir.is_symlink() or layout.repo.is_symlink():
        raise ProbeError("Refusing to write hook config through a symlink")
    codex_dir.mkdir(parents=True, exist_ok=True)
    _ensure_inside(layout.hooks_path, layout.repo)
    text = json.dumps(config, indent=2, sort_keys=True) + "\n"
    assert_no_bypass([text])
    layout.hooks_path.write_text(text, encoding="utf-8")
    return layout.hooks_path


def prepare(root: Path, python: str | None = None) -> ProbeLayout:
    """Create a fresh disposable probe root with hook config and a capture salt.

    ``root`` must not exist or must be an empty directory. Git initialization
    and fixture commits are listed in the plan's setup steps.
    """
    root = Path(root).absolute()
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise ProbeError("Probe root must be a new or empty directory")
    layout = ProbeLayout(root)
    root.mkdir(parents=True, exist_ok=True)
    layout.marker.write_text("ctx probe root; safe to delete\n", encoding="utf-8")
    layout.repo.mkdir()
    layout.captures.mkdir()
    fd = os.open(layout.salt, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(secrets.token_hex(32))
    plan = build_plan(root, python=python)
    write_hooks_config(layout, plan["hooks_config"])
    return layout


# ---------------------------------------------------------------------------
# Sanitizer
# ---------------------------------------------------------------------------

ID_KEYS: frozenset[str] = frozenset(
    {"session_id", "turn_id", "tool_use_id", "agent_id", "parent_session_id", "thread_id"}
)
KEEP_KEYS: frozenset[str] = frozenset(
    {
        "hook_event_name",
        "tool_name",
        "model",
        "permission_mode",
        "agent_type",
        "source",
        "matcher",
        "decision",
        "permissionDecision",
        "hookEventName",
    }
)
PATH_KEYS: frozenset[str] = frozenset(
    {"cwd", "transcript_path", "file_path", "path", "old_path", "new_path"}
)
PROMPT_KEYS: frozenset[str] = frozenset({"prompt"})
OUTPUT_KEYS: frozenset[str] = frozenset(
    {"tool_response", "last_assistant_message", "output", "stdout", "stderr"}
)
COMMAND_KEYS: frozenset[str] = frozenset({"command"})

PLACEHOLDER_PROMPT = "<prompt>"
PLACEHOLDER_OUTPUT = "<tool_output>"
PLACEHOLDER_COMMAND = "<command>"
PLACEHOLDER_TEXT = "<redacted>"
PLACEHOLDER_CAPABILITY = "<capability>"

_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.:\-]{1,64}$")
_SAFE_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_\-]{0,63}$")
_HEX_RUN_RE = re.compile(r"[0-9a-fA-F]{32,}")
# Mirrors experiments/ctx/adapters/codex.py; keep in step (tested).
_FILE_HEADER_RE = re.compile(r"^\*\*\* (Add|Update|Delete) File: (.+)$")
_MOVE_HEADER_RE = re.compile(r"^\*\*\* Move to: (.+)$")


def split_patch_lines(text: str) -> list[str]:
    """Split on ``\n`` only, dropping one trailing ``\r`` (mirrors the adapter)."""
    return [line[:-1] if line.endswith("\r") else line for line in text.split("\n")]


_VERBATIM_PATCH_LINES = frozenset({"*** Begin Patch", "*** End Patch", "*** End of File"})


class Sanitizer:
    """Replace sensitive values in a hook payload with placeholders.

    Keys (field names), booleans, numbers and short enum-like values of
    :data:`KEEP_KEYS` survive. IDs and paths become ``<id:hash>`` and
    ``<path:hash>`` pseudonyms keyed by a secret salt. All ID fields share one
    namespace, so the same value under ``session_id`` and ``thread_id`` matches. Patch
    commands keep their header grammar with paths pseudonymized and line
    content dropped. Everything else becomes a placeholder.
    """

    def __init__(self, salt: bytes) -> None:
        if len(salt) < 16:
            raise ValueError("Sanitizer salt must be at least 16 bytes")
        self._salt = salt

    def pseudonym(self, kind: str, value: str) -> str:
        """Return a salted, stable placeholder for ``value``."""
        digest = hmac.new(self._salt, f"{kind}\0{value}".encode(), hashlib.sha256)
        return f"<{kind}:{digest.hexdigest()[:12]}>"

    def sanitize(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Return a sanitized copy of a hook payload object."""
        if not isinstance(payload, Mapping):
            raise TypeError("Hook payload must be a JSON object")
        return self._mapping(payload)

    def _key(self, key: Any) -> str:
        text = str(key)
        return text if _SAFE_KEY_RE.match(text) else self.pseudonym("key", text)

    def _mapping(self, mapping: Mapping[str, Any]) -> dict[str, Any]:
        return {self._key(k): self._value(v, str(k)) for k, v in mapping.items()}

    def _value(self, value: Any, key: str) -> Any:
        if key in OUTPUT_KEYS:
            return PLACEHOLDER_OUTPUT
        if value is None or isinstance(value, (bool, int, float)):
            return value
        if isinstance(value, Mapping):
            return self._mapping(value)
        if isinstance(value, (list, tuple)):
            return [self._value(item, key) for item in value]
        if isinstance(value, str):
            return self._string(value, key)
        return PLACEHOLDER_TEXT

    def _string(self, value: str, key: str) -> str:
        if key in ID_KEYS:
            return self.pseudonym("id", value)
        if key in PATH_KEYS:
            return self.pseudonym("path", value)
        if key in PROMPT_KEYS:
            return PLACEHOLDER_PROMPT
        if key in COMMAND_KEYS:
            return self.command(value)
        if key in KEEP_KEYS and _SAFE_TOKEN_RE.match(value):
            return PLACEHOLDER_CAPABILITY if _HEX_RUN_RE.search(value) else value
        return PLACEHOLDER_TEXT

    def command(self, text: str) -> str:
        """Sanitize a shell or patch command.

        Patch text keeps its grammar for P5; any other command becomes
        :data:`PLACEHOLDER_COMMAND`, so injected capabilities never survive.
        """
        lines = split_patch_lines(text)
        is_patch = any(
            line in _VERBATIM_PATCH_LINES
            or _FILE_HEADER_RE.match(line)
            or _MOVE_HEADER_RE.match(line)
            for line in lines
        )
        if not is_patch:
            return PLACEHOLDER_COMMAND
        newline = "\r\n" if "\r\n" in text else "\n"
        return newline.join(self._patch_line(line) for line in lines)

    def _patch_line(self, line: str) -> str:
        if line in _VERBATIM_PATCH_LINES:
            return line
        header = _FILE_HEADER_RE.match(line)
        if header:
            return f"*** {header.group(1)} File: {self.pseudonym('path', header.group(2).strip())}"
        move = _MOVE_HEADER_RE.match(line)
        if move:
            return f"*** Move to: {self.pseudonym('path', move.group(1).strip())}"
        if line.startswith("*** "):
            return "*** <marker>"
        if line.startswith("@@"):
            return "@@" if not line[2:].strip() else "@@ <context>"
        if line[:1] in ("+", "-", " "):
            return line[0] + ("<line>" if line[1:] else "")
        return "" if not line else "<line>"


def _load_salt(salt_path: Path, out_dir: Path) -> bytes:
    _refuse_salt_inside(salt_path, out_dir)
    try:
        text = salt_path.read_text(encoding="utf-8").strip()
    except FileNotFoundError as exc:
        raise ProbeError("Capture salt missing; run prepare first") from exc
    return bytes.fromhex(text)


def _refuse_salt_inside(salt_path: Path, out_dir: Path) -> None:
    salt_resolved = salt_path.resolve()
    if out_dir.resolve() in salt_resolved.parents:
        raise ProbeError("Capture salt must live outside the captures directory")


def export_files(out_dir: Path) -> list[Path]:
    """Return capture files safe to export: regular files, no salt, no dotfiles.

    The salt normally lives outside ``captures/``; this filter is a second
    guard for any report or fixture export.
    """
    if not out_dir.is_dir():
        return []
    return sorted(
        path
        for path in out_dir.iterdir()
        if path.is_file()
        and not path.is_symlink()
        and path.name != SALT_NAME
        and not path.name.startswith(".")
    )


def _append_jsonl(path: Path, record: Mapping[str, Any]) -> None:
    line = json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line)


def capture(raw: str, out_dir: Path, salt_path: Path, now_ms: int | None = None) -> dict[str, Any]:
    """Sanitize one raw hook payload and append it to ``events.jsonl``.

    Returns the sanitized record. Raw input is never written.
    """
    stamp = int(time.time() * 1000) if now_ms is None else now_ms
    decoded = json.loads(raw)
    if not isinstance(decoded, dict):
        raise ProbeError("Hook payload must be a JSON object")
    sanitizer = Sanitizer(_load_salt(salt_path, out_dir))
    record = {"captured_at_ms": stamp, "event": sanitizer.sanitize(decoded)}
    _append_jsonl(out_dir / EVENTS_NAME, record)
    return record


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codex.py",
        description="Codex T1 probe plan, disposable-repo setup and sanitizing capture.",
    )
    sub = parser.add_subparsers(dest="action", required=True)

    plan = sub.add_parser("plan", help="Print the offline probe plan as JSON. Writes nothing.")
    plan.add_argument("--root", type=Path, required=True)
    plan.add_argument("--python", default=None, help="Interpreter for the hook command.")

    prep = sub.add_parser("prepare", help="Create a disposable probe root and hook config.")
    prep.add_argument("--root", type=Path, required=True)
    prep.add_argument("--python", default=None, help="Interpreter for the hook command.")

    cap = sub.add_parser("capture", help="Hook entry: sanitize stdin and append to events.jsonl.")
    cap.add_argument("--out", type=Path, required=True)
    cap.add_argument("--salt", type=Path, required=True, help="Salt file outside --out.")

    run = sub.add_parser("run", help="Dry run by default. Live runs need explicit approval.")
    run.add_argument("--root", type=Path, required=True)
    run.add_argument("--python", default=None, help="Interpreter for the hook command.")
    run.add_argument("--live", action="store_true", help="Launch a live harness.")
    run.add_argument("--approved-scope", default=None, help="Text of the vendor-approved scope.")
    return parser


def _run_capture(out_dir: Path, salt_path: Path) -> int:
    # Fail open: a hook error must never block Codex. Record only the error
    # type, never its message, because the message may echo payload content.
    try:
        capture(sys.stdin.read(), out_dir, salt_path)
    except Exception as exc:  # logged below; the hook must not fail
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            record = {"captured_at_ms": int(time.time() * 1000), "error": type(exc).__name__}
            _append_jsonl(out_dir / ERRORS_NAME, record)
        except OSError as log_exc:
            print(f"ctx probe capture: {type(log_exc).__name__}", file=sys.stderr)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point. Returns a process exit code."""
    args = _build_parser().parse_args(argv)
    try:
        if args.action == "capture":
            return _run_capture(args.out, args.salt)
        if args.action == "prepare":
            layout = prepare(args.root, python=args.python)
            print(f"Prepared disposable probe root. Hook config: {layout.hooks_path}")
            return 0
        if args.action == "run":
            if args.approved_scope is not None and not args.live:
                print("--approved-scope requires --live", file=sys.stderr)
                return 2
            if args.live:
                scope = (args.approved_scope or "").strip()
                if not scope:
                    print(
                        "Refusing to launch a live harness without --approved-scope.",
                        file=sys.stderr,
                    )
                    return 2
                print(
                    "Live Codex execution is not implemented in this script yet (issue #32 "
                    "ships plan and sanitizer only). Nothing was launched.",
                    file=sys.stderr,
                )
                return 2
        print(json.dumps(build_plan(args.root, python=args.python), indent=2))
        return 0
    except ProbeError as exc:
        print(f"ctx probe: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
