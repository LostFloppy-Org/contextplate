# Changelog

All notable changes are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project uses [Semantic Versioning](https://semver.org/).

Release process: set the date on the version heading below, then tag (see CONTRIBUTING.md). The release workflow refuses a tag whose version has no dated entry here.

## [Unreleased]

### Fixed
- Set `pythonpath = ["src"]` in `pyproject.toml` so `pytest` and `./scripts/check.sh` run cleanly without an editable install.
- Updated `README.md` pre-commit snippet to `v0.1.1`, removed pre-release install comment, and updated repository URLs to `LostFloppy-Org/contextplate`.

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

[Unreleased]: https://github.com/LostFloppy-Org/contextplate/compare/v0.1.1...HEAD
[0.1.1]: https://github.com/LostFloppy-Org/contextplate/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/LostFloppy-Org/contextplate/releases/tag/v0.1.0
