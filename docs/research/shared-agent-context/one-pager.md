# `ctx`: shared code rationale, written by the agent

12 Dec 2026 · Status: design, not built · Full design: [architecture.md](architecture.md)

## The problem

Agent-written code keeps its diff and loses its reason. The chat expires, the squash merge flattens the history, and a week later another agent undoes a decision it never saw.

We want every agent that reads or changes a piece of code to see why it was written that way. That has to hold on any harness and across the whole team, and it can't depend on a person doing anything or on putting anything other than code into git.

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

1. **The agent writes the why.** It makes one tool call, `ctx_record`, with a kind (`constraint`, `decision` or `mechanical`), a short reason, the invariant to keep, and the alternative it rejected.
2. **A Stop hook makes sure it does.** If a turn edited code and wrote no record, we block it once. If the agent still doesn't write one, we let the turn end and mark the lines `no_rationale`.
3. **`ctx` checks the record with plain rules.** There are size caps, a prose-only lint and a secret scan. The rule that matters most: a record attaches only to lines its own turn changed, and we take those lines from the turn's diff, not from what the agent claims.
4. **Compaction keeps lineage. It doesn't summarize.** Each line carries the ordered records of the turns that wrote it, and nobody merges or rewrites the text. A rename passes straight through, so it can't push a constraint out.
5. **Publish, remap, sync.** Records upload when their commit reaches a remote. One CI job re-points them to the merged commit by line hash and scans them again. Developer workspaces pull changes in the background.
6. **Serving is local.** On a file read, `ctx` hashes the file on disk, re-anchors the records and returns constraints first, then decisions, newest first. A span gets three records at most, and they arrive framed as data.

## What we left out on purpose

| Left out | Why |
| --- | --- |
| Human review, curation or triage | It needs people across teams. Every check here is automatic |
| Anything in git beyond code | No rationale files, notes or commit trailers. Deleting a record is an API call, not a history rewrite |
| Copies of prompts or transcripts | The agent writes a short record instead. Raw conversation never leaves the developer workspace |
| Model calls inside `ctx` | The harness agent does the writing. `ctx` stays a deterministic binary |

## Where it runs

In the developer workspace, `ctx` is one static binary with its hooks, a local SQLite store and a cache. Hooks get a 75 ms budget and fail open.

For the pilot, the team store is the forge's package registry, so there's no new infrastructure to stand up.

At scale the store moves to AWS: a stateless `ctx-api` on EKS behind an internal load balancer, S3 for record bundles, and Aurora PostgreSQL for lineage and the change log. It's reachable over the private network path only, and developer workspaces hold no store credentials. Every AWS service beyond S3 and Postgres is a proposal that still needs approval.

## Risks and gates

| Risk | Mitigation |
| --- | --- |
| A poisoned web page or issue steers what an agent records | Edit-set rule, prose-only lint, caps, merged-only serving, framing as data |
| The agent records a plausible reason, not the real one | The `constraint` field forces the invariant to be stated; the evaluation is rerun on agent-written records |
| Sensitive text slips into a record | Scan at write, at publish and in CI; automatic purge |
| The forced extra turn costs tokens | Whitespace-only turns skip; overhead capped at 10% |
| Stop-hook blocking differs per harness | First deliverable is a hands-on spike on Claude Code and Codex |

Two things have to be in hand before anything is shared: a written ruling on whether these records are books and records, and sign-off on default-on capture.

The pilot runs on one repo with 6 to 10 developers and two harnesses. To pass, it has to beat the baseline (existing merge request text plus an `AGENTS.md` rule) by 15 points or more, raise at most 1 false alarm in 60, publish zero seeded secrets, follow zero poisoned records, and add no more than 10% in tokens. If it misses, the tool stays local-only.

## Next steps

- [ ] Run the Stop-hook spike on Claude Code and Codex; measure record coverage, reject rate and added tokens
- [ ] Rerun the decision-retention evaluation with agent-written records
- [ ] Get the governance ruling and the default-on sign-off
- [ ] Confirm the proposed AWS services against the approved list
