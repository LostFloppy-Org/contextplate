# Review of the `ctx` HLD/LLD against the `ctx` review

11 Dec 2026

**Reviewed:** [ctx-hld-lld.md](__legacy__ignore_ctx-hld-lld.md) (497 lines).
**Baseline:** [ctx-review.md](__legacy__ignore_ctx-review.md), with [report.md](__legacy__ignore_report.md), [one-pager.md](__legacy__ignore_one-pager.md) and [notes/terminal-harness-surfaces.md](notes/terminal-harness-surfaces.md) as supporting evidence.
**Goal tested:** a harness-agnostic, team-shareable, repo-aware session context system that works at scale in a regulated firm.

Citation key: `HLD:L12` is line 12 of `ctx-hld-lld.md`. `REV` is `ctx-review.md`, `RPT` is `report.md`, `OP` is `one-pager.md`, `NOTES` is `notes/terminal-harness-surfaces.md`.

**Assumption:** Antigravity authored the HLD/LLD, so section 6 is written as rebuttals to send back to it. If Antigravity is instead a second reviewer, the same items work as challenge questions.

## 1. Verdict

**Not ready to build as written. Revise, then re-review.**

The local half is sound and follows the review: thin adapters, worktree snapshots as ground truth, a fail-open hook, a pointer and body split, and a local cache on the serve path. The team half is where it breaks:

- It **skips the options ladder** (A0, then A3) and goes straight to an A4-shaped store (S3 plus Postgres/pgvector) with no service in front of it, at about a third of the effort the report estimates for A4.
- It **drops the compliance gate**, which is the one decision that picks the storage design.
- It **cannot serve a teammate at an arbitrary HEAD**, because spans are keyed by commit SHA and no step projects them onto the reader's checkout.
- Its **sync protocol cannot propagate deletes, remaps or supersession**.
- It labels the serving contract **"verified"** where the research lists it as an open test.

Five blockers, six majors, and a list of minors follow.

## 2. Coverage of the review's asks

| Ask in the review | Review line | HLD status | HLD lines |
| --- | --- | --- | --- |
| Harness-neutral event and transcript adapter layer | REV:L28 | **Met** for hook-shaped harnesses | HLD:L13, L247-265 |
| Post-read injection plus MCP/CLI fallback as the serving contract | REV:L30 | **Partial.** Claude only. Codex gets session start plus pull | HLD:L140, L143, L148 |
| Never share raw transcripts or snapshots; strip tool output | REV:L50 | **Met** in principle; verbatim prompt still ships | HLD:L14, L318, L379 |
| Opt-in per developer **and per session** | REV:L50 | **Partial.** "Per repo and per developer" only | HLD:L17 |
| Two-stage redaction (laptop plus CI) | REV:L50 | **Partial.** Stage 2 runs after upload | HLD:L121-125, L480 |
| Merged-only, untrusted, dated framing | REV:L33, L52 | **Partial.** Gate is client-side; delimiter is spoofable | HLD:L466-471, L481 |
| CI remap across squash merges by content hash | REV:L36, L51 | **Partial.** No commit link, no fallback, no orphan state | HLD:L357-362 |
| Formatter and generated-code tolerance | REV:L37 | **Partial.** Span-level `norm_hash` only | HLD:L354 |
| Age, drift score, supersession, retirement | REV:L40 | **Partial.** Defined for local edits only | HLD:L356, L483 |
| External store, not git (packages **or** central service) | REV:L51 | **Deviates.** Central store, without the service | HLD:L5, L16, L78-79 |
| Local synced cache under 20 ms offline | REV:L52 | **Met** on paper; no sizing | HLD:L12, L372 |
| Promote durable decisions to curated repo docs (ADR/OKF) | REV:L52 | **Missing** | none |
| Multi-repo session tracking | REV:L21 | **Missing** (single `repo_id` per event) | HLD:L305-306 |
| Validate serving contract on top 2 harnesses first | REV:L58 | **Missing.** Asserted as verified | HLD:L146-148 |
| Third-party eval against a strong baseline, 10% token cap | REV:L59 | **Partial.** Token cap only | HLD:L494 |
| Clear the compliance gate before team sharing | REV:L60 | **Missing** | none |

## 3. Blockers

### B1. The compliance gate is gone, and the schema cannot honor either outcome

