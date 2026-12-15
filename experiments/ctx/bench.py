"""External hook timing runner for H3 (spec sections 1, 5 P7/P11, and 12).

A handler cannot time its own interpreter startup, so every sample here is taken
from OUTSIDE the handler: the runner spawns the hook command as a subprocess,
writes a synthetic (clearly labelled mock) JSON payload to its stdin, and times
from just before spawn to just after the process is reaped with
``time.perf_counter_ns``.

Two checks are kept apart, as the frozen protocol requires:

* ``latency``: p50/p95/p99 per hook and condition (cold, warm).
* ``stall``: a handler that sleeps longer than a simulated harness timeout. The
  runner kills it after the timeout and reports whether it was released. These
  runs never enter the latency samples.

Percentiles use the nearest-rank method: for ``n`` sorted samples, ``pXX`` is the
value at 1-based rank ``ceil(XX / 100 * n)``. No interpolation, so every reported
value is a real observed sample.

Cold start, per platform:

* ``--cold-method process`` (default, all platforms): each cold sample runs in a
  fresh process with a brand-new empty working directory and a brand-new empty
  ``PYTHONPYCACHEPREFIX``, so no Python bytecode cache or cwd state is reused, and
  no warm-up run precedes it. The OS page cache is NOT cleared; the report says so
  under ``cold_method.not_cleared``.
* ``--cold-method drop-caches``: additionally runs ``sync`` and writes ``3`` to
  ``/proc/sys/vm/drop_caches`` before every cold sample. Only Linux as root can do
  this. Anywhere else (macOS needs ``sudo purge``, Windows has no supported
  equivalent) cold is reported as ``unmeasured`` instead of being faked.

Missing evidence never passes: fewer valid samples than the protocol minimum is
``insufficient``, an unmeasured condition or a stall check that did not run makes
the overall verdict ``insufficient``, and a p99 above the ceiling adds
``RUNTIME_CHANGE_REQUIRED``.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import platform
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROTOCOL_PATH = Path(__file__).with_name("protocol.json")
SCHEMA = "ctx-bench/1"
PERCENTILES: tuple[int, ...] = (50, 95, 99)
PERCENTILE_METHOD = "nearest-rank: value at 1-based rank ceil(p/100*n) of sorted samples"
CONDITIONS: tuple[str, ...] = ("cold", "warm")
DROP_CACHES_PATH = Path("/proc/sys/vm/drop_caches")

# Built-in handlers run with -I (isolated: ignore env vars and user site) and -S
# (no site import) so they measure bare interpreter startup plus reading stdin.
NOOP_CODE = "import sys; sys.stdin.buffer.read()"
STALL_CODE = "import sys, time; sys.stdin.buffer.read(); time.sleep(float(sys.argv[1]))"

STATUS_MET = "met"
STATUS_EXCEEDED = "exceeded"
STATUS_INSUFFICIENT = "insufficient"
STATUS_UNMEASURED = "unmeasured"
STATUS_FAILED_RUNS = "failed_runs"

VERDICT_PASS = "pass"
VERDICT_FAIL = "fail"
VERDICT_INSUFFICIENT = "insufficient"

DEFAULT_SAMPLE_TIMEOUT_S = 10.0
DEFAULT_WARMUP = 5
DEFAULT_STALL_RUNS = 3
DEFAULT_KILL_GRACE_S = 2.0


# ---------------------------------------------------------------------------
# Pure statistics and verdict logic (deterministic, unit tested)
# ---------------------------------------------------------------------------


def nearest_rank(sorted_values: Sequence[float], pct: float) -> float | None:
    """Return the nearest-rank percentile of already-sorted values, or None if empty."""
    if not 0 < pct <= 100:
        raise ValueError(f"percentile must be in (0, 100], got {pct}")
    n = len(sorted_values)
    if n == 0:
        return None
    rank = max(1, math.ceil(pct / 100 * n))
    return sorted_values[rank - 1]


def percentiles_ms(samples_ns: Sequence[int]) -> dict[str, float | None]:
    """Compute p50/p95/p99 in milliseconds (rounded to 3 places) from nanosecond samples."""
    ordered = sorted(samples_ns)
    out: dict[str, float | None] = {}
    for pct in PERCENTILES:
        value = nearest_rank(ordered, pct)
        out[f"p{pct}"] = None if value is None else round(value / 1e6, 3)
    return out


def summarize(
    samples_ns: Sequence[int],
    *,
    min_samples: int,
    p99_ceiling_ms: float,
    failures: int = 0,
    timeouts: int = 0,
) -> dict[str, Any]:
    """Summarize one hook/condition cell and classify it.

    Every attempt counts. ``samples_ns`` holds completed runs only; ``failures`` is
    the number of attempts that timed out or exited non-zero, of which ``timeouts``
    timed out. Status, in order of precedence:

    * ``failed_runs`` if any attempt failed. A timeout is effectively infinite
      latency, so dropping it would let a handler that hangs on 5% of runs report a
      passing p99. Percentiles are still shown, over completed runs only.
    * ``insufficient`` when completed samples fall below ``min_samples`` (this
      includes zero samples).
    * ``exceeded`` when p99 is above the ceiling, else ``met``.
    """
    if timeouts > failures:
        raise ValueError("timeouts cannot exceed failures")
    stats = percentiles_ms(samples_ns)
    n = len(samples_ns)
    if failures > 0:
        status = STATUS_FAILED_RUNS
    elif n < min_samples or stats["p99"] is None:
        status = STATUS_INSUFFICIENT
    elif stats["p99"] > p99_ceiling_ms:
        status = STATUS_EXCEEDED
    else:
        status = STATUS_MET
    return {
        "status": status,
        "attempts": n + failures,
        "samples": n,
        "failures": failures,
        "timeouts": timeouts,
        "min_samples": min_samples,
        "percentiles_over": "completed samples",
        **stats,
    }


def unmeasured_cell(reason: str, min_samples: int) -> dict[str, Any]:
    """A cell that could not be measured honestly (never counts as met)."""
    return {
        "status": STATUS_UNMEASURED,
        "reason": reason,
        "attempts": 0,
        "samples": 0,
        "failures": 0,
        "timeouts": 0,
        "min_samples": min_samples,
        **{f"p{pct}": None for pct in PERCENTILES},
    }


def decide(
    latency: dict[str, dict[str, dict[str, Any]]],
    stall: dict[str, Any],
    *,
    exceeded_flag: str,
) -> tuple[str, list[str], list[str]]:
    """Return ``(verdict, flags, reasons)`` for the whole run.

    ``fail`` wins over ``insufficient``: a measured p99 miss, a failed or timed-out
    attempt, or an unreleased stall is a real failure even if other evidence is
    missing. A p99 miss or any timed-out attempt adds ``exceeded_flag``. ``pass`` needs every cell
    ``met`` and the stall check ``released``.
    """
    flags: list[str] = []
    failed: list[str] = []
    missing: list[str] = []
    over_budget = False
    if not latency:
        missing.append("latency: no hooks measured")
    for hook, cells in latency.items():
        for condition in CONDITIONS:
            cell = cells.get(condition)
            label = f"latency.{hook}.{condition}"
            if cell is None:
                missing.append(f"{label}: not run")
            elif cell["status"] == STATUS_EXCEEDED:
                over_budget = True
                failed.append(f"{label}: p99 {cell['p99']} ms above ceiling")
            elif cell["status"] == STATUS_FAILED_RUNS:
                over_budget = over_budget or cell.get("timeouts", 0) > 0
                failed.append(
                    f"{label}: {cell['failures']} of {cell['attempts']} attempts failed "
                    f"({cell.get('timeouts', 0)} timed out)"
                )
            elif cell["status"] != STATUS_MET:
                missing.append(f"{label}: {cell['status']}")
    if over_budget:
        flags.append(exceeded_flag)

    stall_status = stall.get("status")
    if stall_status == "failed":
        failed.append("fail_open_timeout_check: stalled handler was not released")
    elif stall_status != "released":
        missing.append(f"fail_open_timeout_check: {stall_status}")

    if failed:
        return VERDICT_FAIL, flags, failed + missing
    if missing:
        return VERDICT_INSUFFICIENT, flags, missing
    return VERDICT_PASS, flags, []


# ---------------------------------------------------------------------------
# Protocol, payloads and handlers
# ---------------------------------------------------------------------------


def load_latency_protocol(path: Path = PROTOCOL_PATH) -> dict[str, Any]:
    """Load the frozen ``latency`` block from ``protocol.json``."""
    data = json.loads(path.read_text(encoding="utf-8"))
    block = data.get("latency")
    if not isinstance(block, dict):
        raise ValueError(f"{path.name} has no 'latency' object")
    return block


def mock_payload(hook: str) -> bytes:
    """A representative, clearly synthetic hook payload for ``hook``."""
    payload = {
        "_mock": "ctx-bench synthetic payload; not from a real harness",
        "hook": hook,
        "hook_event_name": hook,
        "session_id": "bench-session-0000",
        "turn_id": "bench-turn-0000",
        "cwd": ".",
        "tool_name": "Bash",
        "tool_use_id": "bench-call-0000",
        "tool_input": {"command": "echo bench", "description": "synthetic"},
        "tool_response": {"stdout": "bench\n", "stderr": "", "exit_code": 0},
        "stop_hook_active": False,
    }
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


def noop_argv() -> list[str]:
    """Built-in no-op handler: isolated interpreter that drains stdin and exits."""
    return [sys.executable, "-I", "-S", "-c", NOOP_CODE]


def stall_argv(seconds: float) -> list[str]:
    """Built-in stalling handler: drains stdin, then sleeps ``seconds``."""
    return [sys.executable, "-I", "-S", "-c", STALL_CODE, str(seconds)]


def parse_command(command: str) -> list[str]:
    """Split a user command string into argv (POSIX rules except on Windows)."""
    if os.name == "nt":
        # Non-POSIX mode keeps backslashes in paths but also keeps the quotes.
        argv = [_unquote(tok) for tok in shlex.split(command, posix=False)]
    else:
        argv = shlex.split(command)
    if not argv:
        raise ValueError("--command is empty")
    return argv


def _unquote(token: str) -> str:
    if len(token) >= 2 and token[0] == token[-1] and token[0] in "\"'":
        return token[1:-1]
    return token


def hook_argv(template: Sequence[str], hook: str) -> list[str]:
    """Substitute ``{hook}`` in each argument of a command template."""
    return [arg.replace("{hook}", hook) for arg in template]


# ---------------------------------------------------------------------------
# Process control
# ---------------------------------------------------------------------------


def _spawn_kwargs() -> dict[str, Any]:
    """Put the child in its own process group so a timeout can kill the whole group."""
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}  # type: ignore[attr-defined]
    return {"start_new_session": True}


def kill_method() -> str:
    """Describe how a timed-out handler is killed on this platform."""
    if os.name == "nt":
        return "taskkill /T /F (process tree; POSIX process groups unsupported on Windows)"
    return "killpg(SIGKILL) on the handler's own session/process group"


def _kill_tree(proc: subprocess.Popen[bytes]) -> None:
    if os.name == "nt":
        taskkill = shutil.which("taskkill")
        if taskkill:
            subprocess.run(
                [taskkill, "/T", "/F", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        if proc.poll() is None:
            proc.kill()
        return
    # The handler may exit between the timeout and the kill.
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)


@dataclass(frozen=True, slots=True)
class RunResult:
    """Outcome of one externally timed handler invocation."""

    elapsed_ns: int
    returncode: int | None
    timed_out: bool
    released: bool


def run_once(
    argv: Sequence[str],
    payload: bytes,
    *,
    timeout_s: float,
    cwd: Path,
    env: dict[str, str],
    kill_grace_s: float = DEFAULT_KILL_GRACE_S,
) -> RunResult:
    """Spawn ``argv``, feed ``payload`` on stdin, and time spawn-to-release.

    If the handler outlives ``timeout_s`` its process group is killed. ``released``
    is true when the process was reaped (naturally or after the kill) within the
    grace period, i.e. the caller is no longer blocked on it.
    """
    start = time.perf_counter_ns()
    proc = subprocess.Popen(
        list(argv),
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=cwd,
        env=env,
        **_spawn_kwargs(),
    )
    timed_out = False
    released = True
    try:
        proc.communicate(payload, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_tree(proc)
        try:
            proc.wait(timeout=kill_grace_s)
        except subprocess.TimeoutExpired:
            released = False
    elapsed = time.perf_counter_ns() - start
    if not released:
        # Do not leak the child even though the measurement already failed.
        proc.kill()
        proc.wait()
    return RunResult(elapsed, proc.returncode, timed_out, released)


# ---------------------------------------------------------------------------
# Cold start
# ---------------------------------------------------------------------------


def cold_support(method: str) -> tuple[bool, str]:
    """Return ``(supported, reason)`` for a cold-start method on this platform."""
    if method == "process":
        return True, "fresh process, new empty cwd and PYTHONPYCACHEPREFIX, no warm-up"
    if method == "drop-caches":
        if not sys.platform.startswith("linux"):
            return False, f"drop-caches needs Linux /proc/sys/vm/drop_caches ({sys.platform})"
        if not os.access(DROP_CACHES_PATH, os.W_OK):
            return False, "drop-caches needs root write access to /proc/sys/vm/drop_caches"
        return True, "process method plus sync and drop_caches=3 before each sample"
    raise ValueError(f"unknown cold method {method!r}")


def describe_cold_method(method: str) -> dict[str, Any]:
    supported, reason = cold_support(method)
    cleared = ["python_bytecode_cache", "working_directory", "warm_up_runs"]
    not_cleared = ["os_page_cache"]
    if method == "drop-caches" and supported:
        cleared.append("os_page_cache")
        not_cleared = ["cpu_caches", "disk_controller_cache"]
    return {
        "method": method,
        "platform": sys.platform,
        "supported": supported,
        "description": reason,
        "cleared": cleared,
        "not_cleared": not_cleared,
    }


def _drop_os_caches() -> None:
    os.sync()
    DROP_CACHES_PATH.write_text("3\n", encoding="ascii")


def _child_env(pycache: Path) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPYCACHEPREFIX"] = str(pycache)
    return env


# ---------------------------------------------------------------------------
# Measurement loops
# ---------------------------------------------------------------------------


def measure_cell(
    argv: Sequence[str],
    hook: str,
    condition: str,
    *,
    samples: int,
    warmup: int,
    sample_timeout_s: float,
    cold_method: str,
    workdir: Path,
) -> tuple[list[int], int]:
    """Run ``samples`` attempts for one hook/condition.

    Returns ``(completed_ns, failures, timeouts)``. An attempt completes only if the
    handler exits 0 before ``sample_timeout_s``; every other attempt is counted as
    a failure (and as a timeout if it ran out of time), never silently dropped.
    """
    payload = mock_payload(hook)
    ok: list[int] = []
    failures = 0
    timeouts = 0
    if condition == "warm":
        cell_dir = Path(tempfile.mkdtemp(prefix=f"warm-{hook}-", dir=workdir))
        env = _child_env(cell_dir / "pycache")
        for _ in range(warmup):
            run_once(argv, payload, timeout_s=sample_timeout_s, cwd=cell_dir, env=env)
    for _ in range(samples):
        if condition == "cold":
            # Fresh dirs per sample: nothing from a previous run can be reused.
            cell_dir = Path(tempfile.mkdtemp(prefix=f"cold-{hook}-", dir=workdir))
            env = _child_env(cell_dir / "pycache")
            if cold_method == "drop-caches":
                _drop_os_caches()
        result = run_once(argv, payload, timeout_s=sample_timeout_s, cwd=cell_dir, env=env)
        if result.timed_out or result.returncode != 0:
            failures += 1
            timeouts += int(result.timed_out)
        else:
            ok.append(result.elapsed_ns)
    return ok, failures, timeouts


def run_latency(
    argv_template: Sequence[str],
    hooks: Sequence[str],
    conditions: Sequence[str],
    *,
    samples: int,
    warmup: int,
    sample_timeout_s: float,
    cold_method: str,
    min_samples: int,
    p99_ceiling_ms: float,
    workdir: Path,
) -> dict[str, dict[str, dict[str, Any]]]:
    cold_ok, cold_reason = cold_support(cold_method)
    results: dict[str, dict[str, dict[str, Any]]] = {}
    for hook in hooks:
        argv = hook_argv(argv_template, hook)
        cells: dict[str, dict[str, Any]] = {}
        for condition in conditions:
            if condition == "cold" and not cold_ok:
                cells[condition] = unmeasured_cell(cold_reason, min_samples)
                continue
            ok, failures, timeouts = measure_cell(
                argv,
                hook,
                condition,
                samples=samples,
                warmup=warmup,
                sample_timeout_s=sample_timeout_s,
                cold_method=cold_method,
                workdir=workdir,
            )
            cells[condition] = summarize(
                ok,
                min_samples=min_samples,
                p99_ceiling_ms=p99_ceiling_ms,
                failures=failures,
                timeouts=timeouts,
            )
        results[hook] = cells
    return results


def run_stall(
    *,
    stall_seconds: float,
    timeout_s: float,
    runs: int,
    kill_grace_s: float,
    workdir: Path,
) -> dict[str, Any]:
    """Run the stalling handler ``runs`` times under an external timeout.

    ``released`` means every run was cut off by the timeout and reaped within the
    grace period. Runs that are not cut off (the handler finished first) or a run
    count of zero cannot show release, so they are ``insufficient``, never passing.
    """
    argv = stall_argv(stall_seconds)
    payload = mock_payload("stop")
    env = _child_env(workdir / "stall-pycache")
    records: list[dict[str, Any]] = []
    for _ in range(runs):
        result = run_once(
            argv, payload, timeout_s=timeout_s, cwd=workdir, env=env, kill_grace_s=kill_grace_s
        )
        records.append(
            {
                "release_ms": round(result.elapsed_ns / 1e6, 3),
                "timed_out": result.timed_out,
                "released": result.released,
                "returncode": result.returncode,
            }
        )
    if not records:
        status = "insufficient"
    elif any(not r["released"] for r in records):
        status = "failed"
    elif all(r["timed_out"] for r in records):
        status = "released"
    else:
        status = "insufficient"
    return {
        "status": status,
        "simulated_harness_timeout_seconds": timeout_s,
        "stall_handler_sleep_seconds": stall_seconds,
        "kill_grace_seconds": kill_grace_s,
        "kill_method": kill_method(),
        "runs": records,
        "separate_from_normal_latency_samples": True,
        "note": (
            "Simulates the harness timeout in this runner. P7 still needs the real "
            "harness to confirm it releases the turn."
        ),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

HELP_EPILOG = """\
modes:
  latency  Time the hook command per hook and condition (cold, warm) and report
           p50/p95/p99 (nearest-rank). The built-in no-op handler is used unless
           --command is given; '{hook}' in --command is replaced per hook.
  stall    Run a built-in handler that sleeps --stall-seconds under an external
           --timeout, kill its process group on timeout, and report whether it was
           released. Stall runs are never mixed into latency samples.
  all      Both (default). Only 'all' can produce a pass verdict.

