# Concepts

## Sources and outputs

ContextPlate separates what you write from what each tool reads.

| | Who edits it | Examples |
|---|---|---|
| **Sources** | You (and your agents) | `AGENTS.md`, `.agents/contextplate.toml`, `.agents/rules/`, `.agents/skills/`, `.agents/agents/` |
| **Outputs** | `ctxplate sync` | `.claude/rules/`, `.cursor/rules/*.mdc`, `.github/instructions/`, `.codex/agents/*.toml`, `.gemini/agents/` |
| **Shared files** | Both, in separate regions | `AGENTS.md` and `CLAUDE.md` (managed blocks), `.claude/settings.json` and `.mcp.json` (merged keys) |

`.agents/contextplate.lock.json` records every output and a hash of what was written. That is how ContextPlate knows a file is safe to update or remove, and how it notices you edited one.

## Write strategies

| Strategy | Used for | Behavior |
|---|---|---|
| **owned** | Whole generated files (rules, skills, agents, hooks, `scripts/check.sh`) | Written in full. If you edited it, sync reports a conflict and leaves it alone (`--force` overwrites). Whitespace-only differences are accepted, so formatters do not cause conflicts. |
| **block** | Files you own (`AGENTS.md`, `CLAUDE.md`, `.gitignore`, `.prettierignore`, `.codex/config.toml`, `.aider.conf.yml`) | Only the region between `ctxplate:begin <id>` and `ctxplate:end <id>` markers is rewritten. |
| **json** | `.claude/settings.json`, `.mcp.json`, `.cursor/mcp.json`, `.gemini/settings.json` | ContextPlate's keys are merged in. On the next sync, entries it added last time are removed before the new ones are added, so your own keys survive. |

When a harness or module is turned off, unmodified outputs are deleted, blocks are removed, and merged keys are taken back out. Anything you edited is kept and reported.

## Four context tiers

| Tier | What | Loads | Cost |
|---|---|---|---|
| 1. Always on | `AGENTS.md` (and `CLAUDE.md`, which imports it) | Every session | Every token, every turn |
| 2. On demand | Scoped rules, skills, `docs/` | When a matching file is touched, a skill fits, or the agent decides to read | Only when relevant |
| 3. Session state | `work/handoff.md`, git snapshot, active plans | Session start, `/clear`, and after compaction (Claude Code hook) | About 40 lines |
| 4. Isolated | Roles in `.agents/agents/`, run as subagents | Their own context window; only a summary returns | Near zero in the main session |

`ctxplate doctor` estimates tier 1 (about 4 characters per token) and warns when it exceeds `[context].budget_tokens`.

## The AGENTS.md index

Tools without native scoped rules, skills, or subagents (Codex for rules, Gemini for rules, Aider, and anything unknown) still need to know those files exist. ContextPlate maintains a short "Load on demand" block in `AGENTS.md` that points at them.

- `index = "compact"` (default): rule paths plus skill and role names. Tools with native support already inject descriptions, so repeating them wastes tokens.
- `index = "full"`: adds one-line descriptions.
- `index = "off"`: no block.

## Neutral formats

**Rule** (`.agents/rules/<name>.md`)

```markdown
---
description: Test conventions
paths: ["tests/**", "**/*.test.*"]
---

# Test rules

- One behavior per test.
```

No `paths` means always on. Brace patterns (`*.{ts,tsx}`) are expanded for tools that do not support them.

**Skill** (`.agents/skills/<name>/SKILL.md`): the [Agent Skills](https://agentskills.io) format. Keep top-level keys portable (`name`, `description`, `license`, `compatibility`, `metadata`, `allowed-tools`). Tool hints go under `metadata`:

- `invocation: manual`: user-invoked only (Claude Code `disable-model-invocation`)
- `argument-hint: "<arg>"`
- `claude-<key>: value`: copied to Claude's frontmatter as `<key>`

**Role** (`.agents/agents/<name>.md`)

```markdown
---
name: reviewer
description: Reviews the current diff. Use before reporting a task as done.
tools: [read, search, shell]     # read, search, web, shell, edit; omit for all
model: inherit                   # fast, strong, inherit (mapped per harness in [models])
claude.memory: project           # <harness>.<key>: passed through to that harness only
---

You are a senior reviewer...
```

A role is read-only when its tools include neither `edit` nor `shell`. That becomes `readonly: true` in Cursor and `sandbox_mode = "read-only"` in Codex.