- The review makes the records ruling a precondition for any pilot (REV:L60). The report calls it "the gate" (RPT:L14) and says a "books and records" ruling means WORM storage or the firm's supervised archive (RPT:L521).
- The HLD never mentions the gate. Phase 2 pilots team sharing with 6 to 10 developers (HLD:L492-494).
- The design commits to **both** immutable objects and hard deletion: S3 lifecycle expiry plus `ctx delete` removing the object (HLD:L383-384). A records ruling forbids the delete. A privacy ruling requires it. The schema has neither `retention_class` nor `legal_hold` (HLD:L391-403), both of which the report's record schema carries (RPT:L322).
- `ctx delete <id>` has no hold check and no authorization rule (HLD:L448).

**Fix:** add Phase 0 with the written ruling as an exit criterion. Add `retention_class`, `legal_hold`, and an audit stub to the central schema. State which store behavior follows each ruling.

### B2. The design jumps to A4 without A4's service, and without A0 or A3

- The research ladder is A0 now, A3 pilot, A4 only on a named trigger (OP:L34, RPT:L11-12, RPT:L517). A4 is costed at 2 to 4 months and needs "one service, Postgres, backups, SSO, an SLO and a security review" (OP:L42, RPT:L462).
- The HLD makes S3 plus Postgres/pgvector the default (HLD:L5, L16) and plans it in roughly 6 to 7 weeks (HLD:L489-497).
- **There is no API tier.** The laptop worker writes to S3 and upserts to Postgres directly (HLD:L78-79), and the CLI and MCP server query Postgres directly (HLD:L89-90, L443, L449). That puts object-store and database credentials on every laptop. "Row-level security / repo ACLs" is one clause with no identity model behind it (HLD:L432).
- A0 is absent. A0 is the pilot's control (OP:L38), so the pilot has no strong baseline to beat (REV:L59).
- The review allowed "GitLab/GitHub packages or central service" (REV:L51). The HLD lists packages only as a swap-in alternative (HLD:L16, L275) and designs nothing for it.

**Options:**

| Option | Cost | Risk |
| --- | --- | --- |
| **1. Follow the ladder (recommended).** A0 control, A3 pilot on packages behind the same `BlobStore`/`IndexStore` interfaces, A4 on trigger | 2 to 3 engineer-weeks for the pilot cut (RPT:L12) | Package registry is not a database (RPT:L457) |
| 2. Keep S3 plus Postgres, add an ingest and query service with forge-identity auth | Service, SSO, SLO, security review (RPT:L462) | 2 to 4 months before first pilot data |
| 3. Keep the HLD as written | Lowest build cost | Per-laptop DB credentials; unlikely to pass security review |

### B3. Unreviewed text reaches the shared store before any gate

- Bundles upload at opt-in time, before merge (HLD:L119-122), with `status` defaulting to `draft` (HLD:L398).
- The second secret scan runs in CI after the object is already in S3 (HLD:L124-125, L362). Stage 2 is detection, not prevention. No quarantine or purge flow exists. The report's flow has a `quarantined` trust state (RPT:L276, L322). The HLD status enum has `draft | merged | superseded | deleted` only (HLD:L398).
- "Only merged bundles are served by default" (HLD:L481) is a client rule. With direct Postgres access (B2), any client can read drafts.
- **"Merged" is not a trust boundary.** The merge request reviewer approves the code, not the bundle text. A contributor's prompt text rides into every teammate's agent context unreviewed.

**Fix:** enforce the merged filter server-side. Add `quarantined`. Surface the bundle text in the merge request (the A0 "Why" section does this for free), so merged means human-seen.

### B4. Sync cannot propagate deletes, remaps, or supersession

- `ListSince(repoID, sinceULID)` is the only incremental read (HLD:L289). A ULID orders by creation time. A tombstone, a status flip to `merged`, a `superseded_by` update, or a remap of an **old** bundle never appears after the cursor.
- The local cache tables have no status or tombstone column (HLD:L370-371), so a teammate's laptop keeps serving deleted text. Principle 6 promises "tombstone propagation" (HLD:L17) with no mechanism.
- `ON DELETE CASCADE` on spans and embeddings (HLD:L414, L419) conflicts with soft `status = 'deleted'` plus `Tombstone()` (HLD:L290, L398). Pick one model.
- `ctx_line_attributions` has no uniqueness constraint (HLD:L405-416). A re-run of the remap job duplicates rows. The remap must be idempotent because CI jobs retry.

