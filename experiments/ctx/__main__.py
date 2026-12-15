"""CLI entry point for ``python -m experiments.ctx``.

Subcommands are loaded lazily via ``importlib.import_module`` so independent
branches can implement each subcommand module without touching this file.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from collections.abc import Sequence

SUBCOMMANDS: dict[str, tuple[str, str]] = {
    "hook": ("experiments.ctx.hook", "Handle a harness hook event from stdin."),
    "record": ("experiments.ctx.record", "Validate and persist a rationale record from stdin."),
    "probe": ("experiments.ctx.probe", "Run T1 feasibility probes (P1-P12) against harnesses."),
    "bench": ("experiments.ctx.bench", "Measure hook cold/warm latency and timeout release."),
    "evaluate": ("experiments.ctx.evaluate", "Run T7a mechanical evaluation suites."),
    "report": ("experiments.ctx.report", "Summarize probe, latency, and evaluation results."),
}


def build_parser() -> argparse.ArgumentParser:
    """Construct the top-level parser used for help output and usage errors."""
    lines = ["Subcommands:"]
    width = max(len(name) for name in SUBCOMMANDS) + 2
    for name, (_, help_text) in SUBCOMMANDS.items():
        lines.append(f"  {name:<{width}}{help_text}")
    parser = argparse.ArgumentParser(
        prog="python -m experiments.ctx",
        description="Experimental M1 capture and feasibility runner for shared agent context.",
        epilog="\n".join(lines),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "command",
        choices=tuple(SUBCOMMANDS),
        metavar="COMMAND",
        help="Subcommand to execute.",
    )
    parser.add_argument(
        "args",
        nargs=argparse.REMAINDER,
        help="Arguments forwarded to the subcommand.",
    )
    return parser


def dispatch(command: str, args: Sequence[str]) -> int:
    """Lazily import ``SUBCOMMANDS[command]`` and invoke its ``main(argv)``."""
    module_name, _ = SUBCOMMANDS[command]
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name == module_name:
            print(
                f"ctx: subcommand '{command}' is not implemented yet "
                f"(missing module '{module_name}')",
                file=sys.stderr,
            )
            return 1
        raise

    entry = getattr(module, "main", None)
    if not callable(entry):
        print(
            f"ctx: subcommand '{command}' module '{module_name}' does not define a callable main()",
            file=sys.stderr,
        )
        return 1

    result = entry(list(args))
    return 0 if result is None else int(result)


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for ``python -m experiments.ctx``."""
    raw_args = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()

    if not raw_args:
        parser.print_usage(sys.stderr)
        print(
            f"{parser.prog}: error: the following arguments are required: COMMAND",
            file=sys.stderr,
        )
        return 2

    first = raw_args[0]
    if first in ("-h", "--help"):
        parser.print_help(sys.stdout)
        return 0

    if first in SUBCOMMANDS:
        return dispatch(first, raw_args[1:])

    parser.print_usage(sys.stderr)
    valid = ", ".join(SUBCOMMANDS)
    print(
        f"{parser.prog}: error: invalid command '{first}' (choose from {valid})",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
