# Shared agent context for a repo: one-pager

7 Dec 2026 · Deepak Kumar

## Problem and goal

Agent-written code keeps its diff but loses its reason. This design shares that reason with every teammate's agent on one repo, whatever harness they use.

- **Where the why gets lost:** local agent chats ([Claude Code deletes them after 30 days by default](https://code.claude.com/docs/en/claude-directory)), squash merges that collapse commit notes, and one-line merge request descriptions.
- **What exists today:** ctx, a local tool, records each agent turn, ties every line to the turn that wrote it, and shows that record when an agent later reads or edits those lines.
- **Early result:** in its author's tests, agents caught a request that would undo an earlier decision 31 to 33 times in 36, against 17 without ctx. The tests used one model and one repo.
- **The gap:** ctx is per developer and works only with Claude Code. The goal is a team store that works across harnesses and is safe for a regulated firm.

## End-to-end components

![End-to-end components: capture on the author's laptop, merge in GitLab, serve on a teammate's laptop](__legacy__ignore_one-pager-components.png)

Hooks write private records on each laptop. Only opted-in, redacted bundles reach GitLab, where one CI job remaps them to the squash commit before teammates' caches pull them. The dashed path is the optional OKF layer.

## How it works

**The rule: line attribution may live in git, but reasoning text never does.** Raw transcripts and file snapshots never leave the author's laptop.

1. **Capture.** Each harness's hooks call one ctx binary. A small adapter per hook format normalizes events, and worktree snapshots stay the ground truth. Hooks return within 80 ms and never block the agent.
2. **Redact.** Nothing leaves the laptop without the developer's opt-in. ctx keeps the request, the agent's reply and the plan, drops tool output, then scans for secrets and personal data.
3. **Publish.** A background worker uploads immutable session bundles and commit links to [GitLab Generic Packages](https://docs.gitlab.com/user/packages/generic_packages/), named by time-sortable ULIDs.
4. **Remap at merge.** One CI job reads the squash commit and the pre-squash commits from the [merge request API](https://docs.gitlab.com/api/merge_requests/). It re-points each record to the merged lines by content hash, re-scans, and publishes the line index.
5. **Serve.** Teammates' caches sync on pull, and hooks read only the local cache. Records arrive at session start and after a file read. `ctx why`, an MCP tool and an AGENTS.md line reach every other harness.

Injecting just before an edit works in only a few harnesses, and [Claude Code places that text next to the tool result](https://code.claude.com/docs/en/hooks). After a file read is the moment that works everywhere.

## Options and recommendation

**Ship A0 now, pilot A3 next, and move to A4 only when governance requires it.** A3 is the simplest option that shares line-level reasoning while keeping that text out of git.

| Option | How it works | New infrastructure | Effort | Verdict |
| --- | --- | --- | --- | --- |
| **A0** MR rationale | ctx drafts a "Why" section; the squash commit keeps it | None | 1 to 2 weeks | Ship now; it is the pilot's control |
| **A1** Records in the repo | Distilled records committed as files | None | 1 to 2 months | Small, high-trust repos only; deleting means rewriting history |
| **A2** Git notes or custom refs | Records under `refs/notes` or `refs/ctx` | None, plus a CI remap | 1 to 2 months | Notes don't survive server-side squash merges |
| **A3** Pointers in git, text in packages | The design above | None: GitLab packages and CI | 2 to 3 engineer-weeks for a pilot | **Pilot this** |
| **A4** Central service | Postgres, API and MCP server | One service | 2 to 4 months | When legal hold, per-record access or cross-repo search is required |

Effort figures are estimates. Replicated SQLite and CRDT sync were rejected: ctx data is insert-only, so immutable files already merge cleanly.

## What an OKF layer changes

**An OKF layer adds a curated tier on top but leaves the core pipeline as it is.** Capture, redaction, the shared store and the merge job stay unchanged. Serving, the record schema and governance each take on new work.

OKF (Open Knowledge Format) is Google Cloud's open spec for agent knowledge stored as Markdown files with YAML frontmatter. [It was published 12 June 2026](https://cloud.google.com/blog/products/data-analytics/how-the-open-knowledge-format-can-improve-data-sharing), and [v0.3 shipped 18 Nov 2026](https://cloud.google.com/blog/products/data-analytics/introducing-okf-v0-3). Only `type` is required. Optional trust fields cover provenance, freshness and lifecycle, and `superseded_by` retires old knowledge. The spec defines no access control, line-level attribution, storage, sync or serving, so it cannot replace the store.

| Part of the system | Change | What changes |
| --- | --- | --- |
| Capture, redaction, local store | None | Unchanged |
| Shared store and merge job | Small | The merge job proposes an OKF decision file in a reviewed MR when a decision recurs or a reviewer flags it |
| Record schema | Small | Map each record to OKF frontmatter: `type: decision`, `description`, provenance (MR, squash SHA, record ID), and an `x-` key for the paths it applies to |
| Serving | New channel | OKF files sit in the repo, so every harness and cloud agent can read them with no hook. Path-scoped rules load them when matching files are touched |
| Staleness | Better | Trust tiers drop a file from human-reviewed to machine-confirmed after an agent edits it, and `superseded_by` retires old decisions |
| Governance | More work | Only human-reviewed, redacted decisions may enter git, like a reviewed ADR. Deleting a record flags its OKF file. OKF has no access control, so every repo reader sees it |

**When OKF would change the system:** if OKF files replaced the shared store, the design would become A1, with A1's deletion and privacy problems. Keep OKF for reviewed decisions and the shared store for the per-line record.

## Risks, gates and next steps

**Nothing is shared until compliance rules on whether agent prompts and responses are books and records.** [Regulators have not settled this question](https://businesslawtoday.org/2026/06/ai-prompts-and-responses-records-or-not-here-we-come/).

| Risk | Mitigation |
| --- | --- |
| Stale or wrong reasoning misleads an agent | Each record shows its age and how much of its code still matches |
| Secrets or personal data leak | Redaction on the laptop, a second scan in CI, and a pilot audit of every published record |
| A stored record carries a prompt injection | Only merged records are injected by default, framed as dated, untrusted data |
| Developers object to shared prompts | Opt-in per developer and per session ([others have hit this](https://www.thoughtworks.com/en-ca/radar/tools/entire-cli)) |
| Extra context costs tokens without helping | [One study found over 20% added cost](https://arxiv.org/abs/2602.11988); the pilot caps it at 10% |

**Two-week pilot pass bar** (one repo, 6 to 10 opted-in developers, two harnesses):

- Beats a strong baseline (good MR text plus an AGENTS.md rule) by 15 points or more on scenarios written by third parties
- At most 1 false alarm in 60 harmless requests
- No seeded secret published and no injected instruction followed
- 70% or more of developers opt in, and added tokens stay at 10% or less

**Next steps**

- [ ] Get the compliance ruling on records, retention and legal hold
- [ ] Test whether Claude Code's pre-edit hook text reaches the model before the edit
- [ ] Have engineers who did not build ctx write the test scenarios
- [ ] Build the A3 pilot for Claude Code plus the team's second most-used harness
