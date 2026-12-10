"""`ctxplate doctor`: health checks for agent context."""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from . import CONFIG_PATH, __version__, writer
from .adapters import build_context, build_outputs
from .config import Config
from .model import PORTABLE_SKILL_KEYS, SKILL_NAME_RE

PLACEHOLDER = re.compile(r"<(?:Add|One sentence|Delete|[A-Z][a-z]+ [a-z])[^>\n]{2,}>")

SECRET_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = [
    ("fail", "AWS access key ID", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("fail", "GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("fail", "private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "warn",
        "hardcoded Bearer token",
        re.compile(
            r"Bearer\s+(?!\$\{)(?!<)(?!(?:YOUR|EXAMPLE|PLACEHOLDER|REPLACE|DUMMY|TEST|FAKE|SAMPLE|TOKEN)[A-Z0-9_-]*\b)(?!x{4,}\b)[A-Za-z0-9._~+/=-]{16,}",
            re.I,
        ),
    ),
]

# Zero-width and bidirectional override characters frequently abused to hide prompt injections.
HIDDEN_UNICODE_RE = re.compile(r"[\u200b-\u200d\u202a-\u202e\u2066-\u2069\ufeff]")


@dataclass
class Finding:
    level: str  # ok | warn | fail
    message: str
    rule_id: str = "general"
    path: str = ""


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)

    @property
    def items(self) -> list[tuple[str, str]]:
        return [(f.level, f.message) for f in self.findings]

    def ok(self, msg: str, *, rule_id: str = "general", path: str = "") -> None:
        self.findings.append(Finding("ok", msg, rule_id=rule_id, path=path))

    def warn(self, msg: str, *, rule_id: str = "general", path: str = "") -> None:
        self.findings.append(Finding("warn", msg, rule_id=rule_id, path=path))

    def fail(self, msg: str, *, rule_id: str = "general", path: str = "") -> None:
        self.findings.append(Finding("fail", msg, rule_id=rule_id, path=path))

    def has(self, level: str) -> bool:
        return any(f.level == level for f in self.findings)


def format_json(rep: Report) -> str:
    payload = {
        "version": __version__,
        "status": "fail" if rep.has("fail") else ("warn" if rep.has("warn") else "ok"),
        "findings": [
            {
                "level": f.level,
                "rule_id": f.rule_id,
                "path": f.path,
                "message": f.message,
            }
            for f in rep.findings
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)


def format_sarif(rep: Report) -> str:
    level_map = {"fail": "error", "warn": "warning"}
    results = []
    rules: dict[str, dict] = {}
    for f in rep.findings:
        if f.level not in level_map:
            continue
        rules.setdefault(f.rule_id, {"id": f.rule_id, "shortDescription": {"text": f.rule_id}})
        uri = f.path or CONFIG_PATH
        entry: dict = {
            "ruleId": f.rule_id,
            "level": level_map[f.level],
            "message": {"text": f.message},
            "locations": [{"physicalLocation": {"artifactLocation": {"uri": uri}}}],
        }
        results.append(entry)
    sarif = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "ctxplate",
                        "version": __version__,
                        "rules": list(rules.values()),
                    }
                },
                "results": results,
            }
        ],
    }
    return json.dumps(sarif, indent=2, ensure_ascii=False)


def _scan_file_security(p: Path, display_name: str, sarif_path: str, rep: Report) -> None:
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return
    for level, label, rx in SECRET_PATTERNS:
        if rx.search(text):
            msg = f"{display_name}: possible {label} detected; use environment variable references instead"
            if level == "fail":
                rep.fail(msg, rule_id="security/secret", path=sarif_path)
            else:
                rep.warn(msg, rule_id="security/secret", path=sarif_path)
    # Allow a single leading BOM at byte 0, flag any hidden/bidi control characters elsewhere.
    scan_text = text[1:] if text.startswith("\ufeff") else text
    if HIDDEN_UNICODE_RE.search(scan_text):
        rep.fail(
            f"{display_name}: hidden or bidirectional Unicode control characters detected",
            rule_id="security/hidden-unicode",
            path=sarif_path,
        )


def _scan_security(root: Path, cfg: Config, rep: Report) -> None:
    seen: set[Path] = set()
    for rel in ("AGENTS.md", CONFIG_PATH):
        p = root / rel
        if p.is_file():
            seen.add(p.resolve())
            _scan_file_security(p, rel, rel, rep)
    for sub in ("rules", "skills", "agents"):
        base = root / ".agents" / sub
        if base.is_dir():
            for p in sorted(x for x in base.rglob("*.md") if x.is_file()):
                rp = p.resolve()
                if rp in seen:
                    continue
                seen.add(rp)
                rel = p.relative_to(root).as_posix()
                _scan_file_security(p, rel, rel, rep)
    # Also scan inherited pack configs and content files.
    for pack in cfg.pack_roots:
        for cfg_rel in (CONFIG_PATH, "contextplate.toml"):
            p = pack / cfg_rel
            if p.is_file() and p.resolve() not in seen:
                seen.add(p.resolve())
                _scan_file_security(p, f"{pack.name}/{cfg_rel}", CONFIG_PATH, rep)
                break
        for sub in ("rules", "skills", "agents"):
            for base in (pack / ".agents" / sub, pack / sub):
                if base.is_dir():
                    for p in sorted(x for x in base.rglob("*.md") if x.is_file()):
                        rp = p.resolve()
                        if rp in seen:
                            continue
                        seen.add(rp)
                        rel = p.relative_to(pack).as_posix()
                        _scan_file_security(p, f"{pack.name}/{rel}", CONFIG_PATH, rep)
                    break


def estimate_tokens(text: str) -> int:
    return (len(text) + 3) // 4


