# Capture and context-injection surfaces of terminal / CLI coding-agent harnesses (as of Dec 2026)

Scope note: research done 2026-12-07. Most official doc pages were read from stored copies dated 2026-10-27 to 2026-12-06 (dates noted where relevant). "Documented" means the vendor's own docs or changelog. "Community" means third-party blogs or forums, labelled each time. IDE agents and cross-harness standards are out of scope and only mentioned in passing.

---

## Q1. Anthropic Claude Code: what can be captured and how can context be injected?

### Takeaway
Claude Code has the richest surface of any harness: 30+ hook events, JSON-over-stdin payloads that carry `session_id`, `transcript_path`, `cwd` and full tool input (Read includes `offset`/`limit`; Edit includes `old_string`/`new_string`), `additionalContext` injection on session start, prompt submit, Pre/PostToolUse and Stop, PreToolUse allow/deny/rewrite, async hooks, and managed-only hook enforcement. The catch for ctx's "inject just before an edit" design: the docs say PreToolUse `additionalContext` is placed "next to the tool result". In practice that means after the edit has run. The only documented way to put text in front of the model before an edit runs is to deny the call with a reason.

### Cited Findings
**Hook events and config**
- Documented events: `Setup`, `SessionStart` (matchers `startup`/`resume`/`clear`/`compact`/`fork`), `UserPromptSubmit`, `UserPromptExpansion`, `PreSkillShellCommand`, `PreToolUse`, `PermissionRequest`, `PermissionDenied`, `PostToolUse`, `PostToolUseFailure`, `PostToolBatch`, `Notification`, `MessageDisplay`, `SubagentStart`, `SubagentStop`, `TaskCreated`, `TaskCompleted`, `Stop`, `StopFailure`, `TeammateIdle`, `InstructionsLoaded`, `ConfigChange`, `CwdChanged`, `DirectoryAdded`, `FileChanged`, `WorktreeCreate`, `WorktreeRemove`, `PreCompact`, `PostCompact`, `PreModelSwitch`, `PostModelSwitch`, `Elicitation`, `ElicitationResult`, `SessionEnd`. Tool events match on tool name. — [Claude Code hooks reference](https://code.claude.com/docs/en/hooks)
- Hook handler types: `command`, `http`, `mcp_tool`, `prompt`, `agent`. — [Claude Code hooks](https://code.claude.com/docs/en/hooks)
- Hooks can live in `~/.claude/settings.json` (user), `.claude/settings.json` (shared project, committable), `.claude/settings.local.json` (project, gitignored), managed policy settings, plugin `hooks/hooks.json`, and skill/subagent frontmatter. — [Claude Code hooks](https://code.claude.com/docs/en/hooks)
- Matching hooks for one event run in parallel. A handler defined identically in more than one settings file runs once. — [Claude Code hooks](https://code.claude.com/docs/en/hooks)
- Committed `.claude/settings.json` is the documented way to share hooks with a team. Some keys wait until each teammate trusts the folder. — [Claude Code settings](https://code.claude.com/docs/en/settings)

**Payload fields**
- Common input: `session_id`, `prompt_id`, `transcript_path`, `cwd`, `scratchpad_dir`, `permission_mode` (values include `"plan"` and `"acceptEdits"`), `effort`, `hook_event_name`. Tool events add `tool_name`, `tool_input`, `tool_use_id`. Subagent hooks add `agent_id` and `agent_type`. — [Claude Code hooks](https://code.claude.com/docs/en/hooks)
- `tool_input` schemas:
  - Read: `file_path` (absolute), `offset`, `limit`
  - Edit: `file_path`, `old_string`, `new_string`, `replace_all`
  - Write: `file_path`, `content`
  - The documented PostToolUse `tool_response` example for Write is `{"filePath": ..., "type": "create"}`.
  - — [Claude Code hooks](https://code.claude.com/docs/en/hooks)
- Stop hooks receive `stop_hook_active`, `last_assistant_message`, `background_tasks`, `session_crons`. The docs warn that "the transcript file isn't guaranteed to include the final message at Stop time on all versions", so use `last_assistant_message` instead. SubagentStop adds `agent_transcript_path` (nested `subagents/` folder). — [Claude Code hooks](https://code.claude.com/docs/en/hooks)

**Injection and decision control**
- `additionalContext` (in `hookSpecificOutput`) "passes a string from your hook into Claude's context window". Claude Code "wraps the string in a system reminder and inserts it into the conversation at the point where the hook fired". Placement by event:
  - SessionStart/SubagentStart: before the first prompt
  - UserPromptSubmit: alongside the prompt
  - **PreToolUse, PostToolUse, PostToolUseFailure, PostToolBatch: "next to the tool result"**
  - Stop/SubagentStop: at the end of the turn
  - — [Claude Code hooks, "Add context for Claude"](https://code.claude.com/docs/en/hooks)
- Size cap: `additionalContext`, `systemMessage` and plain stdout are each capped at 10,000 characters. Over the cap, the text is written to a file and Claude gets the path plus a preview of up to 2,000 characters. The docs state that "Claude Code doesn't ask Claude to read the file", and the cap cannot be raised. — [Claude Code hooks](https://code.claude.com/docs/en/hooks)
- PreToolUse output fields: `permissionDecision` (`allow`/`deny`/`ask`/`defer`), `permissionDecisionReason`, `updatedInput`, `additionalContext`. Precedence across hooks is deny > defer > ask > allow. On deny, Claude Code "blocks the tool call, and shows Claude the reason". — [Claude Code hooks](https://code.claude.com/docs/en/hooks)

**Execution semantics**
- Default timeouts: `command`/`http`/`mcp_tool` 600 s; `prompt` 30 s; `agent` 60 s. `UserPromptSubmit` drops to 30 s. SessionEnd hooks share a 1.5 s budget. — [Claude Code hooks](https://code.claude.com/docs/en/hooks)
- Exit codes: 0 means success (stdout parsed as JSON if it is a single object). 2 is a blocking error (stderr becomes the reason). Any other code is non-blocking and the action proceeds, unless `"onFailure": "block"` is set (v2.1.295+). — [Claude Code hooks](https://code.claude.com/docs/en/hooks)
- Async hooks:
  - `"async": true` runs in the background and the timeout is not enforced. `"asyncRewake": true` wakes Claude on exit 2.
  - Async output (`additionalContext`/`systemMessage`) is delivered "on the next conversation turn".
  - In `-p` mode, async hooks still running at teardown are killed.
  - — [Claude Code hooks](https://code.claude.com/docs/en/hooks)
- `CLAUDE_ENV_FILE` lets a SessionStart hook persist env vars for later Bash commands. — [Claude Code hooks](https://code.claude.com/docs/en/hooks)

**Transcripts, file history, plans, retention**
- Transcript path: `~/.claude/projects/<project>/<session>.jsonl`. Contents: "messages, tool calls, and tool results, plus the system prompt, tool definitions, and parameters of the requests". Subagent transcripts go under `<session>/subagents/` and large tool outputs under `<session>/tool-results/`. — [Claude Code .claude directory](https://code.claude.com/docs/en/claude-directory)
- `file-history/<session>/` holds pre-edit snapshots of changed files for checkpoint restore (snapshots for the 100 most recent checkpoints). — [Claude Code .claude directory](https://code.claude.com/docs/en/claude-directory)
- `plans/` holds "Plan files written during plan mode". It is swept with the other session data. — [Claude Code .claude directory](https://code.claude.com/docs/en/claude-directory)
- `cleanupPeriodDays`: default 30, minimum 1. Setting `0` fails validation. It deletes transcripts, file-history, plans, etc. older than the cutoff. Managed settings can set it. `--bare` runs skip the sweep. `CLAUDE_CODE_SKIP_PROMPT_HISTORY` / `--no-session-persistence` disable transcript writing. Transcripts are plaintext and not encrypted. `claude purge` deletes one project's state. — [Claude Code .claude directory](https://code.claude.com/docs/en/claude-directory)
- `history.jsonl` keeps typed prompts with project path. It is not age-swept unless the HIPAA configuration applies. — [Claude Code .claude directory](https://code.claude.com/docs/en/claude-directory)

**Instructions and other context surfaces**
- `CLAUDE.md`, `CLAUDE.local.md` (project root, private) and `AGENTS.md` (Claude Code "can load it in place of a CLAUDE.md") are read at session start. — [Claude Code .claude directory](https://code.claude.com/docs/en/claude-directory)
- `.claude/rules/*.md` with `paths:` frontmatter "load when Claude reads, writes, or edits a matching file". This is a native, static, path-scoped injection mechanism that needs no hook. — [Claude Code .claude directory](https://code.claude.com/docs/en/claude-directory)

**Enterprise and team controls**
- `allowManagedHooksOnly` blocks user, project, local and plugin hooks, except plugins force-enabled in managed settings. `disableAllHooks` set outside managed settings can't disable managed hooks. — [Claude Code hooks](https://code.claude.com/docs/en/hooks)
- Managed settings arrive via `managed-settings.json`, MDM, or server-managed settings from the claude.ai admin console. Only server-managed settings reach cloud sessions. — [Claude Code settings](https://code.claude.com/docs/en/settings)
- In cloud sessions, a repo's `.claude/settings.json` hooks apply in single-repo sessions. They do not apply in multi-repo sessions or in project threads. — [Claude Code settings](https://code.claude.com/docs/en/settings)
- Telemetry export variables in an `env` block don't take effect from project or local settings, which implies OTel export is user- or managed-controlled. — [Claude Code settings](https://code.claude.com/docs/en/settings)
- Windows is supported: `~/.claude` maps to `%USERPROFILE%\.claude`, and PowerShell handling of `CLAUDE_ENV_FILE` is documented. — [Claude Code settings](https://code.claude.com/docs/en/settings); [Claude Code hooks](https://code.claude.com/docs/en/hooks)

### Inferences
- ctx's capture design maps cleanly onto documented surfaces:
  - PreToolUse/PostToolUse on `Edit|Write|MultiEdit` for file copies
  - UserPromptSubmit/Stop for turn boundaries
  - `transcript_path` for the background worker
  - `permission_mode: "plan"` plus `~/.claude/plans/` for plan capture
- ctx's 80 ms self-imposed deadline is far inside the 600 s default timeout. Using `async: true` for non-injecting capture hooks would remove any latency risk.
- **Pre-edit injection timing (important for the HLD).** The docs place PreToolUse `additionalContext` "next to the tool result". So the model reads ctx's "full records" after the edit has already been applied, if it was allowed. That still informs the next edit, but it does not gate the current one. To make the model see the reasoning before an edit lands, there are two options:
  - (a) `permissionDecision: "deny"` with the records in `permissionDecisionReason` on the first attempt, then allow the retry. This costs one round trip.
  - (b) Inject at Read time via PostToolUse on `Read`. This arrives with the Read result, before any edit to that file.
- Option (b) is the natural "right moment". The Read payload's `offset`/`limit` let ctx scope the index to the lines actually read.
- The 10,000-character cap per `additionalContext` value constrains how many records can be injected inline. Beyond that the model gets only a file path and is not prompted to open it. ctx should keep injected indexes compact.
- `.claude/rules/` path-scoped rules are a zero-hook, static alternative for durable, team-shareable, committed context. It is less precise than line-level attribution.
- Transcripts are deleted after 30 days by default. A ctx worker must ingest well before then, or ask users/admins to raise `cleanupPeriodDays`.

### Gaps
- Exact on-disk JSONL record schema for transcripts is not published as a stable contract in the pages read. The Stop-time caveat suggests it should be treated as unstable.
- MultiEdit/NotebookEdit `tool_input` and Edit's full `tool_response` (e.g. whether `structuredPatch`/`originalFile` are present) were not visible in the fetched portions.
- `plansDirectory` setting name and default were not confirmed. Only `~/.claude/plans/` is documented.
- Details of Claude Code's OTel event set (which events, and whether file paths or diffs are included) were not fetched. Claude Code GitHub Actions / GitLab CI hook behaviour was not verified.
- Whether a `defer` decision could be used to inject before execution is not documented.

---

## Q2. OpenAI Codex CLI (and IDE extension / cloud differences)

### Takeaway
As of v0.174.0 (2026-12-04), Codex has on-by-default, Claude-Code-shaped hooks: 14 events, `PreToolUse`/`PostToolUse` that intercept shell, `apply_patch` (also matchable as `Edit`/`Write`), MCP and other local tools, and `additionalContext` on SessionStart, PreToolUse, PostToolUse, UserPromptSubmit and SubagentStart. Enterprises can enforce managed hooks via `requirements.toml`. Two weaknesses: there is no dedicated "file read" tool event in the docs, and `transcript_path`'s format is explicitly "not stable". Rollout JSONL lives under `~/.codex/sessions`.

### Cited Findings
**Hook events and config**
- Events: `SessionStart`, `SessionEnd`, `SubagentStart`, `SubagentStop`, `UserPromptSubmit`, `PreToolUse`, `PermissionRequest`, `PostToolUse`, `PreModelRequest`, `PostModelRequest`, `PreCompact`, `PostCompact`, `Stop`, `Interrupt`. — [Codex hooks docs](https://learn.chatgpt.com/docs/hooks) (redirected from developers.openai.com/codex/hooks; stored copy 2026-12-06)
- Config locations:
  - `/etc/codex/hooks.json` (Windows: `%ProgramData%\OpenAI\Codex\hooks.json`)
  - `$CODEX_HOME/hooks.json` (default `~/.codex/hooks.json`)
  - trusted project `.codex/hooks.json`
  - inline `[hooks]` in `config.toml`
  - Hooks are on by default. Disable with `[features] hooks = false`; `codex_hooks` is a deprecated alias.
  - — [Codex hooks](https://learn.chatgpt.com/docs/hooks)

**Injection, blocking and intercepted tools**
- `additionalContext` is supported on `SessionStart`, `PreToolUse`, `PostToolUse`, `UserPromptSubmit`, `SubagentStart`. Plain stdout also counts as context for SessionStart, UserPromptSubmit and SubagentStart. "Default limit is about 2,500 tokens, set per handler with `additionalContextLimit`." — [Codex hooks](https://learn.chatgpt.com/docs/hooks)
  - Possible conflict: the v0.174.0 changelog says it "Raises the per-value additional context limit to 10,000 tokens (#63843)". v0.173.0 "Applies additional context when turn input is delivered (#62602)". It is unclear whether 10,000 is a new default or a ceiling. — [Codex changelog](https://learn.chatgpt.com/docs/changelog?type=codex-cli)
- Blocking:
  - PreToolUse denies via `permissionDecision: "deny"`, legacy `decision: "block"`, or exit 2.
  - PostToolUse `decision: "block"` replaces the result but "cannot undo side effects".
  - Stop/SubagentStop `decision: "block"` forces continuation.
  - Cannot block: SessionEnd, Interrupt, Pre/PostModelRequest, background hooks.
  - Unsupported outputs that fail the hook run: `ask` and `continue: false` for PreToolUse, and `updatedMCPToolOutput`/`suppressOutput` for PostToolUse. `PermissionRequest` rejects `updatedInput`.
  - — [Codex hooks](https://learn.chatgpt.com/docs/hooks)
- Intercepted tools:
  - Shell/Bash (including unified exec `exec_command`)
  - `apply_patch` ("matchable as `apply_patch`, `Edit`, or `Write`")
  - MCP tools
  - other local function tools, e.g. `update_plan`
  - Not hosted tools such as WebSearch. "File reads: not addressed." The page warns hooks are "a useful guardrail, not a complete enforcement boundary" and that "some specialized tool paths opt out of hooks."
  - — [Codex hooks](https://learn.chatgpt.com/docs/hooks)

**Payload and execution semantics**
- Payload: `session_id`, `transcript_path` ("format not stable"), `cwd`, `hook_event_name`, `model`, `turn_id` (Codex extension on turn-scoped events), `permission_mode` on several events. Tool events add `tool_name`, `tool_input`, `tool_use_id`. PostToolUse adds `tool_response`. — [Codex hooks](https://learn.chatgpt.com/docs/hooks)
- Timeouts and concurrency: `timeout` in seconds, default 600. SessionEnd/Interrupt default 1 s, max 3 s. Hooks are synchronous by default. `"async": true` runs in the background, with up to 8 concurrent per session. `prompt`/`agent` handler types are "parsed but skipped". — [Codex hooks](https://learn.chatgpt.com/docs/hooks)
- Trust: non-managed hooks need a trust review tracked by hash. `--dangerously-bypass-hook-trust` skips it. — [Codex hooks](https://learn.chatgpt.com/docs/hooks)
- Recent hook changes:
  - v0.173.0 (2026-12-02): `onFailure` for synchronous hooks, so "A failed PreToolUse check blocks the tool".
  - v0.174.0 (2026-12-04): SessionEnd skipped for child threads, and lifecycle hook dispatch for hosted subagents.
  - — [Codex changelog](https://learn.chatgpt.com/docs/changelog?type=codex-cli)

**Enterprise, cloud and IDE**
- Managed hooks: `[hooks]` in `requirements.toml`, with `managed_dir`/`windows_managed_dir` for scripts. `allow_managed_hooks_only = true` ignores user/project/session/plugin hooks. Pinning `[features] hooks = true` enforces them, and "Managed hooks are trusted by policy and can't be disabled by users." — [Codex hooks](https://learn.chatgpt.com/docs/hooks)
- Cloud and IDE differences: the hooks page says cloud orchestration (Work Cloud with local computer access, and "dots") "supports only Global MCP hooks". No statement was found on whether the IDE extension shares `~/.codex/hooks.json`. — [Codex hooks](https://learn.chatgpt.com/docs/hooks)

**Transcripts, history and telemetry**
- `notify = [...]` runs a program on `agent-turn-complete` only. The payload has `type`, `thread-id`, `turn-id`, `cwd`, `input-messages`, `last-assistant-message`. This is the older, pre-hooks turn-end surface. — [Codex advanced config](https://learn.chatgpt.com/codex/config-file/config-advanced.md)
- History: `~/.codex/history.jsonl` by default. `[history] persistence = "none"` disables it. `history.max_bytes` drops the oldest entries when exceeded. — [Codex advanced config](https://learn.chatgpt.com/codex/config-file/config-advanced.md)
- OpenTelemetry:
  - `[otel]` is opt-in. `exporter` defaults to `"none"`; `otlp-http`/`otlp-grpc` send data.
  - Events: `codex.conversation_starts`, `codex.api_request`, `codex.user_prompt` (length only unless `log_user_prompt`), `codex.agent_response` (opt-in), `codex.tool_decision`, `codex.tool_result` (duration, success, output snippet).
  - `requirements.toml` can enforce exporters.
  - — [Codex advanced config](https://learn.chatgpt.com/codex/config-file/config-advanced.md)
  - OTel for subagent lifecycles was added in v0.173.0. — [Codex changelog](https://learn.chatgpt.com/docs/changelog?type=codex-cli)
- AGENTS.md: "Codex reads `AGENTS.md` and related files and includes a limited amount of guidance in the session's first turn". Related keys are `project_doc_max_bytes` and `project_doc_fallback_filenames`. Team Config provides shared defaults/rules/skills. — [Codex advanced config](https://learn.chatgpt.com/codex/config-file/config-advanced.md)
- Rollouts (community source):
  - Path `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`.
  - Record types `session_meta`, `turn_context`, `response_item`, `event_msg`, `compacted`. Tool calls are paired by `call_id` (`function_call`/`function_call_output`).
  - `state.sqlite` is the query layer. Execution outputs are truncated to 10,000 bytes.
  - That author cites a DEV Community article and DeepWiki for the format, not OpenAI docs.
  - — [Daniel Vaughan blog, 2026-06-01 (community)](https://codex.danielvaughan.com/2026/06/01/codex-cli-session-history-local-search-rollout-format-knowledge-mining/)
- Rollout storage changed recently: v0.171.0 (2026-11-20) "bounds rollout trace capture with configurable storage limits" and "stores rollout trace payloads in compressed shards"; v0.173.0 adds thread retention policies for injected items. — [Codex changelog](https://learn.chatgpt.com/docs/changelog?type=codex-cli)

**Plan mode, headless and OS**
- Plan mode exists as a "collaboration mode": v0.173.0 "Defers built-in Default mode instructions until after Plan mode". No documented on-disk plan file was found. — [Codex changelog](https://learn.chatgpt.com/docs/changelog?type=codex-cli)
- `codex exec` is the headless mode (supports `--profile`), and `hide_agent_reasoning = true` is suggested for CI logs. — [Codex advanced config](https://learn.chatgpt.com/codex/config-file/config-advanced.md)
- Windows is supported natively: Windows hook paths, `commandWindows`, and a PowerShell hook exit-code fix in v0.174.0. — [Codex hooks](https://learn.chatgpt.com/docs/hooks); [Codex changelog](https://learn.chatgpt.com/docs/changelog?type=codex-cli)

### Inferences
- Codex is now close to a drop-in second target for ctx. Same event names (SessionStart/UserPromptSubmit/PreToolUse/PostToolUse/Stop/PreCompact), same `hookSpecificOutput.permissionDecision`/`additionalContext` shape, same stdin fields. A thin adapter in `ctx hook` should suffice.
- Edit capture: `apply_patch` hooks deliver the patch in `tool_input`. ctx would parse V4A-style patches rather than `old_string`/`new_string`. The exact `tool_input` shape for `apply_patch` was not documented in the pages read.
- **Read-time injection is the weak point.** No dedicated read tool is documented. Codex appears to read files through shell commands, so an "on read" hook would have to match `Bash`/`exec_command` and parse `cat`/`sed`/`rg` commands to find which files and lines were read. This is inferred from the tool list; it is not documented.
- `transcript_path` is explicitly unstable, and rollout storage was reworked in Nov 2026 (compressed shards, storage limits). A ctx worker that parses Codex rollouts should prefer hook payloads plus its own spool over transcript parsing.
- Managed `requirements.toml` hooks plus `allow_managed_hooks_only` give an org a central way to force-install ctx capture across developers, matching Claude Code's managed hooks.

### Gaps
- `apply_patch` `tool_input` schema, and whether PreToolUse `additionalContext` arrives before or after the tool executes (Claude Code says "next to the tool result"; Codex docs read here do not specify).
- Official retention/cleanup default for `~/.codex/sessions` (none found). Whether `archived_sessions` exists in current builds.
- Whether the Codex IDE extension and Codex app run the same hooks from `~/.codex/hooks.json` (not stated in the pages read).
- Whether plans from Plan mode are persisted to disk.
- `project_doc_max_bytes` default (the codex-manual page returned binary data and could not be read).

---

## Q3. Google Gemini CLI, now transitioning to Antigravity CLI

### Takeaway
Major change in 2026: on 2026-05-19 Google announced that Gemini CLI is being replaced by Antigravity CLI. On 2026-06-18, Gemini CLI stopped serving consumer and free tiers. It remains usable with paid Gemini / Enterprise Agent Platform API keys and Standard/Enterprise Code Assist licenses. Gemini CLI's hooks (11 events, Claude-like JSON) still exist, but the forward target is Antigravity CLI. Antigravity has its own six-event hook schema (`SessionStart`, `PreToolUse`, `PostToolUse`, `PreInvocation`, `PostInvocation`, `Stop`) with camelCase payloads, a `transcriptPath`, and context injection via `injectSteps`.

### Cited Findings
**Transition timeline**
- Announced 2026-05-19. On 2026-06-18, Gemini CLI and Code Assist IDE extensions "stop serving requests for Google AI Pro and Ultra users" and free Code Assist users. Standard/Enterprise Code Assist licenses are unchanged. "Gemini CLI remains accessible through paid Gemini and Gemini Enterprise Agent Platform API keys." — [Google Developers Blog](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)
- Antigravity CLI is built in Go and shares an agent harness with the Antigravity 2.0 desktop app. It keeps "Agent Skills, Hooks, Subagents, and Extensions (now as Antigravity plugins)", but there will be no "1:1 feature parity right out of the gate". — [Google Developers Blog](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/)
- The Gemini CLI docs site carries a banner saying it was replaced by Antigravity CLI on June 18, 2026. Hooks pages were last updated Apr 10–13, 2026. — [Gemini CLI hooks](https://geminicli.com/docs/hooks/); [Gemini CLI hooks reference](https://geminicli.com/docs/hooks/reference/)

**Gemini CLI hooks (legacy, still usable with API keys)**
- Events and what each can do:
  - `SessionStart` (inject context)
  - `SessionEnd`
  - `BeforeAgent` (block turn / inject context)
  - `AfterAgent` (retry/halt)
  - `BeforeModel` (block turn / mock)
  - `AfterModel` (block / redact)
  - `BeforeToolSelection` (filter tools)
  - `BeforeTool` (block tool / rewrite)
  - `AfterTool` (block result / inject context)
  - `PreCompress`
  - `Notification`
  - — [Gemini CLI hooks](https://geminicli.com/docs/hooks/)
- Config is in `settings.json`, merged from `.gemini/settings.json` (project), `~/.gemini/settings.json` (user), `/etc/gemini-cli/settings.json` (system), then extensions. Only `type: "command"` is supported. Default timeout is 60000 ms. Exit 2 is a critical block. Non-JSON stdout is treated as `systemMessage`. Env vars include `GEMINI_SESSION_ID`, `GEMINI_CWD`, `GEMINI_PROJECT_DIR`, `GEMINI_PLANS_DIR`, and an alias `CLAUDE_PROJECT_DIR`. — [Gemini CLI hooks](https://geminicli.com/docs/hooks/)
- I/O fields:
  - Common: `session_id`, `transcript_path`, `cwd`, `hook_event_name`, `timestamp`.
  - BeforeTool input: `tool_name`, `tool_input`, `mcp_context`. Output: `decision` (deny/block), `reason` (sent to the agent as a tool error), `hookSpecificOutput.tool_input` (merged over args). `additionalContext` is not listed for BeforeTool.
  - AfterTool: `hookSpecificOutput.additionalContext` appended to the result, plus `tailToolCallRequest`.
  - BeforeAgent: `additionalContext` appended to the prompt for that turn.
  - SessionStart: `additionalContext` becomes the first history turn (interactive), or is prepended to the prompt (non-interactive).
  - — [Gemini CLI hooks reference](https://geminicli.com/docs/hooks/reference/)

**Antigravity CLI hooks (forward target)**
- Events: `SessionStart`, `PreToolUse`, `PostToolUse`, `PreInvocation`, `PostInvocation`, `Stop`. Only the tool events take matchers. — [Antigravity hooks docs](https://antigravity.google/docs/hooks.md) (stored copy 2026-12-06)
- Config: workspace `.agents/hooks.json`, global `~/.gemini/config/hooks.json`, or a plugin's `hooks.json`. Each hook has `enabled`, `type` (`command` only), `command`, `timeout` (default 30 s). `/hooks` lists them in the TUI. App data lives in `~/.gemini/antigravity-cli` (CLI) or `~/.gemini/antigravity-ide` (IDE); workspace and global hook paths are shared between CLI and IDE. — [Antigravity hooks](https://antigravity.google/docs/hooks.md)
- Payload fields:
  - `conversationId`
  - `transcriptPath` (`.../brain/<conversationId>/.system_generated/logs/transcript.jsonl`)
  - `cwd`, `workspacePaths`, `artifactDirectoryPath`, `modelName`, `lastUserInput`, `hookEventName`
  - `toolCall.name`, `toolCall.args`. The file path is `Path` for `read_file`, `write_file` and `edit_file`; tool args are PascalCase while other fields are camelCase.
  - — [Antigravity hooks](https://antigravity.google/docs/hooks.md)
- Injection: `SessionStart`, `PreInvocation` and `PostInvocation` can inject via `injectSteps`. `Stop` can continue the loop with `decision: "continue"` plus a `reason` injected as a system message. `PreToolUse` cannot inject. It can set `decision` (`allow`, `auto_approve`, `deny`, `ask`, `force_ask`, `deny_unless_prior_grant`), shallow-merge `overwrite` into `toolCall.args`, and set `permissionOverrides`. — [Antigravity hooks](https://antigravity.google/docs/hooks.md)
- The Antigravity hooks page does not mention exit codes, Gemini CLI migration, plan mode, or enterprise/managed hooks. — [Antigravity hooks](https://antigravity.google/docs/hooks.md)
- Community signal: a Google AI forum thread is titled "Do Antigravity IDE / 2.0 actually execute plugin hooks (PreToolUse/PostToolUse), or is that CLI-only right now?". Contents not read. — [discuss.ai.google.dev (community)](https://discuss.ai.google.dev/t/do-antigravity-ide-2-0-actually-execute-plugin-hooks-pretooluse-posttooluse-or-is-that-cli-only-right-now/176814)

### Inferences
- For a team-wide ctx, target **Antigravity CLI** rather than Gemini CLI. Gemini CLI survives only for API-key and enterprise-license users and is no longer the default Google terminal agent.
- Antigravity offers:
  - Capture: `PreToolUse`/`PostToolUse` matched on `write_file|edit_file` (path in `toolCall.args.Path`), plus `transcriptPath` for transcript ingestion.
  - On-read injection: `read_file` is a distinct tool, so reads are visible. But PostToolUse injection isn't documented. Injection would ride on `PreInvocation`/`PostInvocation` `injectSteps`, which by name appear to fire around model invocations. That is plausibly *before* the model emits the edit, which would be better than Claude Code's after-the-result placement. This is unverified.
  - Pre-edit gate: `PreToolUse` deny/`overwrite`.
- The `.agents/hooks.json` workspace location (shared with Goose's `.agents/plugins/`) hints at an emerging vendor-neutral `.agents/` directory convention. This is an observation, not a standard.
- Gemini CLI's `BeforeTool` cannot inject `additionalContext`, but `AfterTool` can, so read-time injection after `read_file` works there. Pre-edit text can reach the model only via deny + `reason`, the same as Claude Code's pattern.

### Gaps
- Exact semantics and timing of Antigravity `PreInvocation`/`PostInvocation` (per model call vs per user turn) and the `injectSteps` schema.
- Antigravity transcript format stability and retention, plan mode/artifact persistence (`artifactDirectoryPath` suggests artifacts are stored), managed/enterprise hook enforcement, MCP/AGENTS.md support, OS support. None were confirmed in pages read.
- Whether the gemini-cli GitHub repo is archived or still maintained (the blog does not say).
- Gemini CLI checkpointing and session file locations were not fetched.

---

## Q4. GitHub Copilot CLI

### Takeaway
Copilot CLI has a 14-event hook system with `.github/hooks/*.json` config that is shared with the Copilot cloud coding agent. preToolUse can allow/deny/ask and rewrite args (`modifiedArgs`), but **cannot inject `additionalContext`**. Injection is available on sessionStart, subagentStart, postToolUse (10 KB cap) and userPromptSubmitted (`additionalContext`; `modifiedPrompt` works only for SDK hooks). Sessions are stored locally under `~/.copilot/session-state/` with a SQLite session store, sync to the user's GitHub account by default, and can be shared via `/share`.

### Cited Findings
**Hook events and config**
- Events: `agentStop`, `errorOccurred`, `notification`, `permissionRequest`, `postToolUse`, `postToolUseFailure`, `preCompact`, `preToolUse`, `sessionEnd`, `sessionStart`, `subagentStart`, `subagentStop`, `userPromptSubmitted`, `userPromptTransformed`. — [GitHub Docs hooks configuration](https://docs.github.com/en/copilot/reference/hooks-configuration) (stored copy 2026-10-27)
- What each can do:
  - `sessionStart`: inject `additionalContext`
  - `subagentStart`: `additionalContext` prepended to the subagent prompt
  - `postToolUse`: modify the result or inject context
  - `postToolUseFailure`: add recovery guidance
  - `preToolUse`: allow/deny/modify
  - `agentStop`/`subagentStop`: block and force another turn
  - `userPromptTransformed`: rewrite model-facing content
  - `preCompact`: notification only
  - — [GitHub Docs hooks](https://docs.github.com/en/copilot/reference/hooks-configuration)
- Format: JSON with `"version": 1`. CLI locations: policy files, `.github/hooks/*.json`, `~/.copilot/hooks/`, inline `hooks` in `.github/copilot/settings.json` or `~/.copilot/settings.json`, and plugins. The cloud agent reads only `.github/hooks/*.json` from the cloned repo and honors only `bash`/`command` entries. `timeoutSec` default is 30 s. Handler types: `command`, `http`, `prompt` (`prompt` only on sessionStart). — [GitHub Docs hooks](https://docs.github.com/en/copilot/reference/hooks-configuration)

**Payloads and decision control**
- Two payload dialects:
  - camelCase: `sessionId`, `timestamp`, `cwd`, `toolName`, `toolArgs`
  - VS Code format: `hook_event_name`, `session_id`, `cwd`, `tool_name`, `tool_input` ("parsed from JSON string when possible")
  - postToolUse adds `toolResult.textResultForLlm`.
  - `transcriptPath` appears only on agentStop, subagentStart, subagentStop, preCompact (not on pre/postToolUse).
  - Subagent hooks add `agentId`, `agentType`, `parentAgentId`.
  - — [GitHub Docs hooks](https://docs.github.com/en/copilot/reference/hooks-configuration)
- Tool names: `ask_user`, `bash`, `create`, `edit`, `glob`, `grep`, `powershell`, `task`, `view`, `web_fetch`. The Claude-name mapping lists `str_replace_editor`, `apply_patch`, `rg`, `update_todo`, `web_search`. — [GitHub Docs hooks](https://docs.github.com/en/copilot/reference/hooks-configuration)
- preToolUse output: `permissionDecision` (`allow`/`deny`/`ask`; the cloud agent treats `ask` as `deny`), `permissionDecisionReason` (required for deny), `modifiedArgs`. No `additionalContext` is documented for preToolUse. postToolUse: `modifiedResult`, `additionalContext`. Multiple values are joined and capped at 10 KB. — [GitHub Docs hooks](https://docs.github.com/en/copilot/reference/hooks-configuration)
- Failure semantics: exit 2 on preToolUse/permissionRequest = deny. Other non-zero exits fail open, **except preToolUse, which fails closed** ("Denied by preToolUse hook (hook errored)"). Timeouts always fail open. — [GitHub Docs hooks](https://docs.github.com/en/copilot/reference/hooks-configuration)

**Sessions, sharing and directory layout**
- Session data lives in `~/.copilot/session-state/` (per-session subdirectories) and `~/.copilot/session-store.db` (SQLite). "By default, sessions also sync to your GitHub account."
  - `/share link|gist|file|html` exports prompts and responses (`/export` is an alias).
  - `/session prune --older-than DAYS` and `/session delete-all` clean up. No default retention period is stated.
  - `/chronicle` (standup, search, improve, reindex) mines session history.
  - — [GitHub Docs: Chronicle / session data](https://docs.github.com/en/copilot/how-tos/copilot-cli/chronicle) (stored copy 2026-10-27)
- `~/.copilot` (override with `COPILOT_HOME`) contains `settings.json` (JSONC), `config.json` (app state), `hooks/`, `mcp-config.json`, `copilot-instructions.md`, `instructions/`, `agents/`, `skills/`, `permissions-config.json`, `logs/`, `session-state/`, `session-store.db`. — [GitHub Docs CLI config dir](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-config-dir-reference)

**Plan mode**
- Plan mode was added 2026-01-21. Shift+Tab toggles it; it uses an `ask_user` tool and a plan review panel. The post did not state where plans are saved. The same release added `&`-prefixed delegation to the cloud coding agent and "repository memory". — [GitHub Changelog 2026-01-21](https://github.blog/changelog/2026-01-21-github-copilot-cli-plan-before-you-build-steer-as-you-go/)

### Inferences
- Copilot CLI supports ctx-style **capture** well: pre/postToolUse on `edit`/`create` with `sessionId` and `cwd`, and `transcriptPath` on agentStop.
- It supports **read-time injection** via postToolUse `additionalContext` on `view`.
- It supports **pre-edit gating** via preToolUse deny + reason, but not pre-edit `additionalContext`. ctx would rely on read-time injection, or on a deny-once pattern.
- preToolUse is fail-closed on hook *errors*, so a ctx crash would block edits. That is the opposite of ctx's "never block the agent" principle. The ctx adapter must always exit 0 on preToolUse unless it intends to deny.
- `.github/hooks/*.json` is honored by both the CLI and the cloud coding agent. Committing ctx hooks there gives repo-wide, team-wide capture even in cloud agent runs, where the cloud agent runs only bash/command hooks. The cloud agent has no persistent `~/.ctx`, so a shared/remote store is needed there.
- Default sync of sessions to the GitHub account, plus `/share`, means Copilot already has a vendor-hosted path for sessions to leave the laptop. That matters for a team store, both as a data source and as a data-governance concern.

### Gaps
- `edit`/`create`/`view` argument field names (`path`, `old_str`, `new_str`, `file_text`) were not visible in the fetched portion.
- Format of files inside `session-state/` (e.g. events.jsonl) and its stability; whether plans are written to a file.
- Enterprise "policy files" locations and whether orgs can force hooks (listed as a location but details not read).
- OTel support for Copilot CLI was not researched.

---

## Q5. OpenCode, Sourcegraph Amp, Aider, Block Goose (brief)

### Takeaway
- **OpenCode** and **Amp** expose in-process TypeScript plugin APIs rather than shell hooks. Both can rewrite tool input and results and inject context. OpenCode's `context` hook can add system parts to every outgoing model call.
- **Goose** gained shell hooks in May 2026 with dedicated `BeforeReadFile`/`AfterFileEdit` events and blocking, but no documented context injection.
- **Aider** has no hook or plugin system. Capture comes only from its git auto-commits and markdown chat logs; injection is limited to static read-only files.

### Cited Findings
**OpenCode**
- Plugins are `.ts`/`.js` files or packages in `.opencode/plugins/` (project) or `~/.config/opencode/plugins/` (global), listed in `opencode.jsonc` under `"plugins"`. — [OpenCode plugins](https://opencode.ai/docs/plugins/)
- V2 server hooks:
  - `ctx.session.hook("prompt")` can edit prompt text/files and delivery.
  - `"context"` gets `system`, `messages`, `tools`, `options` and "can add system parts, delete tools, and set options" for the outgoing call.
  - `"compaction"` can supply the summary.
  - `tool.execute.before` (`tool`, `input`) "can replace input". `tool.execute.after` can change `result`.
  - `permission.evaluate` can allow/ask/deny.
  - `shell.create.before` can modify command/env.
  - Bus events via `ctx.event.subscribe`.
  - `ctx.storage` is plugin-scoped durable JSON.
  - — [OpenCode server plugins](https://opencode.ai/docs/build/plugins/server) (stored copy 2026-12-06)

**Amp**
- Plugin API:
  - Plugins live in `.amp/plugins/` (project) or `~/.config/amp/plugins/` and run under Bun.
  - Events seen: `session.start`, `tool.call`, `tool.result`, `agent.start`, `agent.end`.
  - `tool.call` can return `allow`, `reject-and-continue` (with message), `modify` (new input), `synthesize`, `error`. `tool.result` can change output.
  - `agent.start` can return a `message`. `agent.end` can `continue` with a `userMessage`. `ctx.thread.append([...])` adds user messages.
  - Payload has `thread.id`, `toolUseID`, `tool`, `input`, with helpers `filesModifiedByToolCall` and `shellCommandFromToolCall`.
  - `tool.call`/`tool.result` fire only for tools run by the Amp CLI, an Orb or a runner, **not** for server-side tools (`Task`, `code_exec`, `skill`, MCP servers configured in Amp settings).
  - `amp.experimental` APIs are unstable.
  - — [Amp Plugin API](https://ampcode.com/manual/plugin-api) (stored copy 2026-12-06)
- Threads can be saved and shared. Orbs are cloud machines per thread. Platforms: web, Mac, Windows, Linux, mobile, terminal CLI. Enterprise pages exist for Thread Visibility, Minimal Data Retention, and MCP Registry Allowlist. — [Amp manual](https://ampcode.com/manual) (modified 2026-09-02)

**Aider**
- Chat history in `.aider.chat.history.md` (default). `--input-history-file` defaults to `.aider.input.history`. `--llm-history-file` logs the raw LLM conversation. `--restore-chat-history` defaults to False. — [Aider options](https://aider.chat/docs/config/options.html)
- `--auto-commits` defaults to True. Attribution: `--attribute-co-authored-by` True, `--attribute-author`/`--attribute-committer` True, optional "aider: " message prefixes. `--git-commit-verify` defaults to False, so git pre-commit hooks are skipped by default. — [Aider options](https://aider.chat/docs/config/options.html)
- Other options: `--read FILE` (read-only context), `--lint-cmd`/`--test-cmd`/`--auto-lint`, `--watch-files`, `--message`/`--load` scripting, and `--notifications-command`. No hook, plugin or event system is described. — [Aider options](https://aider.chat/docs/config/options.html)

**Goose**
- Hook events: `SessionStart`, `SessionEnd`, `Stop`, `UserPromptSubmit`, `PreToolUse`, `PreToolUseResult`, `PostToolUse`, `PostToolUseFailure`, `BeforeReadFile`, `AfterFileEdit`, `BeforeShellExecution`, `AfterShellExecution`. — [goose hooks guide](https://goose-docs.ai/docs/guides/context-engineering/hooks/)
- Config: plugins in `~/.agents/plugins/<name>/` or `<project>/.agents/plugins/<name>/`, each with `plugin.json` + `hooks/hooks.json`. The docs say goose follows the "Open Plugins hooks specification". — [goose hooks](https://goose-docs.ai/docs/guides/context-engineering/hooks/)
- Behaviour:
  - Only PreToolUse (exit 2 or `{"decision":"block"}`) and Stop can block. No documented input modification or context injection.
  - Payload: `session_id`, `tool_name`, `tool_input`, `working_dir`, `tool_call_id`, `matcher_context` (file path for file events), `last_assistant_message`. No transcript field.
  - Default timeout 30 s.
  - — [goose hooks](https://goose-docs.ai/docs/guides/context-engineering/hooks/)
- Hooks were announced in a blog post dated 2026-05-14. — [goose blog](https://goose-docs.ai/blog/2026/05/14/goose-hooks)

### Inferences
- **OpenCode's `context` hook is the strongest pre-edit injection surface of any harness reviewed.** It runs on the outgoing model call, so ctx could add records before the model decides on an edit, not after. It requires a TS plugin that shells out to or links a ctx library. Exact `tool.execute.before` input field names (e.g. `filePath`) were not documented on the page read.
- Amp gives good capture and injection for locally run tools. But Amp's thread-centric, server-hosted model and its server-side tools mean some edits or tools may never pass through local plugins.
- Goose: capture is feasible, including true read events. Injection would have to use other channels (instruction files / goosehints; not verified here).
- Aider: ctx would be a post-hoc git/chat-log importer. Aider's default co-authored-by commits make it straightforward to attribute lines to aider sessions at commit granularity, but not at turn granularity.

### Gaps
- OpenCode session storage location/format, AGENTS.md support, plan mode, and MCP were not confirmed in pages read.
- Amp: whether thread transcripts are available locally; full event list (page truncated at 100k chars); AGENTS.md specifics (a docs page exists at ampcode.com/docs/customize/agents-md but was not read).
- Goose: session storage, `.goosehints`/AGENTS.md handling, MCP extension details, OS support.
- Aider: AGENTS.md/CONVENTIONS.md loading specifics (separate docs page not read).

---

## Q6. Comparison matrix, and which harnesses can support ctx-style capture + pre-edit injection today

### Takeaway
Claude Code, Codex CLI and Copilot CLI already support ctx-style capture plus read-time injection plus a pre-edit gate through Claude-Code-shaped JSON hooks. OpenCode and Amp support it through TypeScript plugins. Antigravity CLI supports it with a different schema. Goose supports capture only. Aider supports neither. Across shell-hook harnesses, almost none can inject *text* in front of the model before an edit executes: they place pre-tool context next to the tool result, or don't allow it. The reliable "right moment" across harnesses is read-time (post-read) injection, with deny-with-reason as the only universal pre-edit channel.

### Cited Findings
- Claude Code places PreToolUse `additionalContext` "next to the tool result". — [Claude Code hooks](https://code.claude.com/docs/en/hooks)
- Copilot CLI documents no `additionalContext` for preToolUse. — [GitHub Docs hooks](https://docs.github.com/en/copilot/reference/hooks-configuration)
- Gemini CLI documents no `additionalContext` on BeforeTool. — [Gemini CLI hooks reference](https://geminicli.com/docs/hooks/reference/)
- Antigravity PreToolUse cannot `injectSteps`. — [Antigravity hooks](https://antigravity.google/docs/hooks.md)
- Codex PreToolUse supports `additionalContext`, but its placement is undocumented. — [Codex hooks](https://learn.chatgpt.com/docs/hooks)
- OpenCode's `context` hook edits the outgoing model call. — [OpenCode server plugins](https://opencode.ai/docs/build/plugins/server)
- Managed or org-enforced hooks are documented for:
  - Claude Code (`allowManagedHooksOnly`) — [Claude Code hooks](https://code.claude.com/docs/en/hooks)
  - Codex (`requirements.toml`, `allow_managed_hooks_only`) — [Codex hooks](https://learn.chatgpt.com/docs/hooks)
  - Copilot CLI lists "policy files" as a hook source — [GitHub Docs hooks](https://docs.github.com/en/copilot/reference/hooks-configuration)
  - Gemini CLI has a system-level `/etc/gemini-cli/settings.json` — [Gemini CLI hooks](https://geminicli.com/docs/hooks/)

### Inferences

**Comparison matrix** (each cell is derived from the cited findings in Q1–Q5; "?" = not documented in sources read)

| Harness (status Dec 2026) | Hook mechanism / config | Capture: edits (pre/post) | Capture: reads | Turn boundaries | Transcript available to hooks / on disk | Plans persisted | Inject at session start | Inject on read (with result) | Inject before edit executes | Block / rewrite edit | Org-enforced hooks |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **Claude Code** (v2.1.3xx) | Shell/HTTP/MCP/prompt/agent hooks; `.claude/settings.json`, managed | Yes: Pre/PostToolUse `Edit`/`Write`, `old_string`/`new_string` | Yes: `Read` with `offset`/`limit` | UserPromptSubmit, Stop (`last_assistant_message`) | `transcript_path`; `~/.claude/projects/*/<session>.jsonl`, 30-day default retention | Yes: `~/.claude/plans/`, `permission_mode:"plan"` | Yes (`additionalContext`) | Yes (PostToolUse `additionalContext`, 10k chars) | Only via deny + `permissionDecisionReason`; PreToolUse context lands "next to the tool result" | Yes: deny / `updatedInput` | Yes: `allowManagedHooksOnly`, server-managed settings |
| **Codex CLI** (v0.174.0, 2026-12-04) | Shell hooks, on by default; `hooks.json` / `config.toml` | Yes: `apply_patch` (matchable as `Edit`/`Write`) | Not as a tool; reads go via shell (inferred) | UserPromptSubmit, Stop, `notify` | `transcript_path` ("format not stable"); rollouts `~/.codex/sessions/...jsonl` (community-documented), retention policy not documented | Plan collaboration mode exists; persistence ? | Yes | Partial (would need shell-command parsing) | PreToolUse `additionalContext` supported, placement ?; deny with reason | Yes: deny (no `ask`) | Yes: `requirements.toml`, `allow_managed_hooks_only` |
| **Copilot CLI** | Shell/HTTP hooks; `.github/hooks/*.json` (also cloud agent) | Yes: `edit`/`create` | Yes: `view` | userPromptSubmitted, agentStop | `transcriptPath` on agentStop/preCompact; `~/.copilot/session-state/`, synced to GitHub by default | Plan mode (Jan 2026); file ? | Yes | Yes (postToolUse, 10 KB) | No `additionalContext` on preToolUse; deny + reason only | Yes: deny / `modifiedArgs` (fail-closed on error) | "Policy files" source listed; details ? |
| **Gemini CLI** (legacy since 2026-06-18; API-key users) | Shell hooks in `settings.json` | Yes: BeforeTool/AfterTool | Yes: `read_file` | BeforeAgent/AfterAgent | `transcript_path` | `GEMINI_PLANS_DIR` env suggests plans dir | Yes | Yes (AfterTool) | No (BeforeTool has no context); deny `reason` returned as tool error | Yes: deny / `tool_input` rewrite | System `/etc/gemini-cli/settings.json`; enforcement ? |
| **Antigravity CLI** (successor) | Shell hooks; `.agents/hooks.json`, `~/.gemini/config/hooks.json` | Yes: `write_file`/`edit_file` (`Path`) | Yes: `read_file` | PreInvocation/PostInvocation, Stop | `transcriptPath` (`brain/<id>/.../transcript.jsonl`) | ? (`artifactDirectoryPath` exists) | Yes (`injectSteps`) | Via PostInvocation `injectSteps` (?) | Possibly via PreInvocation `injectSteps` (unverified timing) | Yes: deny / `overwrite` | ? |
| **OpenCode** | In-process TS plugins (`.opencode/plugins/`) | Yes: `tool.execute.before/after` | Yes (tool hooks) | `prompt` session hook, events | Storage path ? | ? | Yes (`context` hook) | Yes (modify result / `context`) | **Yes: `context` hook edits the outgoing model call** | Yes: replace input; `permission.evaluate` deny | ? |
| **Amp** | In-process TS plugins (`.amp/plugins/`, Bun) | Yes: `tool.call`/`tool.result` (local tools only) | Yes (local tools) | `agent.start`/`agent.end` | Threads saved/shared (server-side, inferred) | ? | Yes (`agent.start` message) | Yes (`tool.result` output / `thread.append`) | Via `reject-and-continue` message or `thread.append` | Yes: modify / reject / synthesize | Enterprise controls exist; hook enforcement ? |
| **Goose** (hooks since May 2026) | Shell hooks via `.agents/plugins/*/hooks/hooks.json` | Yes: `AfterFileEdit`, PreToolUse | Yes: `BeforeReadFile` | UserPromptSubmit, Stop | No transcript field | ? | No (not documented) | No (not documented) | No; block only | Block only | ? |
| **Aider** | None | Post hoc via git auto-commits (co-authored-by) | No | No | `.aider.chat.history.md`, `--llm-history-file` | No | Static `--read` files only | No | No | No | No |

**Feasibility verdict for ctx (capture + pre-edit/read-time injection)**
- **Supported today (shell-hook adapter, Claude-Code-like JSON):** Claude Code (reference implementation), Codex CLI, Copilot CLI. Gemini CLI also works but is a legacy target.
  - Caveats: Codex has no read tool, so read-time injection is weak. Copilot has no preToolUse context and fails closed on hook errors.
- **Supported today via a different mechanism (needs a TS plugin or schema adapter):**
  - OpenCode: the best pre-edit injection point (outgoing-call `context` hook).
  - Amp: local tools only.
  - Antigravity CLI: camelCase/PascalCase schema; `injectSteps` timing unverified.
- **Partial (capture only):** Goose. Good read/edit events and blocking, but no documented context injection.
- **Not at all (no hooks):** Aider. Only post-hoc import from git commits and chat-history markdown; injection only via static read-only files.

**Cross-harness design implications for the HLD**
- **Converging hook dialect.** Codex, Copilot (VS Code format), Gemini CLI and Goose all reuse Claude Code's vocabulary: `PreToolUse`/`PostToolUse`/`SessionStart`/`Stop`, `permissionDecision`, `hookSpecificOutput.additionalContext`, exit code 2 = block. Gemini even aliases `CLAUDE_PROJECT_DIR`. A single `ctx hook <event> --harness=X` binary with per-harness input normalisers is the simplest cross-harness path.
- **Edit payload normalisation.** Three edit formats need handling:
  - Claude Code `old_string`/`new_string`
  - Codex `apply_patch` patches
  - Antigravity `Path` plus PascalCase args
- **Snapshot-diffing is harness-agnostic.** ctx's current approach (copy the file around each edit, plus worktree snapshots at turn boundaries) sidesteps most of the edit-format differences. This argues for keeping snapshot-diffing as the canonical capture method and treating tool payloads as hints.
- **Transcripts are the least portable surface.** Formats are undocumented or explicitly unstable (Codex), retention is short (Claude Code: 30 days), and some are vendor-synced (Copilot to GitHub; Amp threads). A team store should prefer what hooks emit (prompt, last assistant message, tool inputs) over transcript parsing.
- **Org rollout path.** Claude Code managed settings and Codex `requirements.toml` can force-install capture hooks fleet-wide. Copilot's `.github/hooks/*.json` is committed in-repo and also runs in the cloud coding agent. Together these are the three realistic levers for making a "whole team on one repo" store populate without per-developer setup.

### Gaps
- No harness except OpenCode documents injecting text into the model context *before* an edit tool executes. Whether Codex PreToolUse `additionalContext` or Antigravity `PreInvocation` achieves this needs hands-on testing.
- OS-support specifics for Antigravity CLI, OpenCode, Goose and Aider were not verified (Claude Code, Codex, Copilot CLI and Amp have documented Windows support).
- MCP client support was confirmed only indirectly:
  - Claude Code: `.mcp.json`
  - Codex: hooks intercept MCP tools
  - Copilot: `mcp-config.json`
  - Gemini: `mcp_context`
  - Amp: MCP page exists
  - OpenCode/Goose/Aider not verified
