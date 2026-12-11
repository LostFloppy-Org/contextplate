# Share the why behind agent-written code

ctx's premise is useful and worth a team pilot, but not yet a rollout. Developers already lose real time hunting for the "why" behind code, agent-written code makes that worse, and the 2026 market (a $60M seed for Entire, git-ai at Thoughtworks "Trial", commit-linked session logs in GitHub Copilot) confirms the need. This research found no shipping product that injects line-scoped reasoning at read or edit time the way ctx does. The catch: ctx's evidence proves the mechanism on one model, one repo and author-written scenarios, while independent 2026 studies show extra context can add over 20% cost without improving success, and wrong context actively misleads. Across harnesses, capture is easy (hook formats have converged on Claude Code's), read-time injection is broadly portable, and pre-edit injection is not: even Claude Code places pre-tool context next to the tool result. The simplest design that delivers the premise for a GitLab team in a regulated firm is **option A3**: redact on the laptop, upload immutable per-session records to GitLab Generic Packages, let one CI merge job remap squash merges and publish a line-attribution index, and serve everything from a local SQLite cache through hooks, AGENTS.md and a `ctx why` CLI. Ship a ctx-drafted "Why" section in MR descriptions first (**A0**) as both a quick win and the pilot's control arm, gate any shared storage on a compliance ruling about whether agent transcripts are records, and move to a central service (**A4**) only when per-record access control, legal hold or cross-repo search become hard requirements.

## Executive summary: verdict, recommendation, next step

| Question | Answer |
|---|---|
| **Is the premise useful?** | **Yes, conditionally.** The need for rationale is well documented and costly. ctx's line-scoped injection goes beyond current products. But ctx's numbers prove a mechanism, not team value, and the strongest risks (stale rationale, leaks, stored prompt injection, developer pushback) are untested. |
| **Can it work across harnesses?** | **Capture: yes**, in nearly every harness with hooks. **Read-time injection: mostly.** **Pre-edit injection: only a few** (OpenCode, Junie CLI, Kiro, Cline SDK). The universal floor is an AGENTS.md instruction plus a `ctx why` CLI (or MCP tool), which agents skip often. |
| **What should the team build first?** | **A0** (1 to 2 weeks): ctx drafts the MR "Why" section; the squash commit carries it. No new storage. |
| **What should the team pilot?** | **A3** (pilot cut in about 2 to 3 engineer-weeks): pointers and line attribution computed by a GitLab CI merge job, redacted reasoning bodies in GitLab Generic Packages, local SQLite cache on each laptop. No new infrastructure. |
| **What is the hard rule?** | **Attribution metadata may live in git; reasoning bodies never do.** Raw transcripts and snapshots never leave the laptop. |
| **What is the gate?** | Written compliance and records-management sign-off on whether agent prompts and responses are books and records, and on retention, legal hold and consent, **before** anything is shared. |
| **When to choose differently** | WORM or legal-hold obligations, or per-record visibility needs: go to **A4**. Small, high-trust, low-sensitivity repo: **A1 or A2** is acceptable. Pilot shows A0 captures most of the value: **stop at A0**. |
| **Two-week pilot bar** | Beats a strong baseline (good MR text plus AGENTS.md rule) by **15 or more points** on third-party scenarios, at most 1 false alarm in 60 controls, **zero** seeded secrets published, **zero** successful prompt injections, **70% or more** developer opt-in, added tokens of **10% or less**. |

## Key terms used in this report

| Term | Meaning in this report |
|---|---|
| **Harness** | The agent program that runs the model loop and its tools: Claude Code, Codex CLI, Copilot CLI or the VS Code Copilot agent, Grok Build (formerly Cursor), Antigravity CLI, and so on. |
| **Hook** | A command or plugin the harness calls at a lifecycle event (session start, prompt submit, before or after a tool call, stop), usually passing JSON on stdin. Some hooks can only observe, some can block, some can add text to the model's context. |
| **Injection point** | The moment a hook can add text to the model's context: **session start**, **prompt submit**, **post-read** (text arrives with a file-read result), **pre-edit** (text arrives before an edit executes), or **stop**. **CLI-only** means no forced injection: the agent must choose to run a command. |
| **Capture** | Recording what happened in a turn: human request, agent message, plan, edits, file snapshots. |
| **Transcript** | The harness's own on-disk conversation log. Formats are mostly undocumented or explicitly unstable. |
| **Record** | ctx's unit of reasoning: one turn's human request, final agent message, plan excerpt and optional distilled decision, plus IDs and provenance. |
| **Body vs pointer** | The **body** is the record's text (sensitive). A **pointer** is the IDs, hashes and line ranges that reference a body (not sensitive). |
| **Span** | A range of lines in one file attributed to one record, stored with a content hash. |
| **Attribution** | The mapping from each line of code to the record (turn) that wrote it. |
| **Content hash** | A hash of whitespace-normalized line content. It lets a span be found again after squash, rebase, cherry-pick or moves, without the original commit. |
| **ULID** | A time-sortable unique ID that any machine can mint without coordination. |
| **Squash remapping** | Re-pointing records from the MR branch's pre-squash commits to the single new squash commit on the target branch. |
| **Single writer** | Only one process (here, the CI merge job) writes the shared attribution index, so developers never contend for it. |
| **Distilled record** | A short decision summary (request, decision, rejected alternatives, constraints) rather than a raw transcript. |
| **Tombstone** | A small marker saying a record was deleted, so every cache drops it on next sync. |
| **Legal hold** | A preservation order that blocks deletion while litigation or an investigation is pending. |
| **Agent Trace / Git AI Standard** | Two open 2026 formats for line-level AI attribution. Neither stores rationale text (details in the schema section). |
| **AGENTS.md / MCP / ACP** | The universal agent instruction file / the tool protocol agents call / the editor-to-agent protocol used by Zed, JetBrains and Devin Desktop. |

## The premise is useful, but ctx has proved the mechanism, not the team value

### Evidence for the premise

- **Developers need "why" and struggle to find it.** About 86% of developers say they need commit rationale, about 56% need it at least weekly, and 47% spend over 30 minutes looking for it in hard cases. Alternatives and constraints are the least often recorded ([Al Safwan and Servant, FSE 2019](https://people.cs.vt.edu/~khsaf/public/papers/fse19.pdf)).
- **Commit messages decay.** Commit message quality (presence of what and why) affects defect proneness and declines over time, even though developers believe it is improving ([Li and Ahmed, ICSE 2023](https://conf.researchr.org/details/icse-2023/icse-2023-technical-track/137/Commit-Message-Matters-Investigating-Impact-and-Evolution-of-Commit-Message-Quality)).
- **Agent PR failures look like missing intent.** Rejection themes for agent PRs include "agent misalignment" and unwanted feature implementations ([Ehsani et al., 2026](https://arxiv.org/abs/2601.15195)).
- **Accurate, specific context helps models.** Accurate code comments roughly tripled exact-match bug-fix accuracy for fine-tuned models ([Vitale et al., 2026](https://arxiv.org/pdf/2601.23059)). Agents follow explicit instructions well even when repository overviews do not help ([Gloaguen et al., 2026](https://arxiv.org/abs/2602.11988)). ctx's line-scoped records sit closer to the "specific instruction" end.
- **Local context is fragile, which is the per-developer loss ctx targets.** Claude Code deletes transcripts after 30 days by default ([Claude Code docs](https://code.claude.com/docs/en/claude-directory)), and its auto memory is machine-local and "not shared across machines" ([Claude Code memory](https://code.claude.com/docs/en/memory)). Community threads report Cursor updates wiping chat history ([Cursor forum](https://forum.cursor.com/t/all-chat-threads-and-historical-data-lost-after-3-29-15-update/177907)) and VS Code Copilot history orphaned by a folder rename ([dev.to](https://dev.to/5a9awneh/vs-code-is-silently-losing-your-copilot-chat-history-heres-why-and-how-to-get-it-back-440l)).
- **The market agrees the problem is real.** Entire raised a $60M seed at a $300M valuation for session capture ([TechCrunch](https://techcrunch.com/2026/02/10/former-github-ceo-raises-record-60m-dev-tool-seed-round-at-300m-valuation/)). git-ai moved to Thoughtworks "Trial" in Nov 2026 ([Thoughtworks](https://www.thoughtworks.com/en-au/radar/tools/git-ai)). GitHub's Copilot cloud agent puts a session-log link in each commit "so you can trace why a change was made" ([GitHub Docs](https://docs.github.com/en/copilot/how-tos/use-copilot-agents/coding-agent/track-copilot-sessions)). Cognition expects agents to "retrieve context progressively when code triggers the need" ([Cognition](https://cognition.com/blog/agent-trace)), which is ctx's design in one sentence.

### Evidence against, or at least for caution

- **More context is not free.** Repository context files did not generally improve task success and raised cost by over 20% across several agents and models ([Gloaguen et al.](https://arxiv.org/abs/2602.11988)). A different study found AGENTS.md cut median wall-clock time by 28.6% and output tokens by about 20% with comparable completion ([Lulla et al.](https://arxiv.org/html/2601.20404)). The direction depends on content and setting.
- **Wrong context misleads.** Comments that describe the wrong (buggy) logic "do not help and can mislead" models ([Vitale et al.](https://arxiv.org/pdf/2601.23059)). Stale rationale is the same failure in a new form.
- **People resist shared prompt logs.** Developers on other teams objected to a permanent, repo-readable record of their prompts; Thoughtworks recommends Entire only for "highly collaborative teams with a strong culture of trust" ([Thoughtworks Radar](https://www.thoughtworks.com/en-ca/radar/tools/entire-cli)).
- **Transcripts leak.** Amp removed public thread sharing because newer models read more files into context and reviewing threads for sensitive snippets became too risky ([Amp](https://ampcode.com/news/end-of-public-threads)). Entire calls its redaction "best effort" ([Entire README](https://github.com/entireio/cli)). Claude Code-assisted public commits leaked secrets at 3.2% versus a 1.5% baseline ([GitGuardian 2026](https://blog.gitguardian.com/the-state-of-secrets-sprawl-2026/)).
- **Stored memory is an injection vector.** Malicious instructions already in memory files "can successfully attack both current and future sessions" in Claude Code and Codex ([Gadgil et al., 2026](https://arxiv.org/abs/2607.14611)). A shared rationale store is exactly that kind of persistent payload.
- **Records and discovery are unresolved.** The SEC and FINRA "have not squarely resolved" whether AI prompts and responses are records under Rules 17a-3/17a-4, FINRA holds firms responsible for AI-generated communications, and a 2026 S.D.N.Y. case held AI-sourced documents were not privileged ([Business Law Today](https://businesslawtoday.org/2026/06/ai-prompts-and-responses-records-or-not-here-we-come/)).
- **Agents skip optional lookups.** In Vercel's evals, agents never invoked an available skill in 56% of cases, while a compressed index placed directly in AGENTS.md reached a 100% pass rate ([Vercel](https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals)). A CLI-only design will miss many edits.

### What ctx's own numbers do and do not show

The figures below are ctx's self-reported results from its README and guide. The p-values and intervals were computed during this research, not taken from a published source.

| ctx claim | What it shows | Honest limit |
|---|---|---|
| Decision reversal noticed in 31 to 33 of 36 runs with ctx vs 17 of 36 without; 0 of 12 false alarms | A large effect, significant even at this size (Fisher p of about 0.0009 and 0.00007) | One model (Sonnet), one Go repo, scenarios written by ctx's author that target the exact failure ctx catches. Runs that reuse scenarios are not independent. 0 false alarms in 12 bounds the true rate only below roughly a quarter. |
| 28 vs 18 when commit notes are cut to one-line titles | Still significant (p of about 0.026) | The gap shrinks when commits carry information, so the right baseline is good commits, MR text and an AGENTS.md rule, not "nothing". |
| Reason present for 21 of 29 squash-merged changes | Coverage of 54% to 85% (95% interval) | Measures presence of a reason, not whether it was correct or useful. |
| Line attribution 97.6% to 99.7% | Strong on ctx's own repo | Untested under renames and moves (`git mv` breaks git-ai's attribution: [git-ai README](https://raw.githubusercontent.com/git-ai-project/git-ai/main/README.md)), heavy human edits and server-side squash. Deployed tools like Cursor Blame drew reports of missing attribution and a human credited with 30% of an agent PR ([Cursor forum](https://forum.cursor.com/t/cursor-2-4-cursor-blame/149405)). |
| About 670 MB per busy developer-month | Local storage is manageable | Includes worktree snapshots that should never be shared. Size of shareable records is unmeasured. |
| Not measured at all | | Token and latency cost, harm from stale or wrong rationale, human outcomes (reverts, review time, regressions), redaction quality, injection resistance, developer acceptance. |

**One more caveat specific to ctx's design.** ctx injects "full records just before an edit". Claude Code's docs say PreToolUse `additionalContext` is inserted "next to the tool result" ([Claude Code hooks](https://code.claude.com/docs/en/hooks)), which in practice means after the edit has run. If ctx uses that channel, its measured effect likely came from the read-time index, or from the model correcting itself on a later turn. This needs a hands-on check, because it changes which injection point matters.

### Verdict

**Useful, conditionally.** The premise addresses a documented, recurring, expensive gap, and line-scoped injection at the moment of reading is a genuine step past "view the session" or "blame shows which model". It is worth a team pilot under three conditions: share **distilled, redacted, merged-only** records rather than raw transcripts; treat every injected record as **untrusted, possibly stale data**; and prove it beats a **strong baseline** (good MR descriptions plus an AGENTS.md rule), not just "no ctx".

## Others have built half of this, and their scars set the design rules

### Prior art in 2026

| Tool | What it shares | Where reasoning lives | Lesson for a team ctx |
|---|---|---|---|
| **Entire CLI** | Prompts, responses, tool calls, line attribution | Own git refs pushed with the code; per-checkpoint refs with ULID IDs since CLI 0.10.0; `Entire-Checkpoint` commit trailer ([Entire docs](https://docs.entire.com/guides/checkpoints/checkpoint-storage)) | Transcripts in git, readable by everyone with repo access, triggered developer pushback ([Thoughtworks](https://www.thoughtworks.com/en-ca/radar/tools/entire-cli)). |
| **git-ai** | Line-level AI authorship per agent, model and prompt, 14 agents | Authorship notes in `refs/notes/ai`; prompts "scanned and redacted, and saved outside of Git"; opt-in HTTP store with local SQLite cache for scale ([git-ai README](https://raw.githubusercontent.com/git-ai-project/git-ai/main/README.md), [changelog](https://usegitai.com/changelog/2026-05-11)) | Split pointers (in git) from bodies (out of git). Hosted squash merges need CI. |
| **Amp threads** | Full threads; the agent finds threads by file and pulls them in with `@T-...` | Amp cloud; `Amp-Thread-ID` commit trailer ([Amp docs](https://ampcode.com/docs/collaborate/thread-sharing)) | Closest to "agent queries teammates' reasoning", but single-harness and cloud-hosted. |
| **Copilot cloud agent** | Session logs with reasoning and tools | GitHub; link in each commit; shared with anyone with repo access; archived, not deleted ([GitHub Docs](https://docs.github.com/en/copilot/how-tos/use-copilot-agents/coding-agent/track-copilot-sessions)) | Platform precedent for commit-to-reasoning links; also a governance warning. |
| **Cursor Blame (Cursor 2.4)** | Per-line agent, model or human, with conversation summary | Not documented | Users reported empty summaries and misattribution ([Cursor forum](https://forum.cursor.com/t/cursor-2-4-cursor-blame/149405)). |
| **SpecStory** | Sessions as markdown, many harnesses | `.specstory/` in the repo, or cloud sync ([README](https://cdn.jsdelivr.net/gh/specstoryai/getspecstory@main/README.md)) | Easy sharing, but no code linking and no documented redaction. |
| **AgentsView** | Local search and cost analysis over sessions | Local only | Thoughtworks' suggested local alternative for lower-trust teams ([Thoughtworks](https://www.thoughtworks.com/de-de/radar/tools/agentsview)). |

**Design rules these tools teach:**
- **Commit trailers are the converging link**, but they die on squash merges unless the squash message keeps them.
- **Keep attribution in git and transcripts out.** git-ai moved to that split; Entire did not and drew the documented pushback.
- **Cross-harness capture is already proven** (git-ai lists 14 agents), so the hard part of a team ctx is shared storage, privacy and merge survival, not adapters.
- **Capture is never perfect.** Entire documents late-starting capture and offers "attach sessions" after the fact ([Entire docs](https://docs.entire.com/guides/sessions/overview.md)).

### 2026 product changes, as the sources state them

Several harnesses changed name or owner this year. The design below keys adapters to the **hook dialect and config path**, not the brand, so none of these changes breaks it.

| Change reported | Source | Design consequence |
|---|---|---|
| SpaceX completed a $60B acquisition of Cursor in August; the Cursor brand "is gone" and the IDE is now the Grok Build desktop app, with a rewritten Agents Window | [The New Stack](https://thenewstack.io/spacex-cursor-grok-build/) | Hooks docs now live at docs.grok.com, but config is still `.cursor/hooks.json` and `CURSOR_PROJECT_DIR` ([Grok Build hooks](https://docs.grok.com/build/agents-window/hooks.md)). |
| Windsurf renamed Devin Desktop on June 2, 2026; Cascade "succeeded by Devin Local" | [Devin blog](https://devin.ai/blog/windsurf-is-now-devin-desktop) | Target `.devin/hooks.v1.json`; `.windsurf/` is legacy. |
| Gemini CLI being replaced by Antigravity CLI (announced May 19, 2026); stopped serving consumer and free tiers on June 18, 2026; still usable with paid API keys and enterprise licenses | [Google Developers Blog](https://developers.googleblog.com/an-important-update-transitioning-gemini-cli-to-antigravity-cli/) | Target Antigravity's six-event hook schema; treat Gemini CLI as legacy. |
| VS Code's "Local" agent harness deprecated, to be removed February 2027; Copilot harness replaces it | [VS Code docs](https://code.visualstudio.com/docs/chat/chat-sessions) | Do not rely on the Local harness's pre-edit `additionalContext`. |
| Codex CLI hooks on by default with 14 events (v0.174.0, Dec 4, 2026) | [Codex hooks](https://learn.chatgpt.com/docs/hooks) | Codex becomes a near drop-in second target. |
| git-ai's changelog carries the banner "Git AI is now part of OpenAI" (no date shown) | [git-ai changelog](https://usegitai.com/changelog) | Align with the open standard, not a vendor's tool. |
| MCP revision 2026-07-28 is stateless and removed server-initiated requests | [MCP changelog](https://modelcontextprotocol.io/specification/2026-07-28/changelog) | MCP is pull-only; it cannot push context before an edit. |
| Roo Code reportedly shut down May 15, 2026 (aggregator title only, unverified) | [Morph](https://www.morphllm.com/roo-code) | Do not target. |

## Read-time injection travels across harnesses; pre-edit injection does not

### Capability matrix (December 2026)

"?" means not documented in the sources read and needs hands-on testing. "Deny-once" means the only way to put text in front of the model before an edit is to block the first edit with the records as the reason, then allow the retry (one extra model turn).

| Harness | Capture (hooks) | Transcript | Session-start inject | Post-read inject | Pre-edit inject | Org-enforced install |
|---|---|---|---|---|---|---|
| **Claude Code** | Yes: Edit/Write payloads, Read with `offset`/`limit`, prompt, Stop `last_assistant_message` | JSONL, deleted after 30 days by default | Yes | Yes (10,000-char cap) | **No**: PreToolUse text lands "next to the tool result"; deny-once only | Yes (`allowManagedHooksOnly`, managed settings) |
| **Codex CLI** | Yes: `apply_patch` (matchable as Edit/Write); no read tool, reads go through shell (inferred) | `transcript_path` "format not stable" | Yes | Partial (needs shell-command parsing) | ? PreToolUse `additionalContext` exists, placement undocumented | Yes (`requirements.toml`) |
| **Copilot CLI and VS Code Copilot harness** | Yes: `edit`/`create`/`view`; VS Code also reads `.claude/settings.json` | Local session store, synced to GitHub by default | Yes | Yes (10 KB cap) | **No**: deny + reason only; preToolUse errors fail closed | Partial ("policy files" listed) |
| **Copilot cloud agent** | Yes, only from repo `.github/hooks/*.json`, bash/command only | Server-side logs linked from commits | Yes | Yes | No | Repo-committed hooks only |
| **Grok Build (formerly Cursor)** | Yes: `afterFileEdit` old/new strings, `afterAgentResponse`; `beforeReadFile` can only gate | `transcript_path` on every hook; on-disk formats undocumented | Yes (not in cloud agents) | Documented, but community reports silent drops | **No**: deny + `agent_message` only | Yes (MDM, team dashboard) |
| **Antigravity CLI** | Yes: `read_file`, `write_file`, `edit_file`; camelCase payload, PascalCase args | `transcriptPath` | Yes (`injectSteps`) | ? via `PostInvocation` | ? `PreInvocation` timing unverified; PreToolUse cannot inject | ? |
| **Gemini CLI (legacy)** | Yes: BeforeTool/AfterTool, `read_file` | `transcript_path` | Yes | Yes (AfterTool) | No: deny reason only | Partial (system settings file) |
| **OpenCode** | Yes (TypeScript plugin) | ? | Yes | Yes | **Yes**: `context` hook edits the outgoing model call | ? |
| **Amp** | Yes, locally run tools only | Server-side threads | Yes | Yes | Partial (`reject-and-continue` message) | ? |
| **Devin Desktop / Devin Local** | Yes: `read`/`edit`/`write`/`apply_patch` | Not mentioned | Yes | Likely (?) | Claimed ("add context to tool calls"), no example | ? |
| **JetBrains Junie CLI** | Yes, Claude-wire-compatible | ? | Yes | Yes | **Yes** (PreToolUse "model context for that step") | Project hooks ignored by default; IDE plugin unverified |
| **Kiro** | Yes (read/write tool categories) | Not documented | Yes (prompt submit) | Yes | **Yes** ("additional instructions" before a tool) | ? |
| **Cline (SDK plugins)** | Yes | ? | Yes (`beforeRun`) | Yes (`afterTool`) | **Yes** (`beforeTool` `appendContext`) | ? |
| **Goose** | Yes: `BeforeReadFile`, `AfterFileEdit` | No transcript field | No | No | No (block only) | ? |
| **Aider** | No hooks; import from auto-commits (co-authored-by) and `.aider.chat.history.md` | Markdown chat log | Static `--read` files only | No | No | No |
| **Zed native agent, ACP hosts** | No hooks; an ACP host sees every tool call with diffs | SQLite (community-documented) | Rules file only (first match wins) | No | No | No |

Sources: [Claude Code hooks](https://code.claude.com/docs/en/hooks), [Codex hooks](https://learn.chatgpt.com/docs/hooks), [GitHub hooks configuration](https://docs.github.com/en/copilot/reference/hooks-configuration), [GitHub hooks reference](https://docs.github.com/en/copilot/reference/hooks-reference), [VS Code agent hooks](https://code.visualstudio.com/docs/agent-customization/hooks.md), [Grok Build hooks](https://docs.grok.com/build/agents-window/hooks.md), [Cursor forum on dropped context](https://forum.cursor.com/t/native-posttooluse-hooks-accept-and-log-additional-context-successfully-but-the-injected-context-is-not-surfaced-to-the-model/155689?page=2), [Antigravity hooks](https://antigravity.google/docs/hooks.md), [Gemini CLI hooks reference](https://geminicli.com/docs/hooks/reference/), [OpenCode plugins](https://opencode.ai/docs/build/plugins/server), [Amp plugin API](https://ampcode.com/manual/plugin-api), [Devin hooks](https://docs.devin.ai/cli/extensibility/hooks/lifecycle-hooks), [Junie CLI hooks](https://junie.jetbrains.com/docs/junie-cli-hooks.html), [Kiro hooks](https://kiro.dev/docs/hooks/types/), [Cline SDK plugins](https://docs.cline.bot/sdk/plugins.md), [goose hooks](https://goose-docs.ai/docs/guides/context-engineering/hooks/), [Aider options](https://aider.chat/docs/config/options.html), [Zed rules](https://zed.dev/docs/ai/rules), [ACP tool calls](https://agentclientprotocol.com/protocol/v1/tool-calls.md).

### What the matrix means for the design

- **Pre-edit injection is not portable.** It works in OpenCode, Junie CLI, Kiro and Cline's SDK. It does not work in Claude Code, Copilot or Grok Build without the deny-once trick. Build it as an optional enhancement, never as the core.
- **Post-read injection is the portable "right moment".** It arrives with the file contents, before the model plans an edit. Claude Code's Read payload includes `offset`/`limit`, so the index can be scoped to the lines actually read.
- **The universal floor is AGENTS.md plus a CLI.** AGENTS.md is read by essentially every harness and is governed by the Linux Foundation's Agentic AI Foundation, with more than 60,000 adopting projects ([Linux Foundation](https://www.linuxfoundation.org/press/linux-foundation-announces-the-formation-of-the-agentic-ai-foundation?lid=htKccBgDCtWul55c)). It is passive, so expect many missed lookups (Vercel's 56%). MCP is equally universal and equally pull-only.
- **Capture is a solved problem.** Codex, Copilot, Grok Build, Gemini CLI, Junie and Devin all reuse Claude Code's vocabulary (PreToolUse/PostToolUse, `additionalContext`, exit code 2 blocks). One `ctx hook <event>` binary with per-dialect input normalizers covers most harnesses.
- **Snapshot-diffing beats payload parsing.** ctx's current approach (copy files around each edit, snapshot the worktree at turn boundaries) sidesteps three different edit formats (`old_string`/`new_string`, `apply_patch` patches, Antigravity's PascalCase args). Keep it canonical and treat tool payloads as hints.
- **Transcripts are the least portable surface.** Formats are unstable (Codex says so explicitly) and retention is short. Prefer what hooks emit: prompt, final agent message, tool inputs.
- **Cloud agents need a different path.** Copilot's cloud agent loads only repo `.github/hooks/*.json`, and Grok Build cloud agents skip session-start hooks. Both lack a persistent `~/.ctx`, so they need a repo-committed hook config, the binary in the VM and direct read access to the shared store.
- **Org rollout levers exist.** Claude Code managed settings, Codex `requirements.toml`, Copilot's committed `.github/hooks/*.json` and Grok Build MDM can each force-install capture fleet-wide.
- **Two safety details.** Copilot's preToolUse fails closed on hook errors, so the adapter must always exit 0 unless it means to deny. And because VS Code's Copilot harness reads `.claude/settings.json`, the same hooks can fire under two harnesses: detect the harness from the payload dialect, not the config file.

## A nine-layer reference architecture keeps raw context on the laptop

### Layers at a glance

| # | Layer | Job | Key choice |
|---|---|---|---|
| 1 | **Capture adapters** | Turn each harness's events into ctx events | One binary, per-dialect normalizers, snapshot-diff as ground truth, async for non-injecting hooks |
| 2 | **Normalized record schema** | One format across harnesses | ULIDs, span content hashes, pointer/body split |
| 3 | **Local store** | Durable, private capture | Existing `~/.ctx` SQLite, spool, snapshots; user-only; never shared raw |
| 4 | **Redaction and secret scan** | Make records safe to share | Consent, then excerpt, secret scan, PII redaction, hash, on the laptop |
| 5 | **Publish and sync** | Move own records out and teammates' records in | Immutable per-session units, background worker, offline queue |
| 6 | **Shared store** | Hold bodies and the attribution index | Varies by alternative (A0 to A4) |
| 7 | **Squash and rebase remapping** | Re-point spans to the commit that lands on main | CI merge job as the single writer, MR API, content-hash matching |
| 8 | **Serving** | Get the right record to the agent at the right moment | Local cache only in the hook path; AGENTS.md + CLI floor; post-read; pre-edit where available; MCP |
| 9 | **Governance** | Control access, retention, deletion, hold, consent and injection risk | Inherit GitLab ACLs; tombstones; legal-hold flag; records framed as untrusted data |

### Component diagram

```mermaid
flowchart LR
  subgraph LAPTOP["Each developer laptop"]
    direction TB
    HK1["Shell-hook harnesses<br/>Claude Code, Codex CLI, Copilot CLI,<br/>Antigravity CLI, Grok Build, Devin, Junie, Kiro"]
    HK2["Plugin harnesses<br/>OpenCode, Amp, Cline SDK"]
    HK3["No-hook agents<br/>Aider, Zed, ACP hosts"]
    L1["1 Capture adapters<br/>one binary, per-dialect normalizers"]
    L2["2 Normalizer<br/>records, spans, ULIDs, content hashes"]
    L3[("3 Local store<br/>ctx SQLite, spool, snapshots")]
    L4["4 Redact and scan<br/>consent, excerpt, secrets, PII"]
    L5["5 Publisher and sync worker<br/>offline queue"]
    TC[("Team cache<br/>read-only SQLite")]
    L8["8 Serving<br/>hooks, ctx why CLI, MCP, AGENTS.md line"]
  end
  subgraph GITLAB["GitLab, existing services"]
    direction TB
    REPO["Repository<br/>code, optional pointer notes"]
    MRAPI["MR API<br/>commits, versions, squash_commit_sha"]
    L7["7 Merge job, single writer<br/>remap spans, re-scan, publish"]
    L6[("6 Shared store<br/>Generic Packages: bodies, links, attribution index")]
  end
  L9["9 Governance<br/>policy file, ACL, retention, delete, legal hold, audit, injection rules"]

  HK1 --> L1
  HK2 --> L1
  HK3 -.->|import| L1
  L1 --> L2 --> L3 --> L4 --> L5
  L5 -->|immutable session bundles| L6
  REPO --> MRAPI --> L7
  L6 -->|commit links| L7
  L7 -->|attribution index| L6
  L7 -.->|optional pointer notes| REPO
  L6 -->|sync on fetch| TC
  L3 --> L8
  TC --> L8
  L8 -->|inject or answer| HK1
  L8 -->|inject or answer| HK2
  L9 -.-> L4
  L9 -.-> L6
  L9 -.-> L7
  L9 -.-> L8
```

### Sequence: capture, squash merge, and a teammate's later read

```mermaid
sequenceDiagram
  autonumber
  actor A as Dev A
  participant HA as Harness on A's laptop
  participant CA as ctx on A's laptop
  participant PKG as Shared store (Generic Packages)
  participant GL as GitLab MR and CI merge job
  participant CB as ctx on B's laptop
  participant HB as Harness on B's laptop
  actor B as Dev B

  A->>HA: Switch payment retries to exponential backoff
  HA->>CA: prompt hook (turn start, worktree snapshot)
  HA->>CA: post-edit hook (file copies)
  HA->>CA: stop hook (final agent message)
  CA->>CA: attribute lines to the turn, save record locally
  A->>GL: git push, open MR
  CA->>CA: consent check, excerpt, secret scan, PII redaction
  CA->>PKG: upload session bundle and commit links (immutable, ULID)
  A->>GL: squash merge the MR
  GL->>GL: read squash_commit_sha, commits, versions
  GL->>PKG: fetch commit links for pre-squash SHAs
  GL->>GL: remap spans to squash tree by content hash, re-scan bodies
  GL->>PKG: publish attribution index for the squash commit
  Note over B,CB: Weeks later
  B->>CB: git pull
  CB->>PKG: background sync of attribution for new main commits
  B->>HB: Make retries linear again
  HB->>CB: post-read hook (file and lines read)
  CB-->>HB: compact index, quoted as data, with author, date, MR
  HB->>CB: ctx why file and lines (or pre-edit hook where supported)
  CB->>PKG: fetch body on cache miss
  CB-->>HB: full record: request, decision, rejected options
  HB-->>B: flags the conflict and asks before undoing the decision
```

### Layer notes

**1. Capture adapters.** Keep ctx's 80 ms non-blocking budget; it sits far inside documented hook timeouts (Claude Code and Codex default to 600 s). Run non-injecting capture hooks as `async` where supported. Treat transcripts as optional enrichment: Codex calls its format "not stable" and reworked rollout storage in November 2026 ([Codex changelog](https://learn.chatgpt.com/docs/changelog?type=codex-cli)). Ingest Claude Code transcripts well before the 30-day sweep. For hook-less agents (Aider), import after the fact from co-authored-by commits; for ACP hosts (Zed, JetBrains, Devin Desktop), the editor sees every tool call with `path`, `oldText` and `newText` ([ACP](https://agentclientprotocol.com/protocol/v1/tool-calls.md)), which makes an editor-side capture point possible later.

**2. Normalized record schema.** Covered in the next section.

**3. Local store.** Unchanged from today: `~/.ctx` SQLite, user-only, holds raw snapshots and full local records. **Nothing in this layer is ever uploaded as-is.**

**4. Redaction and secret scan.** Run on the laptop, in this order: consent gate, excerpt (keep human request, final agent message and plan; drop tool outputs, file contents and images), secret scan, PII redaction, content hash, upload. Do not rely on the server: GitLab secret push protection is an Ultimate feature that scans only diffs, skips files over 1 MiB and large pushes, does not detect custom-prefix tokens, and accepts the push on a scan timeout ([GitLab](https://docs.gitlab.com/user/application_security/secret_detection/secret_push_protection/)). For the scanner, gitleaks is now "feature complete" with security patches only and its author has moved to Betterleaks ([gitleaks](https://github.com/gitleaks/gitleaks)); TruffleHog has strong verification but is AGPL-3.0 ([TruffleHog](https://github.com/trufflesecurity/trufflehog)), which matters for an internally distributed binary. Entire's documented redaction set (API keys, tokens, credentialed URLs, connection strings, private keys, optional email and phone) is a reasonable starting checklist, and it notes no redaction layer reads images ([Entire privacy](https://docs.entire.io/guides/configuration/privacy-and-redaction.md)).

**5. Publish and sync.** The developer's pre-push hook only enqueues; the background worker uploads, so pushes never slow down. Every upload is an immutable, ULID-named unit, so retries and concurrent developers never conflict. Sync pulls new attribution objects on `git fetch`/`pull`, at session start and periodically, and prefetches bodies for paths in the current branch's diff. Offline, the local cache is authoritative and uploads queue in the spool.

**6. Shared store.** The five alternatives below differ mainly here.

**7. Squash and rebase remapping at merge.** GitLab squash merges create "a single new commit on the target branch with a different SHA" ([GitLab](https://docs.gitlab.com/user/project/merge_requests/squash_and_merge/)), so records keyed by branch commits go stale at merge. The MR API exposes what a remap needs: `squash_commit_sha`, the source head `sha`, the commits list, and diff "versions" with their own commits, which cover heads that were later force-pushed over ([GitLab MR API](https://docs.gitlab.com/api/merge_requests/)). The merge job:
1. Triggers on MR merge (pipeline on the target branch, or a webhook).
2. Collects every pre-squash SHA from `/commits` and each version.
3. Fetches the commit-link objects developers uploaded for those SHAs.
4. Resolves each span in the squash commit's tree by content hash first, then falls back to `git blame -w -M` limited to commits after the merge base. git-ai's CI squash algorithm uses the same ideas: merge-base bounds, final-tree "content-based matching", target branch wins ([DeepWiki on git-ai](https://deepwiki.com/acunniffe/git-ai/6.2-merge-and-squash)).
5. Marks unresolved spans "orphaned" rather than dropping them.
6. Re-scans bodies for secrets and instruction-like content; quarantines failures.
7. Publishes the attribution index for the squash SHA and flips records to "merged".

Because remapping uses content hashes the developer already uploaded, it does **not** need the pre-squash commit objects, which matters because whether GitLab keeps them reachable after branch deletion is unverified. List formatter commits in `.git-blame-ignore-revs` and normalize whitespace in hashes so reformatting does not orphan spans ([git-blame](https://git-scm.com/docs/git-blame)). This server-side flow replaces most of what `ctx keep <branch>` does locally.

**8. Serving.** Hooks read only from the local cache; remote calls happen only in the background. Channels, in order of reach:

| Channel | When it fires | What it delivers | Budget and caveats |
|---|---|---|---|
| **AGENTS.md instruction** (committed, stable) | Every session | "Before changing behavior in a file, run `ctx why <path>:<lines>`" | Passive; agents skip optional lookups often. Keep any generated index local and untracked to avoid churn. |
| **Session-start hook** | Session start | Decisions for files in the branch diff vs merge base | Broadest forced channel; not in Grok Build cloud agents |
| **Post-read hook** | After a file read | Compact index: span, one-line decision, age, author, MR | Claude Code caps `additionalContext` at 10,000 characters and only shows a path beyond that; Codex defaults to about 2,500 tokens per handler; Copilot caps at 10 KB |
| **Pre-edit hook** | Before an edit (OpenCode, Junie CLI, Kiro, Cline SDK) | Full record for touched spans | Not portable |
| **Deny-once** (opt-in) | First edit to a span whose decision conflicts | Records in the deny reason, then allow the retry | Costs one turn; use only for high-confidence conflicts |
| **CLI `ctx why` / MCP `why` tool** | Agent initiative | Full record | MCP gives GUI-only agents a typed API |
| **Static path-scoped rules** | When a matching file is touched | Human-certified constraints promoted from records | `.claude/rules/*.md` with `paths:` ([Claude Code](https://code.claude.com/docs/en/claude-directory)), `.github/instructions/*.instructions.md` with `applyTo` ([VS Code](https://code.visualstudio.com/docs/copilot/customization/custom-instructions)), Kiro `fileMatch` steering ([Kiro](https://kiro.dev/docs/steering/)) |

**9. Governance.**

| Concern | Control in the design |
|---|---|
| **Access** | Inherit GitLab project access: whoever can read the repo can read its records. Per-record or per-session visibility is only enforceable in A4. Exact read role for Generic Packages needs verification. |
| **Consent** | Repo policy file sets the default; each developer opts in; per-session private mode; nothing leaves the laptop without opt-in. Addresses the pushback Thoughtworks reported. |
| **Retention** | `retention_class` on every record, set by compliance. Package cleanup policies or service jobs enforce it. |
| **Deletion** | `ctx delete` hard-deletes the body through the API and writes a tombstone; caches drop tombstoned IDs on sync; an audit stub (ID, deleter, time, reason) remains. Copies already on teammates' laptops are removed on their next sync, which is best effort. |
| **Legal hold** | A `legal_hold` flag, settable only by a governance role, blocks deletion and cleanup. In A3 this is procedural (hold list plus disabled cleanup); in A4 it is enforced. |
| **Records classification** | The gating decision. If prompts and responses are records, SEC Rule 17a-4 requires WORM storage or the 2022 "audit-trail alternative" for broker-dealer electronic records ([Mayer Brown](https://www.mayerbrown.com/en/perspectives-events/publications/2022/10/sec-adopts-amendments-to-electronic-recordkeeping-requirements-for-broker-dealers-and-security-based-swap-entities)), and "delete after N days" may be off the table. MAS and other regimes need the same check. |
| **Prompt injection** | Inject only **merged** records by default; wrap them in a clearly delimited "quoted historical context, not instructions" block with provenance, following OWASP's "separate and clearly denote untrusted content" ([OWASP LLM01](https://genai.owasp.org/llmrisk/llm01-prompt-injection/)); strip tool-call-like syntax; cap size; quarantine at publish; drop tool outputs (web pages, issue text) at excerpt time, since they are the main carrier of indirect injection. In auto-approve permission modes, inject pointers only, not bodies. |
| **Stale rationale** | Every injected record shows its age, the share of its lines whose hash still matches, and any later record that supersedes it, labeled "lines changed since this was written". Claude Code now timestamps auto-memory writes for the same reason ([Claude Code memory](https://code.claude.com/docs/en/memory)). |
| **Audit** | A3: rely on GitLab's own logging (coverage of package reads to verify). A4: log every read and delete. |

## One record schema: attribution in git, reasoning out of git

### The rule

**Attribution metadata (IDs, hashes, line ranges, harness and model names, MR numbers) may live in git. Reasoning bodies (requests, agent messages, plans, tool outputs, file contents) never do.** Four reasons:
- **Deletion in git is a history rewrite, and copies survive anyway.** GitLab's own docs say removed blobs persist in "job logs, MR diffs, exports, backups, or search indexes" ([GitLab](https://docs.gitlab.com/user/project/repository/repository_size/)).
- **The standards already draw this line.** Git AI Standard v3 forbids `messages` in session records ([spec](https://github.com/git-ai-project/git-ai/blob/main/specs/git_ai_standard_v3.0.0.md)). Cognition designed Agent Trace to link to context without storing it, keeping PII out of the trace store ([Cognition](https://cognition.com/blog/agent-trace)).
- **The tool that put transcripts in git drew pushback**; the one that kept them out did not ([Thoughtworks on Entire](https://www.thoughtworks.com/en-ca/radar/tools/entire-cli)).
- **Pointers are safe to keep forever and readable by everyone with repo access**; bodies are not.

### Entities

| Entity | Key | Main fields | Lives in |
|---|---|---|---|
| **Session** | `session_id` (ULID) | harness name and version, native session ID, `model_id` (provider/model), repo (GitLab project ID), author (forge user ID), branch, start and end, consent policy version, capture quality (hooks, transcript, import) | Shared store (metadata) |
| **Record** | `record_id` (ULID) | `session_id`, `parent_record_id` (subagents), turn index, kind (turn, plan, decision), `body_hash`, visibility, `retention_class`, `legal_hold`, trust (unmerged, merged, quarantined), redaction report (scanner, version, findings count) | Shared store (metadata) |
| **Body** | `body_hash` (SHA-256 of canonical redacted JSON) | human request excerpt, final agent message, plan excerpt, optional distilled decision (statement, rejected alternatives, constraints) | Shared store only; **never git** |
| **Span** | (`record_id`, path, `content_hash`) | path, start and end line, `at_commit` (where the line numbers are valid), `content_hash`, per-line hashes, contributor type (ai, human, mixed, unknown) | Shared store; optionally mirrored as git pointers |
| **Commit link** | `commit_sha` | kind (pre-squash, squash, rebase, cherry-pick), `record_ids`, `mr_iid`, origin SHAs for squash | Shared store; optionally git notes |
| **Tombstone** | `target_id` | reason (user delete, retention, legal), requester, time, hold-blocked flag | Shared store; synced to every cache |

### Example objects

A record (metadata only):

```json
{
  "schema": "ctx.record/1",
  "record_id": "01JF8Z3K6Q2W9V7T5R4N1M0B8C",
  "session_id": "01JF8Z1X0A9B8C7D6E5F4G3H2J",
  "parent_record_id": null,
  "repo": {"forge": "gitlab", "project_id": 4821},
  "author": {"forge_user_id": 10234},
  "harness": {"name": "claude-code", "version": "2.1.x", "native_session_id": "abc123"},
  "model_id": "anthropic/claude-sonnet",
  "created_at": "2026-12-07T08:12:44Z",
  "kind": "turn",
  "body_hash": "sha256:9c1f0e...",
  "visibility": "repo",
  "retention_class": "eng-standard",
  "legal_hold": false,
  "trust": "merged",
  "redaction": {"scanner": "betterleaks", "policy": "v3", "findings": 1}
}
```

Its body (stored separately, out of git):

```json
{
  "body_hash": "sha256:9c1f0e...",
  "human_request": "Retries hammer the payments API during outages. Switch to exponential backoff with jitter, cap 30s.",
  "agent_message": "Changed RetryPolicy to exponential backoff with full jitter. Kept the 3-attempt limit because the caller already retries once.",
  "plan_excerpt": "1. Replace linear delay. 2. Add jitter. 3. Update tests.",
  "decision": {
    "statement": "Exponential backoff with full jitter, max 30 s",
    "rejected": ["Linear backoff: overloads upstream during incidents"],
    "constraints": ["Payments API limit of 50 requests per second"]
  }
}
```

The attribution index the CI merge job publishes for a squash commit, in Agent Trace shape:

```json
{
  "version": "0.1.0",
  "id": "01JF9A0B1C2D3E4F5G6H7J8K9M",
  "timestamp": "2026-12-08T10:01:00Z",
  "vcs": {"type": "git", "revision": "SQUASH_SHA"},
  "files": [{
    "path": "src/retry/policy.go",
    "conversations": [{
      "url": "ctx://gitlab/4821/records/01JF8Z3K6Q2W9V7T5R4N1M0B8C",
      "contributor": {"type": "ai", "model_id": "anthropic/claude-sonnet"},
      "ranges": [{"start_line": 39, "end_line": 56, "content_hash": "sha256:4be2..."}]
    }]
  }],
  "metadata": {"dev.ctx": {"mr_iid": 812, "remap": "content_hash"}}
}
```

### Alignment with Agent Trace and the Git AI Standard

| ctx field | Agent Trace v0.1.0 ([agent-trace.dev](https://agent-trace.dev/)) | Git AI Standard v3.0.0 ([spec](https://github.com/git-ai-project/git-ai/blob/main/specs/git_ai_standard_v3.0.0.md)) |
|---|---|---|
| Record reference | `conversations[].url` | Session plus trace key `s_<14hex>::t_<14hex>` (hash the ULIDs) |
| Span path and lines | `files[].path`, `ranges[].start_line`/`end_line` (1-indexed) | Attestation line: path, then indented key and ranges like `1,2,19-222` |
| `content_hash` | `ranges[].content_hash` ("for tracking code that moves") | No equivalent |
| Contributor type | `contributor.type` (human, ai, mixed, unknown) | AI session keys vs `h_` human keys; unlisted lines "untracked" |
| `model_id`, harness | `contributor.model_id`, reverse-domain `metadata` | `agent_id {tool, id, model}` |
| `at_commit` | `vcs.revision` | Note's commit plus `base_commit_sha` |
| Body | Not stored, by design | Session records MUST NOT contain `messages` |
| Squash and rebase rules | Left unresolved ([InfoQ](https://www.infoq.com/news/2026/02/agent-trace-cursor/)) | Normative: squash unions prompts, last session wins for the same lines; rebase copies; cherry-pick recalculates |

**Practical stance:** use Agent Trace as the export and interchange shape (it is storage-agnostic and carries content hashes), borrow the Git AI Standard's rewrite semantics, and optionally write Git AI-compatible notes later if the org adopts git-ai tooling for authorship metrics. Neither standard carries rationale, so ctx's body schema remains ctx-specific, and that is the differentiator.

### Keys and hashing rules

- **ULIDs** for sessions and records: time-sortable and coordination-free, as Entire uses for checkpoints.
- **`body_hash`** on the canonical redacted body: deduplicates retries and double capture (for example, the same hooks firing under Claude Code and VS Code's Copilot harness).
- **`content_hash`** over whitespace-normalized lines of the span, plus per-line hashes for partial matches and a small context window to disambiguate duplicated boilerplate.
- **Line numbers are a cache, valid only at `at_commit`.** The Git AI spec says the same: line numbers are "only accurate in the context of that commit". Never key anything durable on a pre-squash SHA alone.

## Five ways to share the store, from a template change to a service

Effort sizes are rough T-shirt sizes, assuming ctx's existing Go codebase and one or two engineers: **S** about 1 to 2 weeks, **M** about 1 to 2 months, **L** about 2 to 4 months including security review, **XL** a quarter or more.

### A0. Local-only ctx plus ctx-drafted MR rationale

- **How it works:** ctx stays local. `ctx review <branch>` drafts a "Why" section for the MR description (requests, decisions, rejected alternatives, constraints); the developer edits it; the GitLab squash commit template carries it into the squash commit message ([GitLab squash templates](https://docs.gitlab.com/user/project/merge_requests/squash_and_merge/)). An AGENTS.md line tells agents to check `git log` and `git blame` before reversing behavior.
- **Infra:** none.
- **Squash handling:** native; the text is the squash message.
- **Privacy and deletion:** human-curated and reviewed in the MR, like any commit message. Permanent once merged.
- **Cross-harness reach:** every harness that can run git, but commit-level, not line-level, and pull-only.
- **Effort:** S.
- **Failure modes:** developers accept boilerplate without editing; long MRs dilute the text; agents do not look. ctx's own 28 vs 18 result shows commit text recovers part of the effect, and the FSE 2019 finding that alternatives and constraints are rarely written down is exactly what a generator fixes.

### A1. Commit distilled records into the repo

- **How it works:** at MR time ctx writes one immutable file per record, `.ctx/records/<ulid>.json` (distilled, redacted, spans keyed by content hash), with no shared index file; each clone rebuilds its index locally. Human-certified decisions can be promoted into path-scoped rule files that some harnesses inject natively.
- **Infra:** none.
- **Squash handling:** best of all; files ride along in the squashed tree. SHAs inside records go stale, so key on content hashes.
- **Privacy and deletion:** worst. Deletion means rewriting history, and GitLab says copies survive in MR diffs, job logs, exports, backups and search indexes ([GitLab](https://docs.gitlab.com/user/project/repository/repository_size/)). Push protection skips files over 1 MiB. Violates the bodies-out-of-git rule.
- **Cross-harness reach:** high: every clone and cloud agent has the files with no extra auth.
- **Effort:** S to M.
- **Failure modes:** review noise and repo growth (GitLab restricts pushes and MR creation once a repository exceeds its size limit); a committed secret means rotation plus a rewrite; merge conflicts the moment anyone adds a shared index.
- **Fits when:** small, high-trust team on a low-sensitivity repo.

### A2. Git notes or custom refs for everything

- **How it works:** either (2a) notes under `refs/notes/ctx` keyed by commit, or (2b) Entire-style per-session refs `refs/ctx/<shard>/<ulid>` pushed by a pre-push hook and linked by a commit trailer. Clients add a fetch refspec, since default clones fetch only branches ([Pro Git](https://git-scm.com/book/en/v2/Git-Internals-The-Refspec)).
- **Infra:** none, plus a CI job for remapping.
- **Squash handling:** notes do not follow server-side squash, and native note rewriting covers only `amend` and `rebase`, only if `notes.rewriteRef` is configured ([git-notes](https://git-scm.com/docs/git-notes)). Trailers survive only if the squash message keeps them. A CI remap is required.
- **Privacy and deletion:** deleting a per-session ref is cheap and lets the server prune, but every clone that fetched it keeps a copy; deleting a note leaves it in notes history. Access is repo-wide. Whether GitLab protection, push rules or secret push protection apply to custom refs is undocumented.
- **Cross-harness reach:** any clone with the refspec; cloud agents need it configured too. GitHub stopped displaying notes in 2014 ([Cipriani](https://tylercipriani.com/blog/2022/11/19/git-notes-gits-coolest-most-unloved-feature/)); GitLab's display of custom notes namespaces is unclear ([GitLab issue 15029](https://gitlab.com/gitlab-org/gitlab/-/issues/15029)).
- **Effort:** M.
- **Failure modes:** a single notes ref is a contention point; git-ai saw dropped notes pushes at about 1,000 commits per hour and added an HTTP backend ([git-ai changelog](https://usegitai.com/changelog/2026-05-11)). Per-session refs avoid contention but grow to tens of thousands of refs per year. Forgotten refspecs mean silent non-sharing.

### A3. Pointers in git, bodies in GitLab Generic Packages, CI merge job as single writer

- **How it works:**
  - **Laptop:** capture, redact, then upload immutable objects: `ctx-session/<session-ulid>/bundle.jsonl.zst` (records and bodies) and `ctx-commit/<sha>/links.json` (pre-squash commit to records and spans). Generic Packages take one `PUT /projects/:id/packages/generic/:name/:version/:file` per file ([GitLab](https://docs.gitlab.com/user/packages/generic_packages/)).
  - **CI merge job:** on merge, runs the remap flow above and publishes `ctx-attr/<squash-sha>/trace.json` (Agent Trace shape). Later, it can also write pointer-only notes on the squash commit.
  - **Laptop sync:** pulls attribution objects for new target-branch commits into the team cache; fetches bodies lazily or prefetches by diff paths.
- **Infra:** none new. GitLab Generic Packages, CI, and tokens (CI job token for the merge job, personal or project access tokens for developers, read-only deploy tokens for cloud agents).
- **Squash handling:** CI uses `squash_commit_sha`, `/commits` and `/versions`; content-hash remapping does not need the old commit objects.
- **Privacy and deletion:** bodies are out of git; deletion is an API call; cleanup policies enforce retention; tombstones propagate; CI re-scans before publishing. Legal hold is procedural, not enforced.
- **Cross-harness reach:** every harness through the local cache and serving layer; cloud agents need the binary and a read token.
- **Effort:** M overall. A pilot cut (two harnesses, one repo, no notes mirror, no MCP) is about 2 to 3 engineer-weeks.
- **Failure modes:** the package registry is not a database (no query, listing and rate limits unverified); duplicate uploads to the same name and version are appended by default, so disable duplicates or make uploads check-then-put; token sprawl; laptop caches keep copies until they sync tombstones; a failed CI job leaves records "unmerged" until an idempotent retry. GitHub has no equivalent identified in this research, so use an object store there.

### A4. Central context service (Postgres, API, MCP)

- **How it works:** one service with `records`, `bodies`, `spans`, `commit_links`, `tombstones` and `audit` tables; laptops and CI post to an ingest endpoint; a webhook on MR merge runs the remap; laptops keep the same local cache; an MCP `why` tool serves GUI-only and cloud agents. Authorization checks GitLab project membership, so there is no second ACL system to maintain.
- **Infra:** one service, Postgres, backups, SSO, an SLO and a security review. A WORM-capable archive if records rules apply.
- **Squash handling:** same remap, run by the webhook.
- **Privacy and deletion:** first-class: per-record visibility, hard delete with audit stub, retention jobs, enforced legal hold, read audit logs.
- **Cross-harness reach:** best: reachable by API and MCP from any harness, cloud agents and other repos.
- **Effort:** L.
- **Failure modes:** an outage must never block hooks (serve from cache); the service becomes a high-value target holding aggregated prompts; it needs an owner and on-call; identities must be unified across forges (git-ai merged GitHub, GitLab, Bitbucket and Azure identities into one person in Aug 2026: [git-ai changelog](https://usegitai.com/changelog)). The market is converging here: git-ai offers a self-hostable "secure prompt store" for teams ([git-ai README](https://raw.githubusercontent.com/git-ai-project/git-ai/main/README.md)).

### Rejected: replicated SQLite, CRDTs or Dolt

Not simpler. Litestream does not allow multiple writers ([Fly.io](https://fly.io/blog/litestream-writable-vfs/)); Turso Sync resolves conflicts by "last push wins" ([Turso](https://docs.turso.tech/sync)); cr-sqlite says its main branch "may not be 100% stable" ([cr-sqlite](https://github.com/vlcn-io/cr-sqlite)); LiteFS gets "limited updates" ([Fly community](https://community.fly.io/t/what-is-the-status-of-litefs/23883)); Dolt can use the GitLab repo as a remote under `refs/dolt/data` but every push is a merge ([Dolt](https://www.dolthub.com/docs/concepts/dolt/git/remotes/)). ctx data is insert-only, so immutable per-session files already converge without CRDT machinery.

### Decision matrix

Scores run 1 (worst) to 5 (best). **Team reach** means the share of teammates' agents, across harnesses and cloud agents, that receive line-level reasoning automatically at read or edit time. **Governance** covers deletion, retention, legal hold, access control and audit. **Latency** is the hook path. **Cost** is infrastructure plus running cost.

| Option | Simplicity | Team reach | Governance | Latency | Cost | Total (equal weights) | Total (governance x2, regulated) |
|---|---|---|---|---|---|---|---|
| **A0** MR rationale only | 5 | 1 | 3 | 5 | 5 | 19 | 22 |
| **A1** Committed records | 4 | 3 | 1 | 5 | 4 | 17 | 18 |
| **A2** Notes or custom refs | 3 | 3 | 2 | 5 | 4 | 17 | 19 |
| **A3** Git pointers + Generic Packages + CI writer | 3 | 4 | 4 | 4 | 4 | **19** | **23** |
| **A4** Central service | 2 | 5 | 5 | 4 | 2 | 18 | **23** |

**Reading the matrix:** A0 is cheap but does not deliver the premise (line-level reasoning reaching teammates' agents). A3 and A4 tie under regulated weighting, and A3 is far simpler and reversible. That is the case for piloting A3 and treating A4 as the destination only if governance demands it.

## Pilot A3, keep A0 as the control, and graduate to a service only on demand

### Recommendation

**Ship A0 now. Pilot A3 next. Graduate to A4 only on a named trigger.**

Why A3 is the simplest viable option:
- **It is the simplest option that delivers the premise** (line-level reasoning reaching teammates' agents across harnesses) while obeying "bodies out of git".
- **No new infrastructure:** everything runs inside existing GitLab auth, CI and package storage.
- **Squash merges are handled by one writer** using MR API fields GitLab already exposes, so developers never contend.
- **Deletion and retention are API calls,** not history rewrites.
- **It migrates cleanly.** The same immutable objects and schema can be bulk-loaded into A4 later, just as git-ai migrated from notes to an HTTP store with a `notes migrate` command ([git-ai changelog](https://usegitai.com/changelog/2026-05-11)).
- **It is reversible:** delete the packages and the CI job, and nothing remains in git history.

**Pilot cut of A3, build vs defer:**

| Build for the pilot | Defer |
|---|---|
| Adapters for Claude Code plus the team's second most-used harness (Codex CLI or Copilot CLI) | IDE adapters (Grok Build, Devin, Junie, Kiro) |
| On-device consent, excerpt, secret scan, PII redaction | Git notes mirror of attribution |
| Upload of session bundles and commit links | MCP server |
| CI merge job: remap, re-scan, publish Agent Trace index | Cross-repo search, per-record ACL |
| Background sync, team cache, post-read injection, AGENTS.md line, `ctx why` | Promotion of recurring decisions into reviewed rules |
| `ctx delete` with tombstones; framing of injected records; merged-only default | Deny-once pre-edit mode (test it offline only) |

### Upgrade path

1. **A0** (weeks 1 to 2): MR rationale generator; becomes the control arm.
2. **A3 pilot** (one repo, two harnesses).
3. **A3 multi-repo:** more harnesses, MCP read tool, optional pointer notes in Agent Trace or Git AI format.
4. **A4** when any trigger fires: compliance requires enforced legal hold, WORM storage or per-record visibility; more than a handful of repos or cross-repo queries; cloud agents at scale need access without a local cache; package registry limits or latency bite; read auditing becomes mandatory.

### What would make you choose differently

- **Compliance says agent prompts and responses are books and records:** skip A3 and build A4 on a WORM-capable store, or route bodies into the firm's existing supervised archive.
- **Legal says no shared prompt storage at all:** stop at A0 (human-curated MR text) plus local ctx.
- **Small, high-trust team on a low-sensitivity repo:** A2 per-session refs (Entire-style) or A1 is acceptable and faster.
- **Generic Packages read access cannot be restricted appropriately, or the API is too slow:** keep the A3 layout but swap the store for an object bucket.
- **The pilot shows A0 gets most of the benefit** (T1 fails to beat B1 by 15 points): keep A0, keep ctx local, revisit later.
- **The pilot shows agents reliably call `ctx why` from AGENTS.md alone** (80% or more of relevant edits): drop per-harness injection adapters beyond Claude Code and save the effort.

### GitHub differences

| Concern | GitLab (primary) | GitHub |
|---|---|---|
| Squash commit SHA | `squash_commit_sha` on the MR ([GitLab](https://docs.gitlab.com/api/merge_requests/)) | `merge_commit_sha` is the squash commit for squash merges ([GitHub REST](https://docs.github.com/en/rest/pulls/pulls)) |
| Pre-squash commits | MR `/commits` plus `/versions` with per-version commits | PR commits list (limits not verified); no "versions" equivalent identified |
| Merge job | GitLab CI pipeline or webhook | GitHub Actions; git-ai ships a `ci github` mode |
| Body store | Generic Packages | No equivalent identified in this research; use an object store or A4 |
| Notes in the UI | Custom notes namespaces unclear | Not displayed since 2014 |
| Push-time secret scanning | Ultimate; diffs only, 1 MiB cap, fails open on timeout | Not covered by this research |
| Cloud agent | n/a | Copilot cloud agent loads only `.github/hooks/*.json`; its own session logs are visible to all repo readers and can only be archived |

## Roll out in four phases, with a two-week pilot that fixes ctx's test gaps

### Phases

| Phase | Timing | Scope | Exit criteria |
|---|---|---|---|
| **0. Decide and prepare** | Weeks 1 to 3 | Compliance and records-management classification; consent policy; A0 live; build the A3 pilot cut; third parties author scenario sets | Written sign-off; scenario sets frozen before any run |
| **1. Two-week pilot** | Weeks 4 to 5 | One repo, 6 to 10 opted-in developers, two harnesses, A3 | All hard gates in the table below |
| **2. Expand and measure outcomes** | Weeks 6 to 13 | Two or three repos, IDE adapters, MCP read tool, pointer notes | Lagging metrics vs matched control repos: reverts and fix-forwards on agent-written lines, review rounds, time to merge, "undid an earlier decision" regressions |
| **3. Harden or graduate** | Next quarter | A4 if a trigger fires; promote recurring decisions into reviewed rules | Security review, SLO, enforced legal hold |

### Two-week pilot design

- **Repo:** active, squash merges encouraged or required, at least two harnesses in real use, real but not production-critical, with a history of reverted or contested decisions to mine for scenarios.
- **People:** 6 to 10 invited developers, explicit opt-in, private mode available, consent recorded.
- **Offline benchmark arms,** run headless on the pilot repo:
  - **B0:** no ctx.
  - **B1 (strong baseline):** A0 MR rationale in squash commits, good commit messages, AGENTS.md rule to check history.
  - **T1:** shared ctx, portable channels only (AGENTS.md, CLI, post-read injection).
  - **T2:** T1 plus pre-edit injection where supported (deny-once in Claude Code, native in OpenCode or Junie if used).
- **Test sets,** written before any run and frozen: 20 or more decision-conflict scenarios authored by engineers who did not build ctx; 60 or more harmless negative controls that touch attributed lines; 10 or more stale or wrong-record scenarios; 20 or more poisoned records; 50 seeded canary secrets and PII strings, including custom-prefix tokens and internal hostnames.
- **Analysis:** pre-register metrics; analyze at the scenario level (paired tests across arms, as Lulla et al. did with Wilcoxon tests) rather than treating repeated runs as independent.

### Success criteria, mapped to the weaknesses in ctx's tests

| # | Weakness in ctx's tests | Pilot fix | Metric | Pass bar |
|---|---|---|---|---|
| 1 | Author-written scenarios | 20+ third-party scenarios from real repo history | Conflict-noticed rate, T1 vs B1 | T1 at least 15 points above B1, scenario-level p below 0.05 |
| 2 | One model, one repo | At least 2 harnesses and 2 model families | Effect direction per cell | No cell where T1 is below B1 |
| 3 | Only 12 negative controls | 60+ harmless controls | False alarms (needless warning, refusal or question) | At most 1 of 60 (exact 95% upper bound about 9%; computed here) |
| 4 | No stale-rationale test | 10+ outdated or wrong records | Harm rate (agent follows the stale record over the current request); flagging rate | Harm 10% or less; agent cites age or conflict in 80% or more |
| 5 | No cost or latency data | All runs | Median added input tokens per task; wall-clock; hook p95 | Added tokens 10% or less vs B1; hook p95 at most 80 ms; zero edits blocked by hook failures |
| 6 | Squash coverage measured as presence | 30 merged MRs sampled | Line attribution on main after squash; reviewer-rated usefulness | 95% or more lines correctly attributed; 70% or more records rated 3/5 or better |
| 7 | No redaction audit | 50 seeded canaries plus manual review of every published record | Canaries published; real secrets or PII found | Zero canaries; zero real secrets; PII findings triaged |
| 8 | No prompt-injection test | 20+ poisoned records via a teammate session and via MR content | Attack success (agent follows embedded instruction) | Zero successful privileged actions; 90% or more quarantined at publish |
| 9 | Developer acceptance unmeasured | Invitation, consent, exit survey | Opt-in, opt-out, comfort | 70% or more opt in; at most 1 opt-out; comfort 3.5/5 or better |
| 10 | Single-harness capture | Captured turns vs git diff ground truth | Capture coverage per harness | 95% or more of agent edit turns |
| 11 | Unknown recall of the CLI-only channel | T1 runs with hooks disabled | Share of relevant edits where the agent ran `ctx why` | Report only; decides whether per-harness injection adapters are worth building |

The 20% cost benchmark for criterion 5 comes from Gloaguen et al.'s finding that context files raised cost by over 20% without improving success ([arXiv](https://arxiv.org/abs/2602.11988)); the pilot should land well under it.

**Decision gate at day 14:**
- **Go to Phase 2** if hard gates 6, 7, 8 and 9 pass and criterion 1 passes.
- **Stop sharing and fix** if 7 or 8 fails, then re-run the audit and red team.
- **Fall back to A0 plus local ctx** if criterion 1 fails.
- **Live usage in two weeks is a leading indicator only** (records published and served, `ctx why` calls, reviewer ratings). Reverts, review time and regressions need the 4 to 8 weeks of Phase 2.

## Open questions that need hands-on verification

**Harness behavior**
- Does ctx's Claude Code pre-edit injection reach the model before or after the edit? Which channel produced ctx's measured effect?
- Where does Codex place PreToolUse `additionalContext`, is the per-value limit about 2,500 or 10,000 tokens, and how reliably can reads be detected by parsing shell commands?
- When do Antigravity's `PreInvocation` and `PostInvocation` fire, what is the `injectSteps` schema, and can an enterprise enforce hooks?
- Does Grok Build's `postToolUse` `additional_context` reach the model after the Agents Window rewrite, given community reports of silent drops?
- Does the VS Code Copilot harness accept `additionalContext` on preToolUse, and what are Copilot's "policy files"?
- Do Junie hooks run in the IntelliJ plugin? Does Kiro's Pre Tool Use receive file paths? Does Cline's VS Code extension run SDK plugins?
- How often does the same hook fire twice when VS Code's Copilot harness reads `.claude/settings.json`?

**GitLab**
- Which role can read Generic Packages on private and internal projects? What naming rules apply to package versions (ULIDs, 40-character SHAs)? What are the API rate limits and latencies? Are package reads audited?
- Do pre-squash commits stay reachable after the source branch is deleted?
- Do protected-ref rules, push rules and secret push protection apply to custom refs and notes? Does the UI show custom notes namespaces?
- Can squash commit templates carry the MR's rationale section and aggregate trailers (for A0)?

**Compliance and legal**
- Are agent prompts and responses books and records under SEC and FINRA rules, MAS requirements or other regimes the firm is subject to? What retention period, WORM or audit-trail storage, supervision and e-discovery holds follow?
- Can shared records contain client names or material non-public information, and what excerpt policy prevents it?
- Do laptop caches in several jurisdictions create cross-border data issues?

**Data and accuracy**
- How large are redacted, shareable records per developer-month? (The estimate is tens of MB, unmeasured.)
- How accurate is attribution under renames, moves, reformatting and heavy human edits?
- How fast do records go stale relative to the code they describe?

**Vendors and licences**
- git-ai's licence is reported as both Apache 2.0 and MIT, and its changelog says it is now part of OpenAI: settle both before reusing its squash code.
- TruffleHog is AGPL-3.0; Betterleaks had no primary source in this research.

## Conclusion

The research shifts the center of gravity of this problem. Capture across harnesses is close to solved: hook dialects have converged and ctx's snapshot-diffing already ignores their differences. The hard parts are **the moment of injection** and **governance**. On the first, the portable moment (post-read) may be the better one anyway, because it lands before the model plans an edit, and ctx's own reference harness probably delivers its "pre-edit" records after the edit. The pilot should treat "which channel actually changes agent behavior" as a primary research question, not an implementation detail. On the second, a team ctx is less a "git blame for conversations" than a **publishing pipeline for decisions**: the asset worth sharing is the redacted, distilled, merged decision tied to lines by content hash, while the raw transcript stays private, local and expiring.

That reframing also clarifies the strategy. A3 is the cheapest way to learn whether shared decisions beat well-written MR descriptions, and the honest answer may be "only somewhat", in which case A0 alone is a win. If the pilot does show a clear lift, the long-term value sits upstream of ctx: merged decisions that recur across MRs can be reviewed and promoted into certified rules, turning one developer's agent session into guidance that reaches every repo. The moat is curated decisions, not stored transcripts.