**Fix:** add a monotonic change log (sequence number per repo) that carries inserts, status changes, remaps and tombstones. Sync by sequence, not by ULID. Add a unique key on `(repo_id, commit_sha, file_path, start_line, end_line, bundle_ulid)`.

### B5. The serving contract is asserted, not validated, and half the initial scope gets the weak channel

- HLD:L146-147 says "verified Dec 2026 harness behavior" and calls `PostToolUse(Read)` "the true pre-edit injection moment". The research says the docs place `PreToolUse` text "next to the tool result" (RPT:L75) and lists the model-visible timing as an **open** hands-on test (OP:L85, RPT:L590). The review's first next action is to validate this on two harnesses (REV:L58).
- For Codex, the HLD serves a session-start summary and then relies on MCP pull (HLD:L128, L143). The review's own evidence is that pull fails: agents checked history "in at most 2 of 3 tries" (REV:L19). Codex is one of two launch harnesses (HLD:L6).
- The research offered a Codex push path: `PostToolUse` supports `additionalContext` (NOTES:L109), and reads can be detected by matching shell commands, rated "Partial" (RPT:L125, NOTES:L165). The HLD reduces this to "No dedicated read hook" (HLD:L140) and drops it without a stated trade-off.
- The Codex cap is stated as "<=2.5k tokens" (HLD:L143). The notes flag an unresolved conflict between about 2,500 and 10,000 (NOTES:L110).

**Fix:** make a two-harness serving spike the first deliverable of Phase 1, with a pass bar. Decide the Codex push path (shell-read parsing, or post-`apply_patch` injection) from the result.

## 4. Major findings

### M1. Attribution works at the commit where it was written, not at the reader's HEAD

- Lookups take a `commitSHA` (HLD:L287) and the indexes are keyed on it (HLD:L371, L426). A teammate's HEAD is almost never a commit that has rows. Their worktree is also usually dirty.
- No step projects spans from their recording commit to the reader's checkout. Forward tracking (HLD:L355-356) covers the author's local edits only. Doing it centrally means rewriting every span in a file on every merge.
- The report's rule is "line numbers are a cache, valid only at `at_commit`" (RPT:L409).

**Fix:** re-anchor at serve time by content hash against the file as it sits on disk. That needs per-line hashes, which the report specified and the HLD dropped (RPT:L408).

### M2. The remap algorithm has no link to commits and no fallback

- The remap fetches bundles "linked to those pre-squash commits" (HLD:L360), but nothing records that link. `local_turns` holds tree SHAs only (HLD:L368). The event has no commit or branch field (HLD:L298-322). `ctx_bundles.commit_sha` is one nullable column (HLD:L396). The report's commit-link entity is missing (RPT:L325).
- `norm_hash` is one hash over the whole span (HLD:L354). One rewrapped line, a changed quote style, or an added trailing comma breaks the whole span. The report specified per-line hashes plus a context window for duplicated boilerplate (RPT:L408).
- No `git blame -w -M` fallback and no `orphaned` state (RPT:L274-275). Unmatched spans silently vanish.
- Only same-file and renamed-file matches are handled (HLD:L361). Code moved between files is lost.
- The trigger is "merge to `main`/`master`" (HLD:L358). Rebase merges, merge commits, force-pushed heads (RPT:L270), cherry-picks to release branches and reverts are not covered.
- The review's formatter evidence is one reformatted file costing 1.7 points (REV:L37). Nothing in the HLD measures the new hash against that case.

### M3. Capture attributes too much to the agent

- Attribution diffs `tree(turn_start)` to `tree(turn_end)` (HLD:L351). Human edits, format-on-save, a second session in the same worktree, and parallel subagents all land inside that window and get the turn's rationale.
- `file_edit_pre` and `file_edit_post` events are captured (HLD:L329-330) but the algorithm does not use them. The report says to keep snapshots canonical and use tool payloads as hints (RPT:L149). Use the edit events to bound which files and hunks a turn may claim.
- `SubagentStop` maps to `turn_end` (HLD:L331, L339), which closes the parent turn's window early. The report's schema has `parent_record_id` for subagents (RPT:L322).
- The harness comes from argv, `ctx hook <harness> <event>` (HLD:L442). VS Code's Copilot harness also reads `.claude/settings.json`, so the same hook fires under two harnesses. The report says to detect the dialect from the payload and dedupe by `body_hash` (RPT:L153, L407). Neither is in the HLD.
- The sequence shows the adapter snapshotting the worktree inside the 80 ms hook (HLD:L113). On a large monorepo, or on Windows or VDI with endpoint scanning, that budget is unproven. *Inferred, not measured:* `ctx`'s latency figures (REV:L20) come from Linux. Deferring the snapshot to the worker races with the next edit. The HLD needs an incremental snapshot design and a rule for ignored and secret-bearing files (`.env`) entering `~/.ctx/objects`.