cold start (--cold-method):
  process      Fresh process, new empty cwd and PYTHONPYCACHEPREFIX, no warm-up.
               OS page cache is not cleared (reported under cold_method).
  drop-caches  Also sync + drop_caches before each sample. Linux as root only;
               elsewhere cold is reported as 'unmeasured', never faked.

verdict:
  pass          every hook/condition 'met' (no failed attempts, >= protocol minimum
                samples, p99 at or below the ceiling) and the stalled handler was
                released.
  fail          a p99 above the ceiling or any timed-out attempt (both add
                RUNTIME_CHANGE_REQUIRED), any non-zero exit, or a stalled handler
                that was not released.
  insufficient  anything missing: too few samples, unmeasured cold, mode not run.
  Exit code is 0 only for pass, 1 otherwise, 2 for usage errors.

All payloads are synthetic mocks. No harness is invoked.
"""


def build_parser(protocol: dict[str, Any]) -> argparse.ArgumentParser:
    stall_cfg = protocol.get("fail_open_timeout_check", {})
    parser = argparse.ArgumentParser(
        prog="python -m experiments.ctx bench",
        description=(
            "Externally time hook handlers (H3, probes P7 and P11). Each sample spawns "
            "the handler, writes a mock JSON payload to stdin, and measures spawn to "
            "exit with time.perf_counter_ns."
        ),
        epilog=HELP_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--mode", choices=("latency", "stall", "all"), default="all")
    parser.add_argument(
        "--command",
        help="Hook command to time instead of the built-in no-op (shell-style quoting).",
    )
    parser.add_argument(
        "--hooks",
        default=",".join(protocol["hooks"]),
        help="Comma-separated hooks to time (default: protocol hooks).",
    )
    parser.add_argument(
        "--conditions",
        default=",".join(CONDITIONS),
        help="Comma-separated subset of cold,warm (default: both).",
    )
    parser.add_argument(
        "--samples",
        type=int,
        default=int(protocol["min_samples_per_hook_per_condition"]),
        help="Samples per hook and condition (default and pass minimum: %(default)s).",
    )
    parser.add_argument("--warmup", type=int, default=DEFAULT_WARMUP, help="Discarded warm runs.")
    parser.add_argument(
        "--sample-timeout",
        type=float,
        default=DEFAULT_SAMPLE_TIMEOUT_S,
        help="Seconds before a latency sample is killed and counted as a failure.",
    )
    parser.add_argument("--cold-method", choices=("process", "drop-caches"), default="process")
    parser.add_argument(
        "--timeout",
        type=float,
        default=float(stall_cfg.get("harness_timeout_seconds", 1)),
        help="Simulated harness timeout for stall runs, seconds (default: %(default)s).",
    )
    parser.add_argument(
        "--stall-seconds",
        type=float,
        default=float(stall_cfg.get("stall_handler_sleep_seconds", 5)),
        help="How long the stalling handler sleeps (default: %(default)s).",
    )
    parser.add_argument("--stall-runs", type=int, default=DEFAULT_STALL_RUNS)
    parser.add_argument("--kill-grace", type=float, default=DEFAULT_KILL_GRACE_S)
    parser.add_argument("--output", type=Path, help="Write the JSON report here, not stdout.")
    return parser


def _split_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for ``python -m experiments.ctx bench``.

    Returns an exit code instead of raising ``SystemExit`` for ``--help`` and usage
    errors, so the lazy dispatcher and tests get an int back.
    """
    try:
        return _run(list(sys.argv[1:] if argv is None else argv))
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 2)


