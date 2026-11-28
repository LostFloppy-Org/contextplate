"""`ctxplate adopt`: organize an existing repository.

Imports whatever agent configuration already exists (CLAUDE.md, .cursorrules,
.claude/rules, .cursor/rules, .github/instructions, skills, subagents, MCP
servers) into the neutral layout, backs up originals that would otherwise be
duplicated, and fills in only what is missing. Dry run by default.
"""

from __future__ import annotations

import json
import re
import shutil
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import CONFIG_PATH, frontmatter
from .config import DEFAULT_MODULES, Config
from .model import SKILL_NAME_RE
from .presets import commands_for, detect
from .scaffold import canonical_files

INSTRUCTION_SOURCES = [
    ("CLAUDE.md", "claude"),
    (".claude/CLAUDE.md", "claude"),
    (".github/copilot-instructions.md", "copilot"),
    ("GEMINI.md", "gemini"),
    (".cursorrules", "cursor"),
    (".windsurfrules", None),
]

HARNESS_SIGNALS = {
    "claude": ["CLAUDE.md", ".claude"],
    "codex": [".codex"],
    "copilot": [
        ".github/copilot-instructions.md",
        ".github/instructions",
        ".github/agents",
        ".github/skills",
    ],
    "cursor": [".cursor", ".cursorrules"],
    "gemini": ["GEMINI.md", ".gemini"],
    "aider": [".aider.conf.yml"],
}

CLAUDE_TOOLS = {
    "Read": "read",
    "NotebookRead": "read",
    "Grep": "search",
    "Glob": "search",
    "LS": "search",
    "WebSearch": "web",
    "WebFetch": "web",
    "Bash": "shell",
    "PowerShell": "shell",
    "Edit": "edit",
    "Write": "edit",
    "MultiEdit": "edit",
    "NotebookEdit": "edit",
}
COPILOT_TOOLS = {
    "read": "read",
    "search": "search",
    "web": "web",
    "execute": "shell",
    "shell": "shell",
    "edit": "edit",
}
MODEL_TIERS = {"haiku": "fast", "opus": "strong", "fast": "fast", "inherit": "inherit"}


@dataclass
class Plan:
    preset: str
    harnesses: list[str]
    commands: dict[str, str]
    modules: dict[str, bool]
    mcp: dict[str, dict] = field(default_factory=dict)
    writes: dict[str, str] = field(default_factory=dict)  # canonical files to create
    moves: list[tuple[str, str]] = field(default_factory=list)  # (original, backup)
    notes: list[str] = field(default_factory=list)
    keep_formatter: bool = True


def backup_path(src: str) -> str:
    flat = src.replace("\\", "/").lstrip("./").replace("/", "__")
    return f".agents/imported/{flat}.bak"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


def _split(text: str) -> tuple[dict, str]:
    try:
        meta, body = frontmatter.split(text)
    except frontmatter.FrontmatterError:
        return {}, text
    return meta or {}, body


