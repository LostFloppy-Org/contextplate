# Adopting an existing repository

```bash
ctxplate adopt              # dry run: prints every move and create
ctxplate adopt --apply      # do it
ctxplate adopt --minimal    # import only; add no starter docs, roles, or skills
git diff                     # review
```

## What gets imported

| Found | Becomes | Original |
|---|---|---|
| `CLAUDE.md`, `.claude/CLAUDE.md`, `.github/copilot-instructions.md`, `GEMINI.md`, `.cursorrules`, `.windsurfrules` (first one found, when there is no `AGENTS.md`) | `AGENTS.md` | moved to `.agents/imported/*.bak` |
| Other instruction files | left in place, with a note to merge them | kept |
| `.claude/rules/**/*.md` | `.agents/rules/` (`paths` kept) | backed up, regenerated |
| `.cursor/rules/**/*.mdc` with `globs` or `alwaysApply` | `.agents/rules/` | backed up, regenerated |
| `.cursor/rules/*.mdc` with only a description ("apply intelligently") | a skill in `.agents/skills/` | backed up |
| `.github/instructions/*.instructions.md` | `.agents/rules/` (`applyTo` becomes `paths`) | backed up, regenerated |
| `.claude/skills/`, `.cursor/skills/`, `.github/skills/` | `.agents/skills/` (Claude-only keys move under `metadata`) | backed up, regenerated |
| `.claude/commands/*.md` | manual skills in `.agents/skills/` | backed up |
| `.claude/agents/`, `.cursor/agents/`, `.github/agents/`, `.gemini/agents/`, `.codex/agents/*.toml` | `.agents/agents/` (neutral tools; tool-specific keys kept as `<harness>.<key>`) | backed up, regenerated |
| MCP servers in `.mcp.json`, `.cursor/mcp.json`, `.gemini/settings.json`, `.vscode/mcp.json`, `.codex/config.toml` | `[mcp.servers]` in the config | files kept and merged |
| `.claude/settings.json` | kept; ContextPlate merges its keys | kept |
| `scripts/check.sh` | kept and used as the check command | kept |

Harnesses are enabled based on what was found (override with `--harness`). The preset is detected from `pyproject.toml`, `package.json`, `go.mod`, `Cargo.toml`, or Gradle/Maven files.

## Fidelity notes

- Claude subagents that use Claude-only tools (`TodoWrite`, MCP tools, and so on) keep their exact tool list for Claude through a `claude.tools` override. Other harnesses get the neutral subset.
- Harness-specific model names become overrides (`claude.model: sonnet`) and are never copied to other tools.
- If your Claude settings already run a PostToolUse hook, ContextPlate does not add its formatter.
- `@imports` inside an imported `CLAUDE.md` are only expanded by Claude Code and Copilot. Inline anything other tools need.

## After adopting

1. Review `git diff`.
2. Merge anything still useful from `.agents/imported/` into `AGENTS.md` or `.agents/`, then delete `.agents/imported/`.
3. Run `ctxplate doctor`. An inherited `CLAUDE.md` is often over the context budget; move detail into scoped rules or skills.