### M4. "At scale" has no numbers

- No sizing for spans per developer-day, rows per repo-year, local cache size, or first-sync time. The only measured figure is 670 MB per heavy user per month of local data, and the shareable size is unmeasured (REV:L39, RPT:L72).
- Every laptop replicates the repo's whole pointer set (HLD:L127). No eviction, no path-scoped prefetch (the report prefetches bodies for the branch diff, RPT:L266).
- One manifest object per merged commit (HLD:L380) means one GET per new commit on every pull.
- `drift_ratio` is stored per span centrally (HLD:L415) with no writer defined after merge.
- One global HNSW index filtered by `repo_id` (HLD:L429). Filtered approximate search can lose recall. *Check against the pgvector version in use.* `VECTOR(1536)` fixes one model dimension while `model_id` implies several (HLD:L421-422).
- Embedding generation sends redacted prompt text to a model "off-laptop" (HLD:L15). That is a new data flow and likely a new external dependency. It needs explicit approval and a named host.
- Cross-repo semantic search (HLD:L496) crosses repo access boundaries with no access design.
- The review credited multi-repo session tracking for a jump from 7.3% to 64.5% attribution (REV:L21). The event carries one `repo_root` and one `repo_id` (HLD:L305-306). This is a regression against "repo-aware".
- No author identity in the central schema (HLD:L391-403), though the cache has `author_hash` (HLD:L370). Without it there is no delete authorization, no per-developer opt-out purge, and no pilot audit.

### M5. Injection and redaction controls are thinner than the research asked for

- The framing is a plain-text delimiter (HLD:L466-471). Stored text can contain `[end ctx rationale]` and break out. The report's control set also strips tool-call-like syntax, quarantines at publish, and sends **pointers only** in auto-approve permission modes (RPT:L303). The HLD keeps four of the seven controls: merged-only, delimiters, size cap, and tool-output stripping (HLD:L120, L481).
- Redaction is "regex/entropy" (HLD:L172, L480). The review's named leak classes include internal hostnames and client identifiers (REV:L32), which neither regex nor entropy finds. An org-supplied denylist and a seeded-canary test (RPT:L560) are needed.
- Principle 3 says raw transcripts never leave the laptop (HLD:L14), but the bundle carries the verbatim `user_prompt` (HLD:L318, L379, L469). The review's concern is exactly verbatim prompt sharing (REV:L31-34). Also, `assistant_summary` is the last assistant message, not a summary, since there are zero LLM calls (HLD:L15, L339). Name both fields honestly and cap their size.
- Consent is "per repo and per developer" (HLD:L17). The review and one-pager require per session too (REV:L50, OP:L72). There is no private-mode command in the CLI table (HLD:L439-449) and no consent policy version on the record (RPT:L321).

### M6. "Harness-agnostic" holds for stdin-JSON hook harnesses only

- `ParseHook(eventHint, io.Reader)` and `ReadTurnMessages(transcriptPath, turnID)` assume shell hooks with a transcript file (HLD:L252, L256). Plugin harnesses (OpenCode, Amp), hosts with no hooks (Zed, Aider), and Antigravity's `injectSteps` do not fit (RPT:L129, L138-139).
- "MCP + CLI ... works identically on Claude, Codex, and every future harness" (HLD:L148) is true for pull only, which the review rates as the weak channel (REV:L19).
- The future-harness column lists `beforeReadFile` (Cursor) and `preToolUse` (Copilot) under "Read capture / push" (HLD:L140). The research says Cursor's `beforeReadFile` can only gate and Copilot's `preToolUse` returns deny plus reason only (RPT:L126, L128). Neither can push context.
- "Gemini CLI" is a named target (HLD:L6, L32, L135, L497). The research says it is being replaced by Antigravity CLI, which has a different hook schema (RPT:L109, L129).
- Copilot's `preToolUse` fails **closed** on hook errors (RPT:L153). The HLD's fail-open rule (HLD:L478) must be an adapter-level invariant with a test, not a general statement.
- **ContextPlate wiring is understated.** Phase 1 says one config block enables `ctx` on Claude and Codex (HLD:L491). ContextPlate has no Codex hook wiring today (`docs/harnesses.md:73`), and its hook model runs Python scripts under `[hooks].python` (`docs/harnesses.md:16`, `src/contextplate/config.py:294`), not an arbitrary binary. `[mcp.servers.ctx]` does exist (`src/contextplate/config.py:272`). Phase 1 therefore includes a new ContextPlate hook kind and a Codex hooks adapter, with vendor doc links per the repo rules.

