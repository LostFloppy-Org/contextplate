# Review of `ctx`: Local Line-Level Rationale Capture vs. Team-Scale Agent Runtime

11 Dec 2026

Target goal: build a **repo-aware, harness-agnostic code context system** that scales to share design rationale across teams at agent runtime.

## Executive Verdict

`ctx` (a zero-dependency Go CLI using Claude Code hooks, git object-store worktree snapshots, and local SQLite) is a **strong local prototype** with the right core engineering bet: **worktree-snapshot line attribution + zero-LLM, two-tier progressive disclosure**.

However, as built (local `~/.ctx` SQLite, Linux-only, Claude Code hooks and transcripts, verbatim prompt storage), it **cannot scale directly into a harness-agnostic, team-shared runtime**. Treat `ctx` as a **reference design for the local capture and attribution engine**, not the team architecture. Keep its deterministic attribution and latency discipline; redesign capture adapters, redaction and security, merge-time remapping, and shared storage around team and compliance boundaries.

---

## Pros (Backed by Research and Industry Practice)

- **Targets the highest-friction knowledge gap ("why").** Empirical software engineering research (Ko, DeLine & Venolia, ICSE 2007, *Information Needs in Collocated Software Development Teams*) found that design rationale (*"why was this code written this way?"*) is among the hardest and most frequently deferred developer information needs. Modern squash-merge workflows and 30-day agent chat retention worsen this loss; `ctx`'s measurement that 21 of 29 post-squash changes lacked rationale in git matches real-world team pain.
- **Just-in-time, line-scoped serving avoids context bloat.** Research from ETH Zurich and LogicStar.ai (Gloaguen et al., [arXiv:2602.11988](https://arxiv.org/abs/2602.11988), 2026) showed that broad repository-level context files increase coding-agent inference cost by **over 20%** without improving task success rates, often causing over-exploration. `ctx`'s two-tier progressive disclosure (compact index on file read, full rationale only for lines being edited) directly counters context bloat.
- **Push delivery solves the "agents don't ask" problem.** Even when history tools exist, agents fail to query them reliably (`ctx`'s tests noted agents checked history in at most 2 of 3 tries when left to pull). Automatic hook injection closes that recall gap without relying on model discipline.
- **Deterministic, language-agnostic, low-overhead runtime.** Single static Go binary (`CGO_ENABLED=0`), zero LLM calls, git object-store snapshots, <1 ms typical / <25 ms p99 / 80 ms hard timeout, fail-open design, and 97.6% to 99.7% line attribution across Go and Java with no AST parser maintenance.
- **Multi-repo session tracking and plan capture.** Real engineering tasks routinely span multiple repos (`ctx`'s Java trace jumped from 7.3% to 64.5% attributed lines once sibling repos were enabled), and capturing ephemeral plan-mode outputs and spec files preserves architectural intent that never reaches commit history.

---

## Cons and Scaling Risks

1. **Tightly coupled to one harness, one OS, and one laptop.**
   `ctx` hardcodes Claude Code's hook lifecycle, Claude Code's local transcript format, Linux, and a private `~/.ctx` SQLite database. Scaling across a team using Cursor, Copilot, Codex, Gemini CLI, and Claude Code on macOS, Windows, and VDI requires decoupling into a harness-neutral event and transcript adapter layer.
2. **Pre-edit context injection is not universally portable.**
   `ctx` relies on injecting full rationale just before an edit (`PreToolUse`). Across harnesses, pre-edit hooks either do not exist, cannot inject model-visible context, or attach output after the tool decision. Post-read injection plus an MCP/CLI fallback (`ctx why`) is the only truly harness-agnostic serving contract today.
3. **Verbatim transcript sharing creates security, privacy, and compliance risks.**
   - **Secret and PII leakage:** Raw developer prompts and agent replies frequently contain credentials, internal hostnames, client identifiers, or pasted logs. Sharing them across a team without stripping tool outputs and running multi-stage redaction is unacceptable in regulated environments.
   - **Indirect prompt injection:** Injecting stored text from another developer's past session directly into an agent's runtime turns shared rationale into an untrusted prompt-injection vector. Shared records must be gated (merged-only by default) and framed as untrusted, dated metadata.
   - **Developer trust and regulatory posture:** Industry adoption of session-capture tools has repeatedly hit developer pushback when prompt logging feels like surveillance. In regulated firms, shared prompts and responses may also trigger books-and-records, retention, and legal-hold obligations.
4. **Line attribution breaks across team merge workflows and formatters.**
   - **Server-side squash merges and rebases** break local snapshot-to-commit lineage unless a CI job remaps pre-squash records onto the merged commit by content hash.
   - **Auto-formatters and code generators** degrade line matching (`ctx`'s own 6-project test dropped from 99.3% to 97.6% due to one reformatted file, and script-generated code is unattributed).
5. **Storage growth, staleness, and unproven real-world ROI.**
   - **Storage:** Roughly 670 MB/month per heavy user (driven by worktree snapshots and raw transcripts) scales poorly if synced naively. Raw snapshots must stay strictly local; only compact, redacted decision bundles should be published.
   - **Staleness and negative transfer:** Old rationale attached to heavily refactored code can mislead an agent into preserving dead workarounds. Records need age, code-drift score, and explicit supersession or retirement.
   - **Eval limitations:** As the author candidly notes, the 31 to 33/36 vs 17/36 benchmark used one Go repo, one model (Sonnet), and author-written prompts that knew which decisions were hidden. Real-world team impact against a strong baseline (good PR descriptions + minimal `AGENTS.md`) remains unproven.

---

## Architectural Implications for a Team-Scale, Harness-Agnostic System

| Layer | Keep from `ctx` | Change for Team-Scale, Harness-Agnostic Runtime |
| --- | --- | --- |
| **Capture** | Static Go binary, 80 ms fail-open spool, worktree snapshots | Pluggable per-harness hook and transcript adapters (Claude, Cursor, Copilot, Codex, Gemini); cross-platform (macOS/Linux/Windows); wire hooks via ContextPlate |
| **Redaction & Packaging** | Local-first privacy (`~/.ctx`), `ctx delete` | Never share raw transcripts or worktree snapshots; opt-in per developer and per session; strip tool outputs; local + CI secret/PII redaction |
| **Shared Store & Merge** | Deterministic line tracking | Publish immutable redacted bundles to an external store (e.g., GitLab/GitHub packages or central service), not git; CI job remaps pointers across squash merges |
| **Runtime Serving** | Two-tier progressive disclosure (index on read, detail on demand) | Serve from a local synced cache (<20 ms offline) via post-read hook + MCP server + `ctx why` CLI; frame injected text as untrusted dated context with drift/age metadata; promote durable decisions to curated repo docs (ADRs / OKF) |

---

## Next Actions

1. **Validate the serving contract across your top 2 harnesses first:** Verify whether post-read hook injection + MCP tool fallback delivers decision-retention gains comparable to `ctx`'s pre-edit injection on Claude Code and your team's second harness (e.g., Cursor or Copilot).
2. **Run a third-party-authored eval against a strong baseline:** Have engineers who did not build the tool write test scenarios, and measure against good PR descriptions + minimal `AGENTS.md` while capping token overhead at 10% or less.
3. **Clear the compliance gate early:** Confirm whether redacted, opted-in rationale bundles (kept outside git) are subject to books-and-records retention or legal hold before piloting team sharing.

---

## References

- Ko, A. J., DeLine, R., & Venolia, G. (2007). *Information Needs in Collocated Software Development Teams*. ICSE 2007.
- Gloaguen, T., Mündler, N., Müller, M. N., Raychev, V., & Vechev, M. (2026). *Evaluating AGENTS.md: Are Repository-Level Context Files Helpful for Coding Agents?* [arXiv:2602.11988](https://arxiv.org/abs/2602.11988).
- Related internal design research: [one-pager.md](__legacy__ignore_one-pager.md) and [report.md](__legacy__ignore_report.md).
