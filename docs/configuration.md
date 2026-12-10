# Configuration reference

All settings live in `.agents/contextplate.toml`. Edit it, then run `ctxplate sync`.

## Top level

| Key | Default | Meaning |
|---|---|---|
| `version` | `1` | Config format version |
| `extends` | `[]` | List of local directory paths to shared org/team context packs (layered base-first; repo wins) |
| `harnesses` | tools on your PATH, else claude, codex, copilot, cursor, gemini | Which tools get native files. Valid: `claude`, `codex`, `copilot`, `cursor`, `gemini`, `aider` |

### Inheriting shared packs (`extends`)

Point `extends` at one or more local directories (for example a monorepo root pack, a git submodule, or an internal policy repo):

```toml
extends = ["../org-agent-pack", "../team-python-pack"]
```

Packs are resolved recursively in dependency-first, deduplicated order with cycle detection:
- `[protect].no_read` and `no_edit` start from ContextPlate's defaults (`.env`, lockfiles), then append pack patterns and repo patterns in order.
- `[commands]`, `[format]`, `[models.*]`, `[mcp.servers.*]`, and `[project]` deep-merge with later packs and repo values winning on conflict. Shared packs should usually omit `[project]` unless intentionally setting a default `preset`.
- Rules, skills, and agents from each pack's `.agents/{rules,skills,agents}` (or `{rules,skills,agents}`) are materialized into the repo's `.agents/` as owned files on `ctxplate sync`, so every harness (including `AGENTS.md`-only tools and native `.agents/skills/` readers) sees them. Repo files with the same name override pack files cleanly. Duplicate names within a single layer are rejected.

## `[project]`

| Key | Meaning |
|---|---|
| `name` | Used in the `AGENTS.md` title at init |
| `description` | One-line summary at init |
| `preset` | `generic`, `python`, `node`, `go`, `rust`, `jvm`. Seeds commands, rule scopes, and formatters at init/adopt |

## `[modules]`

| Module | Default | Adds |
|---|---|---|
| `docs` | on | `docs/architecture.md`, `glossary.md`, `decisions/`, the `adr` skill, a docs rule |
| `work` | on | `work/handoff.md`, `plans/`, `scratch/`, the `plan-task` and `handoff` skills |
| `ai_app` | off | `prompts/`, `evals/`, `data/`, an assets rule, read protection for raw data and eval results |
| `hooks` | on | `.agents/hooks/` and hook wiring for Claude Code, Cursor, and Copilot (guard, session snapshot, formatter) |
| `check_script` | on | `scripts/check.sh` generated from `[commands]` |

Modules only add starter files at init. Turning one off later stops generating its outputs; files you already own are left alone.

## `[commands]`

`install`, `dev`, `lint`, `typecheck`, `test`, `format`, `check`. Non-empty values are rendered into the Commands block of `AGENTS.md`. `lint`, `typecheck`, and `test` become the steps of `scripts/check.sh`. Leave `check` empty to use `scripts/check.sh`; set it to use your own command.

## `[protect]`

Gitignore-style patterns. A pattern without `/` matches a file name at any depth; with `/` it is anchored at the repo root. `**` crosses directories. Later patterns win; `!` re-includes.

| Key | Enforced by |
|---|---|
| `no_read` | Claude Code `permissions.deny` `Read(...)` rules, Cursor `beforeReadFile` / `preToolUse`, Copilot `preToolUse` |
| `no_edit` | Claude Code `Edit(...)` deny rules, plus the guard hook in Claude Code, Cursor, and Copilot |

The guard hook also blocks agent edits to files ContextPlate generates, with a message pointing at the source to edit instead. Codex, Gemini CLI, and Aider do not yet enforce `[protect]` via hooks.

## `[format]`

Glob to command, run after each agent edit by the Claude Code `PostToolUse` hook and the Cursor `afterFileEdit` hook. `{file}` is the edited path. The first match wins. Missing formatters are skipped silently. Use forward slashes on every OS.

```toml
[format]
"*.py" = "ruff format -q {file}"
"*.{ts,tsx,json}" = "npx --no-install prettier --write {file}"
```

## `[context]`

| Key | Default | Meaning |
|---|---|---|
| `budget_tokens` | `1200` | `doctor` warns when always-loaded context is larger |
| `index` | `"compact"` | `AGENTS.md` pointer block: `compact`, `full`, or `off` |

## `[hooks]`

| Key | Default | Meaning |
|---|---|---|
| `python` | `"python3"` | Interpreter for hook scripts. Use `"py"` or `"python"` on Windows |

## `[models.<harness>]`

Maps neutral tiers used by roles (`fast`, `strong`) to a model id for one harness. Unmapped tiers inherit the session model.

```toml
[models.claude]
fast = "haiku"
strong = "opus"

[models.codex]
fast = "<a fast Codex model id>"
```

Defaults: Claude `fast = "haiku"`, `strong = "opus"`; Cursor `fast = "fast"`. For a harness-specific model on one role, use an override in the role file: `claude.model: sonnet`.

## `[mcp.servers.<name>]`

One neutral definition, rendered into every enabled harness's MCP config.

```toml
[mcp.servers.docs]          # remote (streamable HTTP)
url = "https://example.com/mcp"
headers = { Authorization = "Bearer ${DOCS_TOKEN}" }

[mcp.servers.local]         # local (stdio)
command = "npx"
args = ["-y", "some-mcp-server"]
env = { API_KEY = "${API_KEY}" }
```

| Harness | Written to | Notes |
|---|---|---|
| Claude Code, Copilot | `.mcp.json` | `type` is set to `http` or `stdio` |
| Cursor | `.cursor/mcp.json` | `${VAR}` becomes `${env:VAR}` |
| Gemini CLI | `.gemini/settings.json` | `url` becomes `httpUrl` |
| Codex | `.codex/config.toml` block | `Authorization: Bearer ${VAR}` becomes `bearer_token_env_var`; other headers are noted, not translated. Servers you already defined there are left alone |

Keep secrets in environment variables. Never put a token directly in the config.