## 5. Minor findings

- **Pilot bar is diluted.** Phase 2 measures "recall, false alarms, latency, and token overhead" (HLD:L494). Missing from the report's bar: third-party scenarios, 15 points over the A0 baseline, at most 1 false alarm in 60, zero seeded secrets, zero followed injections, 70% opt-in (RPT:L16). No stop rule ("stop at A0", RPT:L15).
- **Reuse is unstated.** The review says treat `ctx` as a reference design (REV:L11). The HLD does not say which packages are existing `ctx` code and which are new. The 2-week Phase 1 (HLD:L489) is only plausible if most of it exists.
- **No curated tier.** The review asks to promote durable decisions to ADR or OKF docs (REV:L52). That is also the only channel that reaches no-hook harnesses and cloud agents (OP:L57).
- **No observability.** The 10% token bar (HLD:L494) needs counters for injections, hits, bytes injected and suppressions. No read audit either (RPT:L517).
- **Local store hygiene.** No garbage collection or retention for `~/.ctx` (HLD:L366), against 670 MB per month (REV:L39). File permissions are not specified in the Markdown.
- **`to_tsvector('english')`** (HLD:L401) tokenizes code identifiers poorly. Consider `simple` plus identifier splitting.
- **Pure-Go SQLite.** `CGO_ENABLED=0` (HLD:L15) plus FTS5 (HLD:L445) constrains the driver choice. *Unverified here;* confirm FTS5 support and lookup latency on the chosen driver.
- **"Lock-free" spool** (HLD:L168). Concurrent appends from several hook processes need a stated atomicity rule per OS, Windows included.
- **`repo_id` as a URL string** (HLD:L306) breaks on forks, mirrors and renames. The report keys on the forge project ID (RPT:L321).
- **Two copies of the design.** `ctx-hld-lld.html` repeats the same claims (for example lines 445, 603, 710). Generate it from the Markdown or it will drift.

## 6. Rebuttals to flag to Antigravity

Each item gives the claim, the rebuttal, and the evidence that would close it.