def _paths(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [p.strip() for p in value.split(",") if p.strip()]
    return [str(p) for p in value]


def _rule_text(description: str, paths: list[str], body: str) -> str:
    meta = {"description": description}
    if paths:
        meta["paths"] = paths
    return frontmatter.compose(meta, body)


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "imported"


def detect_harnesses(root: Path) -> list[str]:
    return [
        h for h, signals in HARNESS_SIGNALS.items() if any((root / s).exists() for s in signals)
    ]


def plan(
    root: Path,
    *,
    harnesses: list[str] | None = None,
    preset: str | None = None,
    name: str | None = None,
    minimal: bool = False,
) -> Plan:
    if (root / CONFIG_PATH).exists():
        raise ValueError(
            f"{CONFIG_PATH} already exists. This repo is already adopted; run `ctxplate sync`."
        )
    preset = preset or detect(root)
    detected = detect_harnesses(root)
    chosen = (
        harnesses
        if harnesses is not None
        else (detected or ["claude", "codex", "copilot", "cursor", "gemini"])
    )
    modules = dict(DEFAULT_MODULES)
    commands = commands_for(preset, root)
    commands["check"] = ""
    if minimal:
        modules.update({"docs": False, "work": False, "ai_app": False})
    p = Plan(preset=preset, harnesses=chosen, commands=commands, modules=modules)
    if not detected and harnesses is None:
        p.notes.append(
            "No agent tool config found; enabling claude, codex, copilot, cursor, gemini. Edit `harnesses` to trim."
        )

    if (root / "scripts" / "check.sh").exists():
        modules["check_script"] = False
        commands["check"] = "./scripts/check.sh"
        p.notes.append("Kept your existing scripts/check.sh and set it as the check command.")

    ai_dirs = [d for d in ("prompts", "evals") if (root / d).is_dir()]
    if ai_dirs and not minimal:
        modules["ai_app"] = True
        p.notes.append(
            f"Found {' and '.join(d + '/' for d in ai_dirs)}; turned on the ai_app module."
        )

    settings = root / ".claude" / "settings.json"
    if settings.is_file():
        try:
            if json.loads(_read(settings)).get("hooks", {}).get("PostToolUse"):
                p.keep_formatter = False
                p.notes.append(
                    "Your Claude settings already run a PostToolUse hook, so ContextPlate's format hook is off ([format] is empty)."
                )
        except ValueError:
            pass

    _plan_instructions(root, p)
    imported_rules = _plan_rules(root, p)
    _plan_skills(root, p)
    _plan_commands(root, p)
    imported_agents = _plan_agents(root, p)
    _plan_mcp(root, p)
    if (root / ".claude" / "workflows").is_dir():
        p.notes.append(".claude/workflows/ is Claude-only and was left as is.")

    cfg = Config(
        harnesses=chosen,
        name=name or root.resolve().name,
        description="",
        preset=preset,
        modules=modules,
        commands=commands,
    )
    for path, content in canonical_files(cfg).items():
        if (root / path).exists() or path in p.writes:
            continue
        if minimal and path != "AGENTS.md":
            continue
        if path.startswith(".agents/rules/") and imported_rules:
            continue
        if path.startswith(".agents/agents/") and Path(path).stem in imported_agents:
            continue
        p.writes[path] = content
    dir_harness = {
        ".claude/": "claude",
        ".cursor/": "cursor",
        ".github/": "copilot",
        ".gemini/": "gemini",
        ".codex/": "codex",
    }
    for src, _ in p.moves:
        for prefix, h in dir_harness.items():
            if src.startswith(prefix) and h not in chosen:
                p.notes.append(
                    f"{src} moves into .agents/ but `{h}` is not enabled, so it will not be regenerated."
                )
                break
    return p


def _plan_instructions(root: Path, p: Plan) -> None:
    if (root / "AGENTS.md").exists():
        others = [src for src, _ in INSTRUCTION_SOURCES if (root / src).exists()]
        if others:
            p.notes.append(
                "Kept AGENTS.md as the main instructions. Also found "
                + ", ".join(others)
                + "; merge anything still useful into AGENTS.md, then delete the duplicates."
            )
        return
    primary = next((src for src, _ in INSTRUCTION_SOURCES if (root / src).is_file()), None)
    if primary is None:
        return  # scaffold will create AGENTS.md
    text = _read(root / primary)
    p.writes["AGENTS.md"] = text if text.endswith("\n") else text + "\n"
    p.moves.append((primary, backup_path(primary)))
    p.notes.append(
        f"AGENTS.md created from {primary} (original backed up to {backup_path(primary)})."
    )
    if re.search(r"(?m)^@\S+", text):
        p.notes.append(
            "The imported instructions use @imports; only Claude Code and Copilot expand them. Inline anything other tools need."
        )
    rest = [src for src, _ in INSTRUCTION_SOURCES if src != primary and (root / src).is_file()]
    if rest:
        p.notes.append(
            "Also found "
            + ", ".join(rest)
            + "; merge anything still useful into AGENTS.md, then delete them."
        )


def _add_rule(
    p: Plan, root: Path, name: str, content: str, origin: str, seen: dict[str, str]
) -> None:
    body = _split(content)[1].strip()
    if name in seen:
        if seen[name] == body:
            return
        name = f"{name}-{origin}"
    seen[name] = body
    target = f".agents/rules/{name}.md"
    if (root / target).exists() or target in p.writes:
        return
    p.writes[target] = content


def _plan_rules(root: Path, p: Plan) -> bool:
    seen: dict[str, str] = {}
    found = False
    base = root / ".claude" / "rules"
    if base.is_dir():
        for f in sorted(base.rglob("*.md")):
            meta, body = _split(_read(f))
            name = _slug(f.relative_to(base).with_suffix("").as_posix())
            desc = str(meta.get("description") or name)
            _add_rule(
                p, root, name, _rule_text(desc, _paths(meta.get("paths")), body), "claude", seen
            )
            p.moves.append(
                (f.relative_to(root).as_posix(), backup_path(f.relative_to(root).as_posix()))
            )
            found = True
    base = root / ".cursor" / "rules"
    if base.is_dir():
        for f in sorted(list(base.rglob("*.mdc")) + list(base.rglob("*.md"))):
            meta, body = _split(_read(f))
            rel = f.relative_to(root).as_posix()
            name = _slug(f.relative_to(base).with_suffix("").as_posix())
            desc = str(meta.get("description") or name)
            globs = _paths(meta.get("globs"))
            always = meta.get("alwaysApply") is True or f.suffix == ".md" and not meta
            if not always and not globs:
                # "Apply intelligently" rules load by description: that is a skill.
                skill = _slug(name)
                if SKILL_NAME_RE.match(skill) and not (root / ".agents/skills" / skill).exists():
                    p.writes[f".agents/skills/{skill}/SKILL.md"] = frontmatter.compose(
                        {"name": skill, "description": desc}, body
                    )
                    p.notes.append(f"{rel} loads by description, so it became the skill `{skill}`.")
            else:
                _add_rule(
                    p, root, name, _rule_text(desc, [] if always else globs, body), "cursor", seen
                )
            p.moves.append((rel, backup_path(rel)))
            found = True
    base = root / ".github" / "instructions"
    if base.is_dir():
        for f in sorted(base.rglob("*.instructions.md")):
            meta, body = _split(_read(f))
            rel = f.relative_to(root).as_posix()
            name = _slug(f.name[: -len(".instructions.md")])
            apply_to = _paths(meta.get("applyTo"))
            paths = [] if apply_to in (["**"], ["**/*"]) else apply_to
            desc = str(meta.get("description") or name)
            _add_rule(p, root, name, _rule_text(desc, paths, body), "copilot", seen)
            p.moves.append((rel, backup_path(rel)))
            found = True
    return found


def _plan_commands(root: Path, p: Plan) -> None:
    """Claude custom commands (.claude/commands/*.md) become manual skills."""
    base = root / ".claude" / "commands"
    if not base.is_dir():
        return
    claude_syntax = False
    for f in sorted(base.rglob("*.md")):
        rel = f.relative_to(root).as_posix()
        name = _slug(f.relative_to(base).with_suffix("").as_posix())
        target = f".agents/skills/{name}/SKILL.md"
        meta, body = _split(_read(f))
        if not ((root / target).exists() or target in p.writes):
            first = next((ln.strip("# ").strip() for ln in body.splitlines() if ln.strip()), name)
            out: dict = {"name": name, "description": str(meta.get("description") or first)[:1024]}
            if "allowed-tools" in meta:
                out["allowed-tools"] = meta["allowed-tools"]
            md: dict = {"invocation": "manual"}
            if "argument-hint" in meta:
                md["argument-hint"] = str(meta["argument-hint"])
            for k, v in meta.items():
                if k not in ("description", "allowed-tools", "argument-hint"):
                    md[f"claude-{k}"] = v if isinstance(v, str) else json.dumps(v)
            out["metadata"] = md
            p.writes[target] = frontmatter.compose(out, body)
            claude_syntax = claude_syntax or bool(re.search(r"\$ARGUMENTS|\$\d|!`", body))
        p.moves.append((rel, backup_path(rel)))
    p.notes.append("Claude commands in .claude/commands/ became manual skills in .agents/skills/.")
    if claude_syntax:
        p.notes.append(
            "Some imported commands use Claude-only syntax ($ARGUMENTS, !`cmd`); other tools will read it as plain text."
        )


def _plan_skills(root: Path, p: Plan) -> None:
    for src in (".claude/skills", ".cursor/skills", ".github/skills"):
        base = root / src
        if not base.is_dir():
            continue
        for d in sorted(x for x in base.iterdir() if x.is_dir() and (x / "SKILL.md").exists()):
            target = f".agents/skills/{d.name}"
            exists = (root / target).exists() or any(k.startswith(target + "/") for k in p.writes)
            for f in sorted(x for x in d.rglob("*") if x.is_file()):
                rel = f.relative_to(root).as_posix()
                if not exists:
                    try:
                        text = _read(f)
                    except OSError:
                        continue
                    if f.name == "SKILL.md":
                        text = _neutral_skill(text)
                    p.writes[f"{target}/{f.relative_to(d).as_posix()}"] = text
                p.moves.append((rel, backup_path(rel)))
            if exists:
                p.notes.append(
                    f"Skill `{d.name}` already exists in .agents/skills; backed up the copy from {src}."
                )


def _neutral_skill(text: str) -> str:
    meta, body = _split(text)
    if not meta:
        return text
    out = {
        k: meta[k]
        for k in ("name", "description", "license", "compatibility", "allowed-tools")
        if k in meta
    }
    md = dict(meta.get("metadata") or {})
    if meta.get("disable-model-invocation") is True:
        md["invocation"] = "manual"
    if "argument-hint" in meta:
        md["argument-hint"] = str(meta["argument-hint"])
    for k, v in meta.items():
        if k not in out and k not in ("metadata", "disable-model-invocation", "argument-hint"):
            md[f"claude-{k}"] = v if isinstance(v, str) else json.dumps(v)
    if md:
        out["metadata"] = md
    return frontmatter.compose(out, body)


def _agent_doc(name: str, description: str, tools, model: str, overrides: dict, body: str) -> str:
    meta: dict = {"name": name, "description": description}
    if tools is not None:
        meta["tools"] = tools
    meta["model"] = model
    meta.update(overrides)
    return frontmatter.compose(meta, body)


def _plan_agents(root: Path, p: Plan) -> set[str]:
    names: set[str] = set()

    def add(name: str, doc: str, rel: str) -> None:
        p.moves.append((rel, backup_path(rel)))
        if name in names or (root / ".agents/agents" / f"{name}.md").exists():
            return
        names.add(name)
        p.writes[f".agents/agents/{name}.md"] = doc

    for f in (
        sorted((root / ".claude/agents").glob("*.md")) if (root / ".claude/agents").is_dir() else []
    ):
        meta, body = _split(_read(f))
        name = _slug(str(meta.get("name") or f.stem))
        tools = None
        claude_tools = _paths(meta.get("tools")) if meta.get("tools") else []
        if claude_tools:
            mapped = []
            for t in claude_tools:
                n = CLAUDE_TOOLS.get(t)
                if n and n not in mapped:
                    mapped.append(n)
            tools = mapped
        overrides = {
            f"claude.{k}": v
            for k, v in meta.items()
            if k not in ("name", "description", "tools", "model")
            and isinstance(v, (str, bool, int))
        }
        if any(t not in CLAUDE_TOOLS for t in claude_tools):
            # Keep Claude's exact list (e.g. TodoWrite, MCP tools); other tools get the neutral subset.
            overrides["claude.tools"] = ", ".join(claude_tools)
        model = str(meta.get("model") or "inherit")
        tier = MODEL_TIERS.get(model)
        if tier is None:
            overrides["claude.model"] = model
            tier = "inherit"
        add(
            name,
            _agent_doc(name, str(meta.get("description", "")), tools, tier, overrides, body),
            f.relative_to(root).as_posix(),
        )

    for src, ext in (
        (".cursor/agents", "*.md"),
        (".github/agents", "*.md"),
        (".gemini/agents", "*.md"),
    ):
        base = root / src
        if not base.is_dir():
            continue
        harness = src.split("/")[1].lstrip(".")
        harness = {"github": "copilot"}.get(harness, harness)
        for f in sorted(base.glob(ext)):
            meta, body = _split(_read(f))
            stem = f.name.removesuffix(".agent.md").removesuffix(".md")
            name = _slug(str(meta.get("name") or stem))
            tools = None
            if harness == "copilot" and meta.get("tools"):
                tools = sorted(
                    {
                        COPILOT_TOOLS[t.lower()]
                        for t in _paths(meta["tools"])
                        if t.lower() in COPILOT_TOOLS
                    }
                )
            if harness == "cursor" and meta.get("readonly") is True:
                tools = ["read", "search"]
            overrides = {}
            if meta.get("model") and str(meta["model"]) not in ("inherit",):
                overrides[f"{harness}.model"] = str(meta["model"])
            for k, v in meta.items():
                if k not in ("name", "description", "tools", "model", "readonly") and isinstance(
                    v, (str, bool, int)
                ):
                    overrides[f"{harness}.{k}"] = v
            add(
                name,
                _agent_doc(
                    name, str(meta.get("description", "")), tools, "inherit", overrides, body
                ),
                f.relative_to(root).as_posix(),
            )

    base = root / ".codex/agents"
    if base.is_dir():
        for f in sorted(base.glob("*.toml")):
            try:
                data = tomllib.loads(_read(f))
            except tomllib.TOMLDecodeError:
                p.notes.append(
                    f"Could not parse {f.relative_to(root).as_posix()}; left it in place."
                )
                continue
            name = _slug(str(data.get("name") or f.stem))
            tools = ["read", "search"] if data.get("sandbox_mode") == "read-only" else None
            overrides = {
                f"codex.{k}": v
                for k, v in data.items()
                if k not in ("name", "description", "developer_instructions", "sandbox_mode")
                and isinstance(v, (str, bool, int))
            }
            add(
                name,
                _agent_doc(
                    name,
                    str(data.get("description", "")),
                    tools,
                    "inherit",
                    overrides,
                    str(data.get("developer_instructions", "")),
                ),
                f.relative_to(root).as_posix(),
            )
    return names


def _neutral_server(s: dict) -> dict | None:
    if "command" in s:
        out = {"command": s["command"]}
        if s.get("args"):
            out["args"] = [re.sub(r"\$\{env:(\w+)\}", r"${\1}", str(a)) for a in s["args"]]
        if s.get("env"):
            out["env"] = {
                k: re.sub(r"\$\{env:(\w+)\}", r"${\1}", str(v)) for k, v in s["env"].items()
            }
        return out
    url = s.get("url") or s.get("httpUrl") or s.get("serverUrl")
    if not url:
        return None
    out = {"url": re.sub(r"\$\{env:(\w+)\}", r"${\1}", str(url))}
    if s.get("headers"):
        out["headers"] = {
            k: re.sub(r"\$\{env:(\w+)\}", r"${\1}", str(v)) for k, v in s["headers"].items()
        }
    return out


def _plan_mcp(root: Path, p: Plan) -> None:
    sources = []
    for rel, key in (
        (".mcp.json", "mcpServers"),
        (".cursor/mcp.json", "mcpServers"),
        (".gemini/settings.json", "mcpServers"),
        (".vscode/mcp.json", "servers"),
    ):
        f = root / rel
        if f.is_file():
            try:
                sources.append((rel, json.loads(_read(f)).get(key, {})))
            except ValueError:
                p.notes.append(f"{rel} is not valid JSON; skipped its MCP servers.")
    f = root / ".codex/config.toml"
    if f.is_file():
        try:
            sources.append((".codex/config.toml", tomllib.loads(_read(f)).get("mcp_servers", {})))
        except tomllib.TOMLDecodeError:
            p.notes.append(".codex/config.toml is not valid TOML; skipped its MCP servers.")
    for _rel, servers in sources:
        for name, s in servers.items():
            if name in p.mcp or not isinstance(s, dict):
                continue
            neutral = _neutral_server(s)
            if neutral:
                p.mcp[name] = neutral
    if p.mcp:
        p.notes.append(f"Imported MCP servers into the config: {', '.join(p.mcp)}.")


def apply(root: Path, p: Plan) -> None:
    for src, dest in p.moves:
        s, d = root / src, root / dest
        if not s.exists():
            continue
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(s), str(d))
        parent = s.parent
        while parent != root and parent.exists() and not any(parent.iterdir()):
            parent.rmdir()
            parent = parent.parent
    for path, content in p.writes.items():
        target = root / path
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
