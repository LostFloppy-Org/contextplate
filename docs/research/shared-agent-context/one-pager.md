# `ctx`: shared code rationale, written by the agent

12 Dec 2026 · Status: design, not built · Full design: [architecture.md](architecture.md)

## Problem and goal

Agent-written code keeps its diff but loses its reason. Chats expire, squash merges collapse history, and the next agent undoes a decision it never saw.

**Goal:** every agent that reads or changes a piece of code sees why it was written that way, on any harness, across the team, with no human step and nothing stored in git.

## How it works

```mermaid
flowchart LR
    A["Agent edits code"] --> B{"Stop hook:<br/>record written?"}
    B -->|no| C["Block once<br/>agent calls ctx_record"]
    C --> D["ctx validates<br/>and attaches to lines"]
    B -->|yes| D
    D --> E["Compact at commit<br/>per-line lineage"]
    E --> F["Publish to team store"]
    F --> G["CI remap at merge<br/>second scan"]
    G --> H["Sync to local caches"]
    H --> I["Serve on file read<br/>constraints first"]
```

1. **The agent writes the why.** One tool call, `ctx_record`, with a kind (`constraint`, `decision`, `mechanical`), a short reason, the invariant to keep, and the alternative rejected.
2. **A Stop hook enforces it.** A turn that edited code and wrote no record is blocked once. A second miss is allowed and the lines are marked `no_rationale`.
3. **`ctx` validates deterministically.** Size caps, a prose-only lint, a secret scan, and one hard rule: a record attaches only to lines its own turn changed, taken from the turn's diff.
4. **Compaction keeps lineage, not summaries.** Each line carries the ordered records of the turns that wrote it. Text is never merged or rewritten. A rename passes through, so it cannot push a constraint out.
5. **Publish, remap, sync.** Records upload when their commit reaches a remote. One CI job re-points them to the merged commit by line hash and scans them again. Laptops pull changes in the background.
6. **Serve locally.** On a file read, `ctx` hashes the file on disk, re-anchors the records, and returns the constraints first, then decisions, newest first, at most three per span, framed as data.

## What is deliberately not in the design

| Left out | Why |
| --- | --- |
| Human review, curation or triage | It needs people across teams. Every check is automatic |
| Anything in git beyond code | No rationale files, notes or commit trailers. Deleting a record is an API call, not a history rewrite |
| Copies of prompts or transcripts | The agent writes a short record instead. Raw conversation never leaves the laptop |
| Model calls inside `ctx` | The harness agent does the writing. `ctx` stays a deterministic binary |

## Where it runs

- **Laptop:** one static binary, hooks, a local SQLite store and cache. Hooks have a 75 ms budget and fail open.
- **Pilot store (A3):** the forge's package registry. No new infrastructure.
- **Scale store (A4):** a stateless `ctx-api` on EKS behind an internal load balancer, S3 for record bundles, Aurora PostgreSQL for lineage and the change log. Private network path only; laptops hold no store credentials. AWS services beyond S3 and Postgres are proposals that need approval.

## Risks and gates

| Risk | Mitigation |
| --- | --- |
| A poisoned web page or issue steers what an agent records | Edit-set rule, prose-only lint, caps, merged-only serving, framing as data |
| The agent records a plausible reason, not the real one | The `constraint` field forces the invariant to be stated; the evaluation is rerun on agent-written records |
| Sensitive text slips into a record | Scan at write, at publish and in CI; automatic purge |
| The forced extra turn costs tokens | Whitespace-only turns skip; overhead capped at 10% |
| Stop-hook blocking differs per harness | First deliverable is a hands-on spike on Claude Code and Codex |

**Gates before any sharing:** a written ruling on whether records are books and records, and sign-off on default-on capture.

**Pilot bar** (one repo, 6 to 10 developers, two harnesses): 15 points or more over the baseline of existing merge request text plus an `AGENTS.md` rule; at most 1 false alarm in 60; zero seeded secrets published; zero poisoned records followed; added tokens at 10% or less. Miss the bar and the tool stays local-only.

## Next steps

- [ ] Phase 1 spike: Stop-hook gate on Claude Code and Codex; measure record coverage, reject rate and added tokens
- [ ] Rerun the decision-retention evaluation with agent-written records
- [ ] Get the governance ruling and the default-on sign-off
- [ ] Confirm the proposed AWS services against the approved list
