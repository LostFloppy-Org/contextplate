# Shared agent context across harnesses

Research from December 2026 on turning per-developer agent context (the reasoning behind agent-written code) into a shared, governed store for one repo, across coding-agent harnesses.

| File | What it holds |
| --- | --- |
| [one-pager.md](one-pager.md) | The design on one page: problem, end-to-end components, options, what an OKF layer changes, risks and next steps |
| [ctx-review.md](ctx-review.md) | Pros, cons, and architectural review of `ctx` against a team-shared, harness-agnostic runtime goal |
| [ctx-hld-lld.md](ctx-hld-lld.md) | High-level and low-level design (HLD/LLD v2) for harness-agnostic `ctx` (Claude + Codex adapters, A3/A4 ladder, CLI + MCP) |
| [ctx-diagrams.md](ctx-diagrams.md) | End-to-end Mermaid diagrams: component topology, data flow & trust boundaries, record lifecycle data shifts, and process flows |
| [ctx-hld-lld.html](ctx-hld-lld.html) | Interactive offline HTML architecture viewer for the `ctx` HLD/LLD v2, flow simulator, package explorer, schemas, and diagrams |
| [ctx-hld-lld-review.md](ctx-hld-lld-review.md) | Review of the HLD/LLD against `ctx-review.md`: blockers, line-cited findings, and rebuttals to send back to the design's author |
| [report.md](report.md) | Full research report: verdict, harness capability matrix, reference architecture, record schema, options A0 to A4, pilot plan |
| [notes/terminal-harness-surfaces.md](notes/terminal-harness-surfaces.md) | Hooks, transcripts and context injection in Claude Code, Codex CLI, Copilot CLI, Gemini/Antigravity CLI, OpenCode, Amp, Aider, Goose |
| [notes/ide-agents-and-standards.md](notes/ide-agents-and-standards.md) | IDE agents (Cursor/Grok Build, VS Code Copilot, Devin Desktop, Cline, Junie, Kiro, Zed) and standards (AGENTS.md, MCP, ACP, Agent Trace, Git AI Standard, OpenTelemetry) |
| [notes/prior-art-and-evidence.md](notes/prior-art-and-evidence.md) | Prior art (Entire, git-ai, Amp threads, Copilot session logs, SpecStory) and evidence for and against the premise |
| [notes/shared-store-architecture.md](notes/shared-store-architecture.md) | Storage, sync, squash-merge attribution and governance options |

Vendor facts change quickly. Each note cites its sources and the date they were checked.
