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
    few = bench.summarize([1 * MS] * 99, min_samples=100, p99_ceiling_ms=75.0, failures=1)
    assert few["status"] == "insufficient"
    assert few["failures"] == 1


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
    assert cell["failures"] == 2
    assert cell["status"] == "insufficient"
    assert report["handler"] == "command"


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