| # | HLD claim | Rebuttal | Closes when |
| --- | --- | --- | --- |
| R1 | S3 plus Postgres/pgvector is the right default team store (HLD:L5, L16) | The research picks A3 for the pilot and reserves A4 for named triggers (OP:L34, RPT:L517). Name the trigger that fired, or revert the default | A trigger from RPT:L517 is cited, or the default becomes packages |
| R2 | Laptops can talk to S3 and Postgres directly (HLD:L78-79, L89-90) | Per-laptop database credentials and client-side filtering do not survive a security review. A4 is defined as a service (RPT:L461-462) | An identity, authn and authz design is added, or an API tier is |
| R3 | Total effort is about 6 to 7 weeks (HLD:L489-497) | A4 alone is costed at 2 to 4 months (OP:L42). State what existing `ctx` code is reused | A per-package reuse table and a revised estimate |
| R4 | Harness behavior is "verified" (HLD:L146) | The research lists it as an open hands-on test (OP:L85, RPT:L590) | A recorded two-harness test showing where injected text lands relative to the edit |
| R5 | MCP plus CLI is a sufficient universal serving plane (HLD:L148) | Pull is the channel the review found unreliable, 2 of 3 at best (REV:L19). Codex gets only that after session start | Decision-retention numbers for Codex on pull alone, or a push path |
| R6 | Codex has no read push path (HLD:L140) | `PostToolUse` supports `additionalContext` and reads are detectable from shell commands (NOTES:L109, L165). The option was dropped without a trade-off | A stated reason, or a spike result |
| R7 | `norm_hash` makes attribution formatter-proof (HLD:L354) | A span-level hash fails on any line rewrap. Per-line hashes and a context window were specified (RPT:L408) | Attribution measured on a reformatted file, against REV:L37 |
| R8 | The CI remap can find bundles by pre-squash commit (HLD:L359-360) | No entity links a turn to a commit (HLD:L368, L396) | A commit-link record and the hook or worker step that writes it |
| R9 | `QueryByFile(commitSHA, ...)` serves teammates (HLD:L287) | A reader's HEAD and dirty worktree rarely match a stored SHA. No projection step exists | A serve-time re-anchor algorithm with a latency number |
| R10 | Merged-only plus delimiters mitigates injection (HLD:L481) | Bundle text is never reviewed, the gate is client-side, and the delimiter is spoofable. Three of seven report controls are missing (RPT:L303) | Server-side gate, escaping, quarantine state, pointers-only in auto-approve modes |
| R11 | Two-stage redaction prevents leaks (HLD:L480) | Stage 2 runs after upload. Regex and entropy miss client names and hostnames (REV:L32) | Pre-upload blocking, a denylist source, and the seeded-canary result |
| R12 | `ctx delete` plus tombstones gives clean deletion (HLD:L17, L384) | `ListSince` by ULID cannot deliver tombstones (HLD:L289). Hard delete conflicts with a records ruling (RPT:L302) | A change-log sync design and a per-ruling retention table |
| R13 | Six canonical events cover all harnesses (HLD:L325) | Subagents collapse into the parent turn, and plugin or no-hook harnesses cannot implement `ParseHook` (HLD:L252, L331) | A subagent model and an adapter story for one non-hook harness |
| R14 | Cursor, Copilot and Gemini are the next adapters (HLD:L497) | Gemini CLI is being replaced by Antigravity CLI, and Cursor and Copilot read hooks cannot inject (RPT:L109, L126, L128) | The matrix at HLD:L135-144 is corrected against RPT:L124-139 |
| R15 | One ContextPlate config block wires Claude and Codex (HLD:L491) | ContextPlate has no Codex hooks and only Python hook scripts today (`docs/harnesses.md:16`, `:73`) | The ContextPlate changes are scoped as their own work item |
| R16 | Pilot measures recall, false alarms, latency, tokens (HLD:L494) | The bar and the baseline from the review are missing (REV:L59, RPT:L16) | The full pass bar and the A0 control arm are restored |

**Rebuttals Antigravity is likely to raise, and the reply:**

- *"Storage is pluggable, so the default does not matter."* The interfaces are shaped by the default. `Search` with hybrid vector ranking and `RemapCommit` (HLD:L286-288) assume a queryable database. A package registry cannot implement them (RPT:L457). Define the minimum interface A3 can satisfy.
- *"A3 is GitLab-specific; S3 is forge-neutral."* Fair point, and worth keeping. It argues for a small service in front of S3, not for direct client access.
- *"Embeddings are optional."* Agreed (HLD:L433). Then move pgvector out of the default schema and Phase 3 out of the plan until a cross-repo trigger fires.
- *"The compliance gate is process, not architecture."* The ruling decides immutable versus deletable storage (RPT:L521), so it is an architecture input.

## 7. What to keep

- Thin adapter interface with a pure, no-network `ParseHook` (HLD:L250-252).
- Worktree snapshots as ground truth and transcripts as best-effort enrichment (HLD:L148, L482).
- `last_assistant_message` at `Stop` instead of transcript flush timing (HLD:L339).
- Stdio MCP with no open ports (HLD:L453).
- Insert-only ULID objects, no CRDTs (HLD:L383).
- Drift suppression above 0.7 with an explicit override (HLD:L483).
- Embeddings optional (HLD:L433).

## 8. Assumptions and limits of this review

- **Document review only.** No harness behavior, pgvector behavior or Go driver capability was tested. Items marked *inferred* or *unverified* need a check.
- Vendor facts come from the December 2026 research notes in this folder, not from fresh lookups.
- `ctx-hld-lld.html` was checked only for the claims it repeats.

## 9. Next actions

1. **Send section 6 to Antigravity** and ask for a revised HLD that closes R1 to R16 or argues each one with evidence.
2. **Add Phase 0:** compliance ruling, A0 live as the control, third-party scenarios frozen (B1, B2).
3. **Run the serving spike** on Claude Code and Codex before any store work (B5).
4. **Decide the store** using the options table in B2. Recommended: option 1.
5. **Redesign sync and serve-time anchoring** (B4, M1, M2) before writing `internal/sync` or `internal/attrib`.
6. **Scope the ContextPlate changes** (binary hook kind, Codex hooks adapter) as a separate item (M6).
