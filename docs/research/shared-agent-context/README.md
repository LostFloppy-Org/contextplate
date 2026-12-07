# Shared agent context across harnesses

Research from December 2026 on turning per-developer agent context (the reasoning behind agent-written code) into a shared, governed store for one repo, across coding-agent harnesses.

| File | What it holds |
| --- | --- |
| [one-pager.md](one-pager.md) | The design on one page: problem, end-to-end components, options, what an OKF layer changes, risks and next steps |
| [report.md](report.md) | Full research report: verdict, harness capability matrix, reference architecture, record schema, options A0 to A4, pilot plan |
| [notes/terminal-harness-surfaces.md](notes/terminal-harness-surfaces.md) | Hooks, transcripts and context injection in Claude Code, Codex CLI, Copilot CLI, Gemini/Antigravity CLI, OpenCode, Amp, Aider, Goose |
| [notes/ide-agents-and-standards.md](notes/ide-agents-and-standards.md) | IDE agents (Cursor/Grok Build, VS Code Copilot, Devin Desktop, Cline, Junie, Kiro, Zed) and standards (AGENTS.md, MCP, ACP, Agent Trace, Git AI Standard, OpenTelemetry) |
| [notes/prior-art-and-evidence.md](notes/prior-art-and-evidence.md) | Prior art (Entire, git-ai, Amp threads, Copilot session logs, SpecStory) and evidence for and against the premise |
| [notes/shared-store-architecture.md](notes/shared-store-architecture.md) | Storage, sync, squash-merge attribution and governance options |

Vendor facts change quickly. Each note cites its sources and the date they were checked.
