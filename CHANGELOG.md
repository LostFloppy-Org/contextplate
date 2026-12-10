# Changelog

All notable changes are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project uses [Semantic Versioning](https://semver.org/).

Release process: set the date on the version heading below, then tag (see CONTRIBUTING.md). The release workflow refuses a tag whose version has no dated entry here.

## [Unreleased]

## [0.2.0] - 2026-12-10

### Added
- Cross-harness hook enforcement: Cursor (`.cursor/hooks.json` with `beforeReadFile`, `preToolUse`, and `afterFileEdit`) and GitHub Copilot (`.github/hooks/contextplate.json` with `preToolUse`) now enforce `[protect]` (`no_read`, `no_edit`, generated files) and `[format]` (Cursor) using the shared stdlib hooks in `.agents/hooks/`.
- Inheritable org/team context packs via top-level `extends = ["path/to/pack"]` in `.agents/contextplate.toml`, layering `protect`, `commands`, `format`, `models`, `mcp`, rules, skills, and agents with repo-local overrides.
- Machine-readable `ctxplate doctor --format json|sarif` output for CI policy gates and code scanning.
- Security hygiene checks in `ctxplate doctor`: flags hardcoded secrets/tokens (`security/secret`) and hidden/bidirectional Unicode control characters (`security/hidden-unicode`) in canonical context files.

## [0.1.1] - 2026-11-29

### Fixed
- `adopt` turns on the `ai_app` module when the repo has `prompts/` or `evals/`, and adds its protect patterns (`data/raw/`, `evals/results/`).

## [0.1.0] - 2026-11-28

### Added
- `init`, `adopt`, `sync`, `doctor`, `enable`, `disable`, `list` commands (`ctxplate`, also installed as `contextplate`).
- Adapters for Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, and Aider; any `AGENTS.md`-aware tool works without one.
- Neutral source formats: scoped rules (`paths`), Agent Skills with `metadata` hints, roles with neutral tools and model tiers, one MCP server definition for every harness.
- Ownership tracking (`.agents/contextplate.lock.json`), managed blocks, and JSON merging so user edits are never overwritten.
- Claude Code hooks: protected-path and generated-file guard, session snapshot, per-file formatter.
- Presets: generic, python, node, go, rust, jvm. Modules: docs, work, ai_app, hooks, check_script.
- `adopt` importers for CLAUDE.md, .cursorrules, Claude/Cursor/Copilot rules, skills, commands, subagents, and MCP configs, with backups.
- `doctor` checks for context budget, unfilled placeholders, skill portability, and drift.
- pre-commit hooks for other repos: `ctxplate-sync-check` and `ctxplate-doctor`.
- MIT license. Files ContextPlate generates in your project carry no license or attribution requirement.

[Unreleased]: https://github.com/LostFloppy-Org/contextplate/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/LostFloppy-Org/contextplate/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/LostFloppy-Org/contextplate/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/LostFloppy-Org/contextplate/releases/tag/v0.1.0
