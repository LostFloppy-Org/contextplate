"""Command-line interface."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from . import CONFIG_PATH, __version__, adopt, doctor, writer
from .adapters import build_context, build_outputs
from .config import (
    AI_APP_NO_EDIT,
    AI_APP_NO_READ,
    DEFAULT_MODULES,
    HARNESSES,
    MODULES,
    Config,
    ConfigError,
    load,
    render,
    set_harnesses,
)
from .model import ContentError
from .presets import PRESETS, commands_for, detect
from .scaffold import canonical_files

CLI_NAMES = {
    "claude": ["claude"],
    "codex": ["codex"],
    "gemini": ["gemini"],
    "cursor": ["cursor-agent", "cursor"],
    "copilot": ["copilot"],
    "aider": ["aider"],
}
DEFAULT_HARNESSES = ["claude", "codex", "copilot", "cursor", "gemini"]


def _module_protect(cfg: Config) -> None:
    """Add the protect patterns that come with enabled modules."""
    if cfg.module("ai_app"):
        cfg.no_read += AI_APP_NO_READ
        cfg.no_edit += AI_APP_NO_EDIT


def _parse_list(value: str | None, valid: dict, what: str) -> list[str] | None:
    if value is None:
        return None
    if value == "all":
        return list(valid)
    if value == "none":
        return []
    items = [v.strip() for v in value.split(",") if v.strip()]
    bad = [v for v in items if v not in valid]
    if bad:
        raise SystemExit(f"error: unknown {what} {bad}. Valid: {', '.join(valid)}")
    return items


def detect_installed() -> list[str]:
    return [h for h, names in CLI_NAMES.items() if any(shutil.which(n) for n in names)]


def _print_result(result: writer.Result, verbose: bool) -> None:
    for a in result.actions:
        if a.kind == "unchanged" and not verbose:
            continue
        detail = f"  ({a.detail})" if a.detail else ""
        print(f"  {a.kind:<9} {a.path}{detail}")
    counts = {
        k: result.count(k) for k in ("create", "update", "delete", "conflict", "keep", "unchanged")
    }
    summary = ", ".join(f"{v} {k}" for k, v in counts.items() if v)
    print(f"  {summary or 'nothing to do'}")


def do_sync(root: Path, *, dry_run=False, force=False, verbose=False, quiet=False) -> int:
    cfg = load(root)
    ctx = build_context(root, cfg)
    result = writer.sync(root, build_outputs(ctx), dry_run=dry_run, force=force)
    if not quiet:
        _print_result(result, verbose)
    for w in cfg.warnings + ctx.warnings:
        print(f"  warning: {w}")
    if result.count("conflict"):
        print(
            "  Conflicts were left untouched. Move your change into .agents/ (the source), then run `ctxplate sync --force`."
        )
    return 1 if (dry_run and result.changed) else 0


def cmd_init(args) -> int:
    root = Path(args.dir).resolve()
    if root.exists() and any(p.name != ".git" for p in root.iterdir()) and not args.force:
        print(
            f"error: {root} is not empty. Use `ctxplate adopt` for existing projects, or --force.",
            file=sys.stderr,
        )
        return 1
    root.mkdir(parents=True, exist_ok=True)
    harnesses = _parse_list(args.harness, HARNESSES, "harness")
    detected_note = ""
    if harnesses is None:
        harnesses = detect_installed() or DEFAULT_HARNESSES
        detected_note = (
            " (detected on PATH)" if detect_installed() else " (default; none detected on PATH)"
        )
    preset = args.preset or detect(root)
    modules = dict(DEFAULT_MODULES)
    for m in _parse_list(args.with_modules, MODULES, "module") or []:
        modules[m] = True
    for m in _parse_list(args.without_modules, MODULES, "module") or []:
        modules[m] = False
    cfg = Config(
        harnesses=harnesses,
        name=args.name or root.name,
        description=args.description or "",
        preset=preset,
        modules=modules,
        commands={**commands_for(preset), "check": ""},
        format=dict(PRESETS[preset]["format"]),
    )
    _module_protect(cfg)
    (root / ".agents").mkdir(exist_ok=True)
    writer.write_text(root / CONFIG_PATH, render(cfg))
    created = 0
    for path, content in canonical_files(cfg).items():
        target = root / path
        if not target.exists():
            writer.write_text(target, content)
            created += 1
    print(f"ctxplate init: {root}")
    print(f"  preset {preset}, harnesses {', '.join(harnesses) or 'none'}{detected_note}")
    print(f"  wrote {CONFIG_PATH} and {created} starter files")
    do_sync(root)
    if not args.no_git and not (root / ".git").exists() and shutil.which("git"):
        subprocess.run(["git", "init", "-q"], cwd=root, check=False)
        print("  initialized git repository")
    print("\nNext:")
    print("  1. Fill in the <placeholders> in AGENTS.md (or ask your agent to, from the code).")
    print(f"  2. Check [commands] in {CONFIG_PATH}, then `ctxplate sync`.")
    print("  3. `ctxplate doctor` any time to check budget and drift.")
    return 0


def cmd_adopt(args) -> int:
    root = Path(args.dir).resolve()
    try:
        p = adopt.plan(
            root,
            harnesses=_parse_list(args.harness, HARNESSES, "harness"),
            preset=args.preset,
            minimal=args.minimal,
        )
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"ctxplate adopt: {root}{'' if args.apply else '  (dry run; nothing written)'}")
    print(f"  preset {p.preset}, harnesses {', '.join(p.harnesses)}")
    if p.moves:
        print("  back up (originals are re-generated from .agents/):")
        for src, dest in p.moves:
            print(f"    move     {src} -> {dest}")
    if p.writes:
        print("  create:")
        for path in sorted(p.writes):
            print(f"    create   {path}")
    for n in p.notes:
        print(f"  note: {n}")
    if not args.apply:
        print("\nRe-run with --apply to make these changes, then review `git diff`.")
        return 0
    adopt.apply(root, p)
    cfg = Config(
        harnesses=p.harnesses,
        name=root.name,
        description="",
        preset=p.preset,
        modules=p.modules,
        commands=p.commands,
        format=dict(PRESETS[p.preset]["format"]) if p.keep_formatter else {},
        mcp=p.mcp,
    )
    _module_protect(cfg)
    writer.write_text(root / CONFIG_PATH, render(cfg))
    print(f"  wrote {CONFIG_PATH}")
    do_sync(root)
    print(
        "\nNext: review `git diff`, merge anything in .agents/imported/ that still matters into AGENTS.md or .agents/, then delete .agents/imported/."
    )
    return 0


def cmd_sync(args) -> int:
    root = Path(args.dir).resolve()
    if args.check:
        rc = do_sync(root, dry_run=True, verbose=args.verbose)
        print("  in sync" if rc == 0 else "  out of sync: run `ctxplate sync`")
        return rc
    print(f"ctxplate sync{' (dry run)' if args.dry_run else ''}: {root}")
    rc = do_sync(root, dry_run=args.dry_run, force=args.force, verbose=args.verbose)
    return 0 if args.dry_run else rc


def cmd_doctor(args) -> int:
    root = Path(args.dir).resolve()
    fmt = getattr(args, "format", "text")
    try:
        cfg = load(root)
    except (ConfigError, ContentError, ValueError) as e:
        if fmt == "text":
            raise
        rep = doctor.Report()
        rep.fail(str(e), rule_id="config/error", path=CONFIG_PATH)
        print(doctor.format_json(rep) if fmt == "json" else doctor.format_sarif(rep))
        return 1
    rep = doctor.run(root, cfg)
    if fmt == "json":
        print(doctor.format_json(rep))
    elif fmt == "sarif":
        print(doctor.format_sarif(rep))
    else:
        for level, msg in rep.items:
            print(f"  {level:<4} {msg}")
    if rep.has("fail") or (args.strict and rep.has("warn")):
        return 1
    return 0


def _toggle(args, enable: bool) -> int:
    root = Path(args.dir).resolve()
    cfg = load(root)
    names = _parse_list(",".join(args.harnesses), HARNESSES, "harness") or []
    current = list(cfg.harnesses)
    for n in names:
        if enable and n not in current:
            current.append(n)
        if not enable and n in current:
            current.remove(n)
    path = root / CONFIG_PATH
    writer.write_text(path, set_harnesses(path.read_text(encoding="utf-8"), current))
    print(f"harnesses: {', '.join(current) or 'none'}")
    return do_sync(root)


def cmd_list(_args) -> int:
    print("Harnesses (enable with `ctxplate enable <name>`):")
    for k, v in HARNESSES.items():
        print(f"  {k:<9} {v}")
    print("  (any other AGENTS.md-aware tool works without an entry)")
    print("\nPresets (`--preset`):")
    for k, v in PRESETS.items():
        print(f"  {k:<9} {v['title']}")
    print("\nModules (`--with` / `--without`):")
    for k, v in MODULES.items():
        print(f"  {k:<13} {v}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="ctxplate",
        description="ContextPlate: boilerplate for agent context. Declare it once; render it for every harness.",
    )
    ap.add_argument("--version", action="version", version=f"ctxplate (ContextPlate) {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="create a new project")
    p.add_argument("dir", nargs="?", default=".")
    p.add_argument("--name")
    p.add_argument("--description")
    p.add_argument("--preset", choices=list(PRESETS))
    p.add_argument("--harness", help="comma list, 'all', or 'none' (default: tools found on PATH)")
    p.add_argument("--with", dest="with_modules", help=f"enable modules: {', '.join(MODULES)}")
    p.add_argument("--without", dest="without_modules", help="disable modules")
    p.add_argument("--no-git", action="store_true")
    p.add_argument("--force", action="store_true", help="allow a non-empty directory")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("adopt", help="organize an existing repository (dry run unless --apply)")
    p.add_argument("dir", nargs="?", default=".")
    p.add_argument("--harness", help="comma list or 'all' (default: detected from existing files)")
    p.add_argument("--preset", choices=list(PRESETS))
    p.add_argument(
        "--minimal",
        action="store_true",
        help="only import what exists; add no starter docs, roles, or skills",
    )
    p.add_argument("--apply", action="store_true")
    p.set_defaults(func=cmd_adopt)

    p = sub.add_parser("sync", help="regenerate harness files from .agents/")
    p.add_argument("-C", dest="dir", default=".")
    p.add_argument(
        "--check", action="store_true", help="exit 1 if anything is out of date (for CI)"
    )
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--force", action="store_true", help="overwrite generated files you edited")
    p.add_argument("-v", "--verbose", action="store_true")
    p.set_defaults(func=cmd_sync)

    p = sub.add_parser("doctor", help="check context budget, placeholders, portability, drift")
    p.add_argument("-C", dest="dir", default=".")
    p.add_argument("--strict", action="store_true", help="treat warnings as failures")
    p.add_argument(
        "--format",
        choices=("text", "json", "sarif"),
        default="text",
        help="output format (text, json, or sarif for CI policy gates)",
    )
    p.set_defaults(func=cmd_doctor)

    for name, enable in (("enable", True), ("disable", False)):
        p = sub.add_parser(name, help=f"{name} harnesses and sync")
        p.add_argument("harnesses", nargs="+")
        p.add_argument("-C", dest="dir", default=".")
        p.set_defaults(func=lambda a, e=enable: _toggle(a, e))

    p = sub.add_parser("list", help="show harnesses, presets, and modules")
    p.set_defaults(func=cmd_list)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ConfigError, ContentError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
