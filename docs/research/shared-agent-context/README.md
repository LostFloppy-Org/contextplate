# Shared agent context across harnesses

Research and design from December 2026 on keeping the reasoning behind agent-written code and sharing it with every agent on a repo, across coding-agent harnesses.

## Current design

| File | What it holds |
| --- | --- |
| [one-pager.md](one-pager.md) | The design on one page: problem, how it works, what is left out, where it runs, risks, pilot bar, next steps |
| [architecture.md](architecture.md) | Full architecture: components, record schema and validation, Stop-hook gate, per-line lineage compaction, serve rules, AWS deployment, data inventory, data flows, rollout, risks |
| [architecture.html](architecture.html) | Offline rendered copy of the architecture (inline SVG, no CDN) |
| [implementation-plan.md](implementation-plan.md) | Revised gates, proposed design changes, pilot criteria and original inline comments |
| [m1-one-shot-spec.md](m1-one-shot-spec.md) | Feasibility probes and conditional capture build contract |
| [implementation-plan-review.md](implementation-plan-review.md) | Independent review synthesis. Line numbers refer to the original draft |

## Research notes (still current)

| File | What it holds |
| --- | --- |
| [notes/terminal-harness-surfaces.md](notes/terminal-harness-surfaces.md) | Hooks, transcripts and context injection in Claude Code, Codex CLI, Copilot CLI, Gemini/Antigravity CLI, OpenCode, Amp, Aider, Goose |
| [notes/ide-agents-and-standards.md](notes/ide-agents-and-standards.md) | IDE agents (Cursor/Grok Build, VS Code Copilot, Devin Desktop, Cline, Junie, Kiro, Zed) and standards (AGENTS.md, MCP, ACP, Agent Trace, Git AI Standard, OpenTelemetry) |
| [notes/prior-art-and-evidence.md](notes/prior-art-and-evidence.md) | Prior art (Entire, git-ai, Amp threads, Copilot session logs, SpecStory) and evidence for and against the premise |
| [notes/shared-store-architecture.md](notes/shared-store-architecture.md) | Storage, sync, squash-merge attribution and governance options |

Vendor facts change quickly. Each note cites its sources and the date they were checked.

## Legacy (superseded, do not use)

Files prefixed `__legacy__ignore_` describe earlier designs that copied prompt excerpts, relied on human review, or stored decision text in git. They are kept for history only.

| File | What it was |
| --- | --- |
| [__legacy__ignore_one-pager.md](__legacy__ignore_one-pager.md) | First one-pager (7 Dec 2026), with the OKF layer and options A0 to A4 |
| [__legacy__ignore_report.md](__legacy__ignore_report.md) | First research report and reference architecture |
| [__legacy__ignore_ctx-review.md](__legacy__ignore_ctx-review.md) | Review of the local `ctx` prototype |
| [__legacy__ignore_ctx-hld-lld.md](__legacy__ignore_ctx-hld-lld.md) | HLD/LLD v2 (prompt-excerpt capture) |
| [__legacy__ignore_ctx-hld-lld.html](__legacy__ignore_ctx-hld-lld.html) | HTML viewer for HLD/LLD v2 |
| [__legacy__ignore_ctx-diagrams.md](__legacy__ignore_ctx-diagrams.md) | Diagrams for HLD/LLD v2 |
| [__legacy__ignore_ctx-hld-lld-review.md](__legacy__ignore_ctx-hld-lld-review.md) | Review of HLD/LLD v1 |