def always_on_text(root: Path, cfg: Config, rules) -> str:
    parts = []
    agents = root / "AGENTS.md"
    if agents.exists():
        parts.append(agents.read_text(encoding="utf-8"))
    claude = root / "CLAUDE.md"
    if "claude" in cfg.harnesses and claude.exists():
        text = claude.read_text(encoding="utf-8")
        parts.append("\n".join(line for line in text.splitlines() if not line.startswith("@")))
    parts.extend(r.body for r in rules if r.always)
    return re.sub(r"<!--.*?-->", "", "\n".join(parts), flags=re.S)


def run(root: Path, cfg: Config) -> Report:
    rep = Report()
    for w in cfg.warnings:
        rep.warn(f"config: {w}", rule_id="config/warning", path=CONFIG_PATH)

    if not (root / "AGENTS.md").exists():
        rep.fail(
            "AGENTS.md is missing. Run `ctxplate sync` or create it.",
            rule_id="context/missing-agents-md",
            path="AGENTS.md",
        )

    try:
        ctx = build_context(root, cfg)
    except ValueError as e:
        rep.fail(str(e), rule_id="content/invalid")
        return rep

    # drift
    try:
        result = writer.sync(root, build_outputs(ctx), dry_run=True)
    except ValueError as e:
        rep.fail(f"cannot render outputs: {e}", rule_id="sync/render-error")
        result = None
    if result is not None:
        pending = [a for a in result.actions if a.kind in ("create", "update", "delete")]
        conflicts = [a for a in result.actions if a.kind == "conflict"]
        if pending:
            rep.warn(
                f"{len(pending)} generated file(s) out of date. Run `ctxplate sync`.",
                rule_id="sync/drift",
                path=pending[0].path,
            )
        if conflicts:
            rep.warn(
                "edited generated files: "
                + ", ".join(a.path for a in conflicts)
                + ". Move the change into .agents/, then `ctxplate sync --force`.",
                rule_id="sync/conflict",
                path=conflicts[0].path,
            )
        if not pending and not conflicts:
            rep.ok("generated files are in sync", rule_id="sync/clean")
    for w in ctx.warnings:
        rep.warn(w, rule_id="adapter/warning")

    # budget
    tokens = estimate_tokens(always_on_text(root, cfg, ctx.rules))
    if tokens > cfg.budget_tokens:
        rep.warn(
            f"always-loaded context is about {tokens} tokens (budget {cfg.budget_tokens}). Move detail into rules, skills, or docs.",
            rule_id="context/budget",
            path="AGENTS.md",
        )
    else:
        rep.ok(
            f"always-loaded context is about {tokens} tokens (budget {cfg.budget_tokens})",
            rule_id="context/budget",
            path="AGENTS.md",
        )

    # placeholders
    for rel in ("AGENTS.md", "docs/architecture.md", "docs/glossary.md"):
        p = root / rel
        if p.exists():
            hits = PLACEHOLDER.findall(p.read_text(encoding="utf-8"))
            if hits:
                rep.warn(
                    f"{rel} has {len(hits)} unfilled placeholder(s), e.g. {hits[0][:60]}",
                    rule_id="context/placeholder",
                    path=rel,
                )

    # security hygiene (secrets & hidden/bidi Unicode)
    _scan_security(root, cfg, rep)

    # skills
    for s in ctx.skills:
        where = s.source or f".agents/skills/{s.dir.name}"
        if not SKILL_NAME_RE.match(s.name) or len(s.name) > 64:
            rep.fail(
                f"{where}: skill name `{s.name}` must be lowercase letters, digits, and hyphens (max 64)",
                rule_id="skill/name",
                path=f"{where}/SKILL.md",
            )
        if s.name != s.dir.name:
            rep.warn(
                f"{where}: name `{s.name}` differs from its folder name; some tools require them to match",
                rule_id="skill/folder-mismatch",
                path=f"{where}/SKILL.md",
            )
        if not s.description:
            rep.fail(
                f"{where}: missing description (agents use it to decide when to load the skill)",
                rule_id="skill/description",
                path=f"{where}/SKILL.md",
            )
        elif len(s.description) > 1024:
            rep.warn(
                f"{where}: description is over 1024 characters",
                rule_id="skill/description-length",
                path=f"{where}/SKILL.md",
            )
        extra = sorted(set(s.meta) - PORTABLE_SKILL_KEYS)
        if extra:
            rep.warn(
                f"{where}: non-portable frontmatter {extra}; put tool-specific hints under `metadata`",
                rule_id="skill/portability",
                path=f"{where}/SKILL.md",
            )

    for a in ctx.agents:
        if not a.description:
            rep.fail(f"{a.source}: missing description", rule_id="agent/description", path=a.source)
        if a.model not in ("inherit", "fast", "strong"):
            rep.warn(
                f"{a.source}: model `{a.model}` is not a neutral tier; use fast, strong, or inherit, or set `<harness>.model`",
                rule_id="agent/model",
                path=a.source,
            )

    for r in ctx.rules:
        if r.always:
            rep.warn(
                f"{r.source}: has no `paths`, so it loads every session; consider moving it into AGENTS.md or scoping it",
                rule_id="rule/unscoped",
                path=r.source,
            )

    if (
        cfg.module("hooks")
        and any(h in cfg.harnesses for h in ("claude", "cursor", "copilot"))
        and not shutil.which(cfg.python)
    ):
        rep.warn(
            f"hook interpreter `{cfg.python}` not found on PATH; set [hooks].python",
            rule_id="hooks/interpreter",
            path=CONFIG_PATH,
        )

    if not rep.has("warn") and not rep.has("fail"):
        rep.ok("no issues found", rule_id="doctor/clean")
    return rep
