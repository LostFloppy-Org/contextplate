"""Tests for ``experiments.ctx.bench`` (external hook timing runner, issue #29).

Percentile and verdict logic is tested with fixed inputs. Subprocess tests use
tiny sample counts and assert on statuses, never on wall-clock thresholds.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if not (REPO_ROOT / "experiments").is_dir():
    pytest.importorskip("experiments.ctx")

BENCH_MODULE = "experiments.ctx.bench"
bench: Any = None  # bound per test by the autouse fixture below


@pytest.fixture(autouse=True)
def _bench_module() -> Any:
    """Import bench per test and unload it afterwards.

    A module-level import would leave ``experiments.ctx.bench`` in ``sys.modules``
    for the whole session and break the scaffold test that checks ``--help``
    imports no subcommand.
    """
    global bench
    bench = importlib.import_module(BENCH_MODULE)
    yield bench
    sys.modules.pop(BENCH_MODULE, None)
    package = sys.modules.get("experiments.ctx")
    if package is not None and hasattr(package, "bench"):
        delattr(package, "bench")


PROTOCOL = json.loads((REPO_ROOT / "experiments/ctx/protocol.json").read_text("utf-8"))["latency"]
MS = 1_000_000


def _met_cell() -> dict[str, Any]:
    return bench.summarize([5 * MS] * 3, min_samples=3, p99_ceiling_ms=75.0)


def _all_met(hooks: tuple[str, ...] = ("pre_tool", "stop")) -> dict[str, Any]:
    return {hook: {c: _met_cell() for c in bench.CONDITIONS} for hook in hooks}


def _run_main(argv: list[str], tmp_path: Path) -> tuple[int, dict[str, Any]]:
    out = tmp_path / "report.json"
    rc = bench.main([*argv, "--output", str(out)])
    return rc, json.loads(out.read_text("utf-8"))


# ---------------------------------------------------------------------------
# Percentile math (fixed inputs)
# ---------------------------------------------------------------------------


def test_nearest_rank_on_one_to_hundred() -> None:
    values = list(range(1, 101))
    assert bench.nearest_rank(values, 50) == 50
    assert bench.nearest_rank(values, 95) == 95
    assert bench.nearest_rank(values, 99) == 99
    assert bench.nearest_rank(values, 100) == 100


def test_nearest_rank_small_and_uneven_sets() -> None:
    assert bench.nearest_rank([7], 50) == 7
    assert bench.nearest_rank([7], 99) == 7
    # n=10: p50 -> rank 5, p95 -> rank ceil(9.5)=10, p99 -> rank 10.
    ten = [10, 20, 30, 40, 50, 60, 70, 80, 90, 1000]
    assert bench.nearest_rank(ten, 50) == 50
    assert bench.nearest_rank(ten, 95) == 1000
    assert bench.nearest_rank(ten, 99) == 1000
    # n=4: p50 -> rank 2 (no interpolation between 2 and 3).
    assert bench.nearest_rank([1, 2, 3, 4], 50) == 2


def test_nearest_rank_empty_and_invalid() -> None:
    assert bench.nearest_rank([], 50) is None
    with pytest.raises(ValueError):
        bench.nearest_rank([1], 0)
    with pytest.raises(ValueError):
        bench.nearest_rank([1], 101)


def test_percentiles_ms_sorts_and_converts() -> None:
    samples = [3 * MS, 1 * MS, 2 * MS, 4 * MS]
    assert bench.percentiles_ms(samples) == {"p50": 2.0, "p95": 4.0, "p99": 4.0}
    assert bench.percentiles_ms([]) == {"p50": None, "p95": None, "p99": None}


# ---------------------------------------------------------------------------
# Cell status and overall verdict
# ---------------------------------------------------------------------------


def test_summarize_met_exceeded_and_ceiling_boundary() -> None:
    assert bench.summarize([75 * MS] * 4, min_samples=4, p99_ceiling_ms=75.0)["status"] == "met"
    cell = bench.summarize([10 * MS] * 3 + [76 * MS], min_samples=4, p99_ceiling_ms=75.0)
    assert cell["status"] == "exceeded"
    assert cell["p99"] == 76.0


def test_summarize_missing_samples_is_insufficient() -> None:
    empty = bench.summarize([], min_samples=100, p99_ceiling_ms=75.0)
    assert empty["status"] == "insufficient"
    assert empty["p99"] is None
    few = bench.summarize([1 * MS] * 99, min_samples=100, p99_ceiling_ms=75.0)
    assert few["status"] == "insufficient"
    assert (few["attempts"], few["samples"], few["failures"]) == (99, 99, 0)


def test_summarize_failed_attempts_block_met_even_above_minimum() -> None:
    # 100 fast completions plus 5 timeouts: dropping the timeouts would report met.
    cell = bench.summarize(
        [1 * MS] * 100, min_samples=100, p99_ceiling_ms=75.0, failures=5, timeouts=5
    )
    assert cell["status"] == "failed_runs"
    assert (cell["attempts"], cell["samples"], cell["failures"], cell["timeouts"]) == (
        105,
        100,
        5,
        5,
    )
    assert cell["p99"] == 1.0  # shown, but over completed samples only
    with pytest.raises(ValueError):
        bench.summarize([], min_samples=1, p99_ceiling_ms=75.0, failures=1, timeouts=2)


def test_decide_failed_runs_fail_and_timeouts_add_flag() -> None:
    latency = _all_met()
    latency["stop"]["warm"] = bench.summarize(
        [1 * MS] * 3, min_samples=3, p99_ceiling_ms=75.0, failures=1, timeouts=1
    )
    verdict, flags, reasons = bench.decide(
        latency, {"status": "released"}, exceeded_flag="RUNTIME_CHANGE_REQUIRED"
    )
    assert verdict == "fail"
    assert flags == ["RUNTIME_CHANGE_REQUIRED"]
    assert "latency.stop.warm: 1 of 4 attempts failed (1 timed out)" in reasons

    latency["stop"]["warm"] = bench.summarize(
        [1 * MS] * 3, min_samples=3, p99_ceiling_ms=75.0, failures=1
    )
    verdict, flags, _ = bench.decide(latency, {"status": "released"}, exceeded_flag="X")
    assert (verdict, flags) == ("fail", [])


def test_decide_pass_requires_everything() -> None:
    verdict, flags, reasons = bench.decide(
        _all_met(), {"status": "released"}, exceeded_flag="RUNTIME_CHANGE_REQUIRED"
    )
    assert (verdict, flags, reasons) == ("pass", [], [])


@pytest.mark.parametrize(
    "stall_status, expected",
    [("not_run", "insufficient"), ("insufficient", "insufficient"), ("failed", "fail")],
)
def test_decide_stall_check_gates_pass(stall_status: str, expected: str) -> None:
    verdict, _, reasons = bench.decide(
        _all_met(), {"status": stall_status}, exceeded_flag="RUNTIME_CHANGE_REQUIRED"
    )
    assert verdict == expected
    assert any("fail_open_timeout_check" in r for r in reasons)


def test_decide_missing_condition_unmeasured_and_empty_latency() -> None:
    latency = _all_met()
    del latency["stop"]["cold"]
    verdict, _, reasons = bench.decide(latency, {"status": "released"}, exceeded_flag="X")
    assert verdict == "insufficient"
    assert "latency.stop.cold: not run" in reasons

    latency = _all_met()
    latency["pre_tool"]["cold"] = bench.unmeasured_cell("no cold start", 100)
    verdict, _, reasons = bench.decide(latency, {"status": "released"}, exceeded_flag="X")
    assert verdict == "insufficient"
    assert "latency.pre_tool.cold: unmeasured" in reasons

    verdict, _, _ = bench.decide({}, {"status": "released"}, exceeded_flag="X")
    assert verdict == "insufficient"


def test_decide_exceeded_adds_runtime_flag_and_fails() -> None:
    latency = _all_met()
    latency["stop"]["warm"] = bench.summarize([90 * MS] * 3, min_samples=3, p99_ceiling_ms=75.0)
    latency["pre_tool"]["cold"] = bench.unmeasured_cell("no cold start", 3)
    verdict, flags, reasons = bench.decide(
        latency, {"status": "released"}, exceeded_flag=PROTOCOL["exceeded_flag"]
    )
    assert verdict == "fail"
    assert flags == ["RUNTIME_CHANGE_REQUIRED"]
    assert any("latency.stop.warm" in r for r in reasons)


# ---------------------------------------------------------------------------
# Protocol alignment, payloads, cold-start support
# ---------------------------------------------------------------------------


def test_protocol_fields_drive_defaults() -> None:
    block = bench.load_latency_protocol()
    assert block == PROTOCOL
    assert tuple(block["conditions"]) == bench.CONDITIONS
    assert block["reported_percentiles"] == [f"p{p}" for p in bench.PERCENTILES]
    args = bench.build_parser(block).parse_args([])
    assert args.samples == block["min_samples_per_hook_per_condition"] == 100
    assert args.timeout == block["fail_open_timeout_check"]["harness_timeout_seconds"]
    assert args.stall_seconds == block["fail_open_timeout_check"]["stall_handler_sleep_seconds"]
    assert args.hooks.split(",") == block["hooks"]


def test_mock_payload_is_labelled_json() -> None:
    payload = json.loads(bench.mock_payload("pre_tool"))
    assert payload["hook"] == "pre_tool"
    assert "synthetic" in payload["_mock"]


def test_parse_command_strips_quotes(monkeypatch: pytest.MonkeyPatch) -> None:
    command = '"/opt/py dir/python" -c "print(1)"'
    assert bench.parse_command(command) == ["/opt/py dir/python", "-c", "print(1)"]
    monkeypatch.setattr(bench.os, "name", "nt")
    win = r'"C:\Py 3\python.exe" -c "print(1)"'
    assert bench.parse_command(win) == [r"C:\Py 3\python.exe", "-c", "print(1)"]
    with pytest.raises(ValueError):
        bench.parse_command("   ")


def test_hook_argv_substitutes_placeholder() -> None:
    assert bench.hook_argv(["h", "--event", "{hook}"], "stop") == ["h", "--event", "stop"]


def test_builtin_handlers_are_isolated() -> None:
    for argv in (bench.noop_argv(), bench.stall_argv(1.0)):
        assert argv[1:3] == ["-I", "-S"]


def test_cold_method_support_is_honest() -> None:
    supported, _ = bench.cold_support("process")
    assert supported is True
    assert "os_page_cache" in bench.describe_cold_method("process")["not_cleared"]
    if not sys.platform.startswith("linux") or not os.access(bench.DROP_CACHES_PATH, os.W_OK):
        assert bench.cold_support("drop-caches")[0] is False


def test_unsupported_cold_method_reports_unmeasured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bench, "cold_support", lambda method: (False, "not supported here"))
    rc, report = _run_main(
        ["--mode", "latency", "--hooks", "stop", "--conditions", "cold", "--samples", "1"],
        tmp_path,
    )
    assert rc == 1
    cell = report["latency"]["stop"]["cold"]
    assert cell["status"] == "unmeasured"
    assert cell["samples"] == 0
    assert report["verdict"] == "insufficient"


# ---------------------------------------------------------------------------
# CLI end to end (small sample counts)
# ---------------------------------------------------------------------------


def test_help_documents_modes(capsys: pytest.CaptureFixture[str]) -> None:
    assert bench.main(["--help"]) == 0
    out = capsys.readouterr().out
    for word in ("latency", "stall", "all", "cold", "warm", "drop-caches", "unmeasured"):
        assert word in out


def test_python_m_bench_help() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "experiments.ctx", "bench", "--help"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "--cold-method" in proc.stdout


def test_usage_errors_return_two(capsys: pytest.CaptureFixture[str]) -> None:
    assert bench.main(["--conditions", "lukewarm"]) == 2
    assert bench.main(["--timeout", "2", "--stall-seconds", "1"]) == 2
    assert bench.main(["--samples", "-1"]) == 2
    capsys.readouterr()


def test_too_few_samples_never_pass(tmp_path: Path) -> None:
    rc, report = _run_main(
        ["--mode", "latency", "--hooks", "pre_tool", "--samples", "2", "--warmup", "0"],
        tmp_path,
    )
    assert rc == 1
    assert report["verdict"] == "insufficient"
    for condition in ("cold", "warm"):
        cell = report["latency"]["pre_tool"][condition]
        assert cell["status"] == "insufficient"
        assert cell["samples"] == 2
        assert cell["min_samples"] == 100
        assert cell["p99"] is not None
    assert report["fail_open_timeout_check"]["status"] == "not_run"


def test_zero_samples_reported_as_missing(tmp_path: Path) -> None:
    rc, report = _run_main(
        ["--mode", "latency", "--hooks", "stop", "--conditions", "warm", "--samples", "0"],
        tmp_path,
    )
    assert rc == 1
    cell = report["latency"]["stop"]["warm"]
    assert cell["status"] == "insufficient"
    assert cell["samples"] == 0
    assert cell["p50"] is None


def test_failing_handler_samples_are_excluded(tmp_path: Path) -> None:
    command = f'"{sys.executable}" -I -S -c "raise SystemExit(3)"'
    rc, report = _run_main(
        [
            "--mode",
            "latency",
            "--command",
            command,
            "--hooks",
            "stop",
            "--conditions",
            "warm",
            "--samples",
            "2",
            "--warmup",
            "0",
        ],
        tmp_path,
    )
    assert rc == 1
    cell = report["latency"]["stop"]["warm"]
    assert cell["samples"] == 0
    assert cell["attempts"] == 2
    assert cell["failures"] == 2
    assert cell["status"] == "failed_runs"
    assert report["handler"] == "command"
    assert report["verdict"] == "fail"


# Handler that misbehaves on every second invocation, tracked via a counter file.
# argv: <counter path> <fail|hang>
FLAKY_CODE = (
    "import pathlib, sys, time; sys.stdin.buffer.read(); p = pathlib.Path(sys.argv[1]); "
    "n = int(p.read_text()) if p.exists() else 0; p.write_text(str(n + 1)); "
    "bad = n % 2 == 1; "
    "time.sleep(30) if bad and sys.argv[2] == 'hang' else None; "
    "raise SystemExit(3 if bad else 0)"
)


@pytest.mark.parametrize("behaviour", ["fail", "hang"])
def test_partially_failing_handler_is_counted(tmp_path: Path, behaviour: str) -> None:
    counter = tmp_path / "counter.txt"
    stats = bench.measure_cell(
        [sys.executable, "-I", "-S", "-c", FLAKY_CODE, str(counter), behaviour],
        "stop",
        "warm",
        samples=4,
        warmup=0,
        sample_timeout_s=0.5 if behaviour == "hang" else 10.0,
        cold_method="process",
        workdir=tmp_path,
    )
    completed, failures, timeouts = stats
    assert len(completed) == 2
    assert failures == 2
    assert timeouts == (2 if behaviour == "hang" else 0)
    cell = bench.summarize(
        completed, min_samples=2, p99_ceiling_ms=1e9, failures=failures, timeouts=timeouts
    )
    assert cell["attempts"] == 4
    assert cell["status"] == "failed_runs"


# Stalling handler that spawns a sleeping child in its process group and writes the
# child's pid to argv[1] before stalling itself.
STALL_WITH_CHILD_CODE = (
    "import pathlib, subprocess, sys, time; sys.stdin.buffer.read(); "
    "c = subprocess.Popen([sys.executable, '-I', '-S', '-c', 'import time; time.sleep(60)']); "
    "pathlib.Path(sys.argv[1]).write_text(str(c.pid)); time.sleep(60)"
)


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.skipif(
    os.name == "nt", reason="process-group kill and pid probing via os.kill are POSIX-only"
)
def test_stall_timeout_kills_handler_children(tmp_path: Path) -> None:
    pid_file = tmp_path / "child.pid"
    result = bench.run_once(
        [sys.executable, "-I", "-S", "-c", STALL_WITH_CHILD_CODE, str(pid_file)],
        bench.mock_payload("stop"),
        timeout_s=2.0,
        cwd=tmp_path,
        env=dict(os.environ),
    )
    assert result.timed_out is True
    assert result.released is True
    assert pid_file.exists(), "handler did not start its child before the timeout"
    child = int(pid_file.read_text())
    # The orphaned child is reaped by init/launchd shortly after SIGKILL. Generous
    # bound: we only fail if it is still alive after 10 s (it would sleep 60 s).
    deadline = time.monotonic() + 10
    while _pid_alive(child) and time.monotonic() < deadline:
        time.sleep(0.05)
    alive = _pid_alive(child)
    if alive:
        os.kill(child, 9)
    assert not alive, "stalled handler's child survived the process-group kill"


def test_stall_runs_are_released_and_kept_separate(tmp_path: Path) -> None:
    rc, report = _run_main(
        [
            "--mode",
            "stall",
            "--timeout",
            "0.2",
            "--stall-seconds",
            "30",
            "--stall-runs",
            "1",
        ],
        tmp_path,
    )
    stall = report["fail_open_timeout_check"]
    assert stall["status"] == "released"
    assert stall["separate_from_normal_latency_samples"] is True
    assert stall["runs"][0]["timed_out"] is True
    assert stall["runs"][0]["released"] is True
    # Latency was not run, so the overall verdict cannot pass.
    assert report["latency"] == {}
    assert report["verdict"] == "insufficient"
    assert rc == 1


def test_stall_with_zero_runs_is_insufficient(tmp_path: Path) -> None:
    stall = bench.run_stall(stall_seconds=5, timeout_s=1, runs=0, kill_grace_s=1, workdir=tmp_path)
    assert stall["status"] == "insufficient"


@pytest.mark.skipif(os.name == "nt", reason="POSIX process-group kill path")
def test_stall_kill_uses_process_group() -> None:
    assert "killpg" in bench.kill_method()