def _run(argv: list[str]) -> int:
    protocol = load_latency_protocol()
    parser = build_parser(protocol)
    args = parser.parse_args(argv)

    conditions = _split_csv(args.conditions)
    bad = [c for c in conditions if c not in CONDITIONS]
    if bad:
        parser.error(f"unknown condition(s): {', '.join(bad)}")
    hooks = _split_csv(args.hooks)
    if args.samples < 0 or args.warmup < 0 or args.stall_runs < 0:
        parser.error("--samples, --warmup and --stall-runs must be >= 0")
    if args.mode in ("stall", "all") and args.stall_seconds <= args.timeout:
        parser.error("--stall-seconds must exceed --timeout or the stall check proves nothing")
    try:
        template = parse_command(args.command) if args.command else noop_argv()
    except ValueError as exc:
        parser.error(str(exc))

    min_samples = int(protocol["min_samples_per_hook_per_condition"])
    ceiling = float(protocol["p99_ceiling_ms"])
    exceeded_flag = str(protocol.get("exceeded_flag", "RUNTIME_CHANGE_REQUIRED"))

    with tempfile.TemporaryDirectory(prefix="ctx-bench-") as tmp:
        workdir = Path(tmp)
        latency: dict[str, dict[str, dict[str, Any]]] = {}
        if args.mode in ("latency", "all"):
            latency = run_latency(
                template,
                hooks,
                conditions,
                samples=args.samples,
                warmup=args.warmup,
                sample_timeout_s=args.sample_timeout,
                cold_method=args.cold_method,
                min_samples=min_samples,
                p99_ceiling_ms=ceiling,
                workdir=workdir,
            )
        if args.mode in ("stall", "all"):
            stall = run_stall(
                stall_seconds=args.stall_seconds,
                timeout_s=args.timeout,
                runs=args.stall_runs,
                kill_grace_s=args.kill_grace,
                workdir=workdir,
            )
        else:
            stall = {"status": "not_run"}

    verdict, flags, reasons = decide(latency, stall, exceeded_flag=exceeded_flag)
    report = {
        "schema": SCHEMA,
        "rule_id": protocol.get("rule_id", "H3"),
        "probes": ["P7", "P11"],
        "mode": args.mode,
        "verdict": verdict,
        "flags": flags,
        "reasons": reasons,
        "measurement_boundary": protocol.get("measurement_boundary"),
        "timer": "time.perf_counter_ns, spawn to reap, measured outside the handler",
        "percentile_method": PERCENTILE_METHOD,
        "p99_ceiling_ms": ceiling,
        "min_samples_per_hook_per_condition": min_samples,
        "payloads": "synthetic mock JSON on stdin",
        "handler": "command" if args.command else "builtin-noop",
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "cold_method": describe_cold_method(args.cold_method),
        "latency": latency,
        "fail_open_timeout_check": stall,
    }
    text = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0 if verdict == VERDICT_PASS else 1


if __name__ == "__main__":
    raise SystemExit(main())
