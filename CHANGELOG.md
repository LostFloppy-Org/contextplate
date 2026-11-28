# Changelog

All notable changes are documented here. This project follows [Semantic Versioning](https://semver.org/).

## [0.1.0] - Unreleased

### Added
- `init`, `adopt`, `sync`, `doctor`, `enable`, `disable`, `list` commands.
- Adapters for Claude Code, OpenAI Codex, GitHub Copilot, Cursor, Gemini CLI, and Aider; any `AGENTS.md`-aware tool works without one.
- Neutral source formats: scoped rules (`paths`), Agent Skills with `metadata` hints, roles with neutral tools and model tiers, one MCP server definition for every harness.
- Ownership tracking (`.agents/contextplate.lock.json`), managed blocks, and JSON merging so user edits are never overwritten.
- Claude Code hooks: protected-path and generated-file guard, session snapshot, per-file formatter.
- Presets: generic, python, node, go, rust, jvm. Modules: docs, work, ai_app, hooks, check_script.
- `adopt` importers for CLAUDE.md, .cursorrules, Claude/Cursor/Copilot rules, skills, commands, subagents, and MCP configs, with backups.
- `doctor` checks for context budget, unfilled placeholders, skill portability, and drift.
