# Harness reference

What each adapter writes, and where the format comes from. Vendor formats change; if something here is out of date, please open an issue with a link to the current docs.

## Claude Code (`claude`)

| Output | Strategy | Source |
|---|---|---|
| `CLAUDE.md`: `@AGENTS.md` import plus notes | block (top) | [Memory](https://code.claude.com/docs/en/memory) |
| `.claude/rules/<name>.md` with `paths:` | owned | [Memory: path-specific rules](https://code.claude.com/docs/en/memory) |
| `.claude/skills/<name>/` | owned | [Skills](https://code.claude.com/docs/en/skills) |
| `.claude/agents/<name>.md` | owned | [Subagents](https://code.claude.com/docs/en/sub-agents) |
| `.claude/settings.json`: deny rules, check-command allow rule, hooks | json | [Settings](https://code.claude.com/docs/en/settings), [Hooks](https://code.claude.com/docs/en/hooks-guide) |
| `.mcp.json` | json | [MCP](https://code.claude.com/docs/en/mcp) |

Neutral tools map to `Read`; `Grep, Glob`; `WebSearch, WebFetch`; `Bash`; `Edit, Write`. Hook commands run `[hooks].python` on `.agents/hooks/*.py` via `$CLAUDE_PROJECT_DIR`.

## OpenAI Codex (`codex`)

| Output | Strategy | Source |
|---|---|---|
| reads `AGENTS.md` and `.agents/skills/` natively | none | [AGENTS.md](https://agents.md) |
| `.codex/agents/<name>.toml` (`name`, `description`, `developer_instructions`, optional `sandbox_mode`, `model`) | owned | [Subagents](https://developers.openai.com/codex/subagents) |
| `.codex/config.toml` `[mcp_servers.*]` | block | [MCP](https://developers.openai.com/codex/mcp) |

Codex loads project `.codex/config.toml` only for trusted projects. Codex has no path-scoped rule files; the `AGENTS.md` index points at `.agents/rules/`.

## GitHub Copilot (`copilot`)

| Output | Strategy | Source |
|---|---|---|
| reads `AGENTS.md` and `.agents/skills/` natively | none | [Custom instructions](https://code.visualstudio.com/docs/copilot/customization/custom-instructions) |
| `.github/instructions/<name>.instructions.md` with `applyTo` | owned | same |
| `.github/agents/<name>.agent.md` (tool aliases `read, search, web, execute, edit`) | owned | [Custom agents configuration](https://docs.github.com/en/copilot/reference/custom-agents-configuration) |
| `.github/hooks/contextplate.json` (`preToolUse` guard for `no_read`, `no_edit`, generated files) | owned | [Hooks configuration](https://docs.github.com/en/copilot/reference/hooks-configuration) |
| `.mcp.json` (shared with Claude Code) | json | |

## Cursor (`cursor`)

| Output | Strategy | Source |
|---|---|---|
| reads `AGENTS.md` and `.agents/skills/` natively | none | [Rules](https://cursor.com/docs/rules) |
| `.cursor/rules/<name>.mdc` (`description`, `globs`, `alwaysApply`) | owned | same |
| `.cursor/agents/<name>.md` (`name`, `description`, `model`, `readonly`) | owned | [Subagents](https://cursor.com/docs/subagents) |
| `.cursor/hooks.json` (`beforeReadFile`, `preToolUse` guard, `afterFileEdit` formatter) | json | [Hooks](https://cursor.com/docs/hooks) |
| `.cursor/mcp.json` | json | |

Globs are written unquoted and comma-separated, the way Cursor's own editor writes them.

## Gemini CLI (`gemini`)

| Output | Strategy | Source |
|---|---|---|
| `.gemini/settings.json`: `context.fileName = ["AGENTS.md", "GEMINI.md"]`, `mcpServers` | json | [GEMINI.md and context files](https://geminicli.com/docs/cli/gemini-md/), [MCP servers](https://www.geminicli.com/docs/tools/mcp-server) |
| `.gemini/agents/<name>.md` | owned | Gemini CLI subagents |
| skills from `.agents/skills/` | none | [Agent Skills](https://geminicli.com/docs/cli/skills/) |

## Aider (`aider`)

| Output | Strategy |
|---|---|
| `.aider.conf.yml`: `read: [AGENTS.md]` | block |

If your `.aider.conf.yml` already has a `read:` key, ContextPlate warns and leaves the file alone. Add `AGENTS.md` to your list yourself.

## Everything else

Tools that read `AGENTS.md` (for example OpenCode, Zed, Amp, and Devin) work with no adapter. They get the instructions, the Commands block, and the index of rules, skills, and roles.

## Known caveats

- **Duplicate skills:** Copilot and Cursor also read `.claude/skills/`, so with Claude Code enabled they may list a skill twice. Claude Code does not read `.agents/skills/`, so the copy is required.
- **Hooks cover Claude Code, Cursor, and GitHub Copilot.** Codex, Gemini CLI, and Aider do not yet have hook wiring here; contributions welcome.
- **Copilot + Claude Code hooks:** GitHub Copilot also reads hooks from `.claude/settings.json`. When both `claude` and `copilot` are enabled, the guard hook may run twice per tool call.
- **Model ids are never guessed.** Only tiers you map in `[models]` are written.
