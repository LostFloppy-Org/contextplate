# Building ctx

**Draft for independent review, 14 December 2026.** No milestone has passed. The [one-pager](one-pager.md) explains the problem. The [architecture](architecture.md) defines the target behavior. This plan proposes how to test and deliver it. Treat files prefixed `__legacy__ignore_` as superseded.

An agent changing code should be able to discover why another agent wrote it, even after a squash merge. The first investment decision is whether Claude Code and Codex CLI can capture useful reasons reliably at an acceptable cost. A successful tool call alone cannot answer that question.

## Delivery gates after review

**Start with offline probe preparation.** Only the synthetic feasibility test is ready to scope. The capture engine depends on observations we do not have. The [review synthesis](implementation-plan-review.md) and original comments below describe the previous draft. Use this revision for sequencing and the [M1 spec](m1-one-shot-spec.md) for implementation details.

| Gate | Evidence to advance | Review findings |
| --- | --- | --- |
| M0a. Synthetic access | Explicit authorization for authenticated synthetic probes, or stay offline | R1 |
| M1a. T1 feasibility | Both harnesses pass binding, sandbox, continuation and timeout probes. Freeze fixtures. | R2, R3, R6, B1, B2, B6, B7 |
| M1b. T2 to T7a | Pass deterministic tests and per-harness mechanical thresholds | R4, R5, R7 to R12, B3 to B5, B8 |
| M0b and T7b. Independent evaluation | Frozen scenarios, reader delivery evidence and paired results | R17, B9 |
| M2. Local product | A fresh reader preserves the invariant after a simulated squash merge | R13, R17 |
| M3. Team pilot | Approved store, correct deletion and all pilot criteria met | R14 to R17 |
| M4. AWS | Documented trigger and service approvals | Review section 4 |

**Relationship to the [architecture](architecture.md).** H1 through H3 below govern M1. Changed-line coverage and the split between Git and registry storage remain proposed design amendments. Reconcile sections 2, 3, 6, 7 and 8 and the rendered copy before production sign-off. M1 decisions do not authorize production capture.

### Proposed implementation choices

| Choice | Benefit | Cost or alternative |
| --- | --- | --- |
| Isolate M1 in `experiments/ctx/` in this repository | Reuse Python 3.11+, SQLite, pytest and lint tooling without changing the published CLI | Python process startup may dominate the hook budget. Measure it separately before selecting the production runtime. |
| Exercise `ctx record` with JSON on stdin first | Tests the gate without adding an MCP dependency | Shell permissions, discovery and token costs may differ. Repeat the tests with MCP before the pilot. |
| Keep the production runtime separate from ContextPlate | ContextPlate renders installation files. A standalone static binary owns hooks, state and sync. | Requires separate packaging, version compatibility checks and an uninstall path. |

No new dependencies, external services or infrastructure are assumed approved. Keep real developer sessions outside the experiment. Never commit rationale, snapshots, Git notes or trailers. Use synthetic examples for fixtures.

## M0. Separate approvals from engineering work

**H1. Synthetic access.** Authenticated probes may precede the records ruling only with explicit approval for each vendor and only in disposable synthetic repositories. No real sessions, credentials in fixtures or project-wide hook installs.

- [ ] **M0a.** Prepare disposable Git fixtures, a no-op timing runner and sanitized event schema offline. Record the scope and status of each vendor approval. If pending or denied, continue offline for that vendor and leave its live gate open.
- [ ] **M0b.** In parallel, obtain the books-and-records ruling, retention and access policy, and default-on approval before any real developer capture. Independent engineers freeze tasks, expected invariants, negative controls, scoring rubric and sample size before T7b. Keep solutions out of model inputs.

**H2. Token budget.** The binding ceiling is 10% added raw tokens per harness. Count input plus output across all requests, including cached input once, retries and forced continuations. Use the same complete pairs in both sums. Compute `100 × (candidate total − baseline total) / baseline total`. Report missing pairs and price-weighted cost separately. A missing or zero baseline cannot establish a pass.

**H3. Hook latency.** M1 targets externally measured p99 at or below 75 ms for each hook, separately for cold and warm starts. Configure a one-second harness timeout and verify fail-open release with a deliberately stalled handler. Keep stall tests separate from normal latency samples. Both checks must pass.

- [ ] Freeze the scenario manifest, token accounting and timing protocol before running the comparison. See [M1 measurement rules](m1-one-shot-spec.md#12-deciding-the-result).

## M1a. T1 feasibility probe

Run [P1 through P12](m1-one-shot-spec.md#t1-must-answer-these-per-harness) in temporary worktrees with normal pilot permissions. Recheck versions against the previously observed Claude Code 2.1.346 and Codex CLI 0.177.4. Use the [harness notes](notes/terminal-harness-surfaces.md) as hypotheses.

1. Measure a synchronous no-op hook and a stalled handler before adding application logic. Observe native IDs, tool events, interruptions, child agents and forced continuation across prompt boundaries.
2. From the actual agent shell, prove a one-use, payload-bound recording call can write private SQLite state without human prompts. Exercise overlapping sessions, replay and another hook. A hook process writing successfully proves only its own permissions.
3. Freeze versioned, sanitized JSON fixtures and a capability matrix per harness. Record field shapes, ID equality, outcomes and timing. Never retain actual prompts, raw events, tool output, paths or capabilities in fixtures.

**Exit.** Require one continuation, no second block, independently verified turn binding, a working sandboxed write path and measured fail-open behavior on each harness. Unsupported child events require explicit exclusion and separate counts. If isolation cannot be proved, stop that path. Test an approved alternative and repeat T1 without broadening permissions. Synthetic mocks cannot pass this gate.

## M1b. Build against the frozen fixtures

| Task | Depends on | Acceptance |
| --- | --- | --- |
| T2. Identity and state | T1 | Normalize events, bind one logical turn across continuations and isolate child agents. Private sessions create no artifacts. |
| T3. Attribution | T2 | Capture original dirty and untracked content. Track ordered changed lines, deletions and later edits. Compare final trees with an independent fixture oracle. |
| T4. Recording | T2 | Accept bounded stdin via `ctx record`. Consume the single-use capability atomically with the outcome. |
| T5. Validation | T3, T4 | Freeze the lint corpus, apply schema and provenance checks, and enforce file-scoped retries. |
| T6. Stop | T5 | Read prepared state synchronously. One transactional winner blocks. Duplicate Stops allow without closing. |
| T7a. Measurement | T6 | Run the preregistered comparison on both harnesses. Instrument from T1. |

```text
Prompt -> baseline -> pre/post tool observations -> eligible line units
Stop   -> complete or uncertain identity -> allow
       -> uncovered and unclaimed -> claim once -> request record
       -> already claimed -> allow, leave state intact
Close  -> expire capabilities -> mark still-uncovered units no_rationale
```

Stop never performs a Git diff, network request or model call. A new unrelated prompt, confirmed session end or controlled teardown closes the prior turn. Interruptions invalidate outstanding capabilities. See [lifecycle and attribution](m1-one-shot-spec.md#7-turn-lifecycle).

### Recording contract

Use the [record schema and validation rules](architecture.md#2-the-record) for both CLI and MCP. Example stdin for `ctx record` follows.

```json
{
  "kind": "constraint",
  "why": "Payment retries can arrive after the original request succeeds.",
  "constraint": "A retry must never charge twice.",
  "rejected": "Time-based deduplication misses delayed retries.",
  "files": ["src/payments.py"]
}
```

- Accept `constraint`, `decision` or `mechanical`. Require a reason of at most 400 characters and a nonempty file list. Require the invariant for constraints. Limit invariant and rejected alternative to 200 characters each. Allow optional `supersedes` IDs. Reject unknown fields.
- Require every path to belong to this turn's observed edit set. Derive spans from the snapshot diff, ignoring claimed ranges. The runtime supplies record ULID, identity, timestamp and hashes.
- Reject instructions, URLs, code blocks, command syntax and stage-1 scan hits (regex, entropy and organizational denylist). Use synthetic denylist fixtures for testing. Report absent production rules as a readiness gap.
- Two rejected attempts lock only the named eligible files. Six total rejections end recording for that turn. Identity and storage failures do not consume retries. Keep rejected text out of ctx diagnostics and storage. The harness may retain it in its own history.

### T7a. Decide mechanical feasibility

Use 30 matched synthetic scenarios per harness across baseline (merge request plus ordinary `AGENTS.md` guidance), gate only, and proactive recording instruction plus gate. Keep revisions, task order balancing, model settings and trial counts fixed. Use proactive recording as the primary candidate and gate only as a diagnostic. Report short turns separately.

Measure full-turn, file and line coverage against independent expected changes, including missed events. Report unsupported, interrupted, mechanical and ambiguous cases separately. Record first rejection and rewrite success rates. Compare aggregate paired token totals against baseline including retries and forced continuations. Missing usage is unknown.

Apply the [decision table](m1-one-shot-spec.md#12-deciding-the-result) separately to each harness. Both must reach `PROCEED` before M2. Freeze the pilot coverage threshold before evaluating reader outcomes. Follow the [iteration guide](#how-to-iterate) for every other result.

### T7b. Test usefulness independently

After scenario freeze and T7a, compare the baseline, a matched extra turn with no rationale, and replay of validated records. Use fresh readers and identical code snapshots across reader arms. Track record IDs actually delivered, failed delivery and invariant preservation. Report all assigned trials and the delivered subset separately. Repeat with live retrieval in M2 and M3.

Report paired differences and uncertainty by harness. A small replay is directional. Size the pilot from independent scenario pairs and expected disagreement before running it. Repeated runs of one task do not increase the independent sample count. Do not claim a pilot pass from replay.

## How to iterate

For each run, record the gate, harness and version, scenario revision, decision, measured values, sanitized evidence reference, one proposed change and the next test. Keep previous results. Change one variable at a time and rerun the failing case first, then the full affected gate. Repeat both harnesses when shared logic changes.

| Observation | Next change | Evidence needed to advance |
| --- | --- | --- |
| H1 approval missing or limited | Keep unapproved work offline. Prepare synthetic fixtures and exercise the runner with mocks. | Record authorization for the affected vendor, then run live T1. Mocks cannot close M1a. |
| Binding, sandbox or continuation fails | Isolate the failing adapter. Test a permitted storage location or an independently authorized transport. Preserve sandbox policy. | Repeat P1 to P12 with concurrent sessions and replay attempts. Refresh fixtures when event shapes change. |
| H3 timeout fails or p99 exceeds 75 ms | For timeout failures, fix the fail-open path first. For p99 misses, compare no-op startup with handler time. Benchmark a compiled launcher if startup dominates, otherwise reduce synchronous work or lock waits. | Repeat P7 and P11, then time the affected hooks under cold, warm and contended conditions. |
| T7a returns `REDESIGN` | Fix privacy, double-block or attribution defects first. For low coverage, trace missed edits versus validation rejects. For excess H2 overhead, compare short turns and forced continuations across capture arms. | Add a regression case, repeat T1 if the harness contract changed, then rerun all T7a arms against the same baseline. |
| T7a returns `INCONCLUSIVE` | Repair missing telemetry or repeat the matched suite once with the same rules. If still borderline, revise the capture mechanism and open a new comparison. | Keep both results. Require a full passing run without lowering thresholds or picking the best arm after the fact. |
| T7b shows little gain | Check delivery IDs first. If delivered, compare against the neutral extra turn and inspect which invariants were missed. Change delivery or record guidance according to the cause. | Repeat paired evaluation. Use fresh held-out tasks if earlier results informed tuning. Keep replay separate from live evidence. |
| Pilot fails isolation, deletion, safety or quality | Suspend sharing, follow retention policy and return to the failed storage, capture or retrieval step. | Repeat the failed control and the complete pilot before expanding. AWS still requires its own trigger. |

If a decision changes, record the old and new rule, rationale and affected evidence before the next run. A vendor or data-scope change reopens H1. A change to token counting or timing requires comparable baseline and candidate measurements under the new protocol. Never mix protocol versions in one result.

## M2. Deliver the local production core

Write the low-level design after M1. Decide the binary toolchain, SQLite packaging, schema migrations and adapter contracts using the measurements. Obtain approval for any dependencies.

- [ ] **Runtime.** Provide a standalone executable, user-private SQLite state and local snapshot storage. Test interrupted writes, concurrent worktrees, recovery, retention and cleanup.
- [ ] **Capture.** Implement Claude Code and Codex adapters with the same validation engine behind `ctx record` and MCP `ctx_record`. Verify equivalent outcomes and repeat cost measurements. Preserve parent and child turn boundaries.
- [ ] **Lineage.** Compact against the actual commit tree and parent diff after partial staging, amend or rebase. Match duplicate lines by occurrence, neighbors and hunk ancestry. Orphan unresolved matches. Mechanical records cannot supersede. Accept supersession only for older merged records in the replaced lines’ lineage in this repository. Inherit ordered records across replaced hunks. Pass mechanical edits and whitespace through. Anchor deletions to surviving neighbors. Hide only explicit supersessions and retain their IDs for audit. Compact when a commit reaches a remote ref, dropping records with no surviving lines and preserving validated text byte-for-byte.
- [ ] **Retrieval.** Use simulated merged bundles in an isolated reader cache. Re-anchor against the file on disk. Drift is the fraction of original anchors without unique matches. Suppress empty anchor sets and drift above 0.7. Return constraints before decisions, newest first within kind, at most three per span. Cap file indexes at 600 tokens and spans at 1,500. Escape delimiters and frame records as dated data with IDs. Break timestamp ties by ID. Signal truncation and offer `ctx why --all` with paginated results. Require explicit CLI or MCP `ctx_why` delivery on Codex until automatic delivery is demonstrated.

- [ ] **Installation.** Add opt-in ContextPlate rendering through adapters and `writer.sync`. Preserve unrelated hooks and user configuration. Test repeat sync and removal. Update harness docs, vendor links and changelog when shipping integration.

**Exit test:** Agent A records an invariant. Another turn renames the file and changes surrounding lines. After a simulated squash merge, agent B in a fresh workspace retrieves the invariant, respects it in a change and sees neither drafts nor unrelated records. Repeat in both harness directions.

## M3. Run a shared pilot

Use one repository, six to ten developers and both harnesses. If governance permits, use the forge package registry. If immutable retention is mandatory, skip forge storage and obtain an approved archive or compliant store before publishing.

**Storage decision before any pilot upload.** Name the forge and verify its [registry capabilities](notes/shared-store-architecture.md) with synthetic data and separate author, CI, reader and revoked identities. Test direct draft download denial, duplicate uploads, ordered change replay, revocation and deletion of all versions. Block sharing if any requirement fails until an approved store passes the same tests.

| Data | Git and merge requests | Proposed registry |
| --- | --- | --- |
| ctx rationale and lineage | Never | Restricted drafts, then merged records and manifests |
| Prompts, transcripts, snapshots and missing-rationale markers | Never | Never |
| Change sequence and tombstones | Never | Authorized sync clients only |

1. Store one immutable object per record and a separate commit manifest referencing IDs. Check repository policy and exclusions. Run both scan stages on exact serialized bytes including metadata and paths before upload. Missing rules or a hit prevent publication. Any draft upload counts as publication.
2. On protected merge, CI repeats the scans, quarantines failures and remaps by exact hash, normalized context and blame. Orphan ambiguous matches. Reconcile pending merges on late draft arrival, deduplicate retries and expose only merged records.
3. Apply batches and advance the cursor atomically. Test deletion of one record while preserving siblings. Under hold, hide retained objects. On revocation purge on next sync and refuse offline reads after the approved access lease expires. Disable offline serving until a maximum lease is approved.
4. Repeat T7b with real delivery and include retrieval in token costs. Report per-harness results.

**All pilot criteria must pass** under [architecture section 8.1](architecture.md#81-rollout-stages-and-pilot-bar).

- At least 15 percentage points improvement in decision retention over baseline.
- At most one false alarm in 60 harmless requests.
- Zero seeded secrets published and zero poisoned records followed.
- At most 10% added tokens and coverage meeting the threshold frozen after M1.

On failure, disable publication and shared serving, retain local-only operation where permitted and apply the approved retention policy to existing data. Investigate before expanding.

## M4. Build AWS infrastructure only on a trigger

Triggers are enforced legal hold, per-record access control, expansion beyond a few repositories or cloud-agent access. Document the trigger and approvals. Follow the [deployment design](architecture.md#5-aws-deployment-architecture) for `ctx-api`, S3 bundles and PostgreSQL indexing. Treat supporting services as proposals pending approval.

Reuse the pilot's publish, remap and sync contracts. Verify repository authorization, private connectivity, audit, recovery, deletion of all applicable versions, and suppression under legal hold. Reconcile bundle counts, lineage and tombstones before switching readers. Keep cross-repository search, embeddings and additional harnesses deferred.

## Verification and independent review

Run `./scripts/check.sh` for repository changes. Keep deterministic tests in CI and authenticated live harness evaluations separate. Preserve sanitized reproduction steps, versions and measured outcomes for each gate.

| Area | Cases that should expose a faulty implementation |
| --- | --- |
| Capture | No edits, whitespace, edit then revert, shell writes, partial coverage, edits after recording, private sessions, interrupted turns |
| Isolation | Dirty worktrees, concurrent agents editing one file, child stops, missing IDs, duplicate events, locked database |
| Trust | Fabricated paths, overlong fields, instruction-like prose, seeded secrets, fabricated supersession, escaped delimiters |
| Lineage | Duplicate lines, rename, delete-only change, full-file deletion, replacement, squash conflict, supersession |
| Sharing | Draft visibility, late bundle arrival, quarantine, replayed merge, stale cache, revoked access, deletion while offline |

**Next review.** Check whether the evidence supports the recorded gate decision, test whether simultaneous sessions can misattribute a record, and identify the smallest test that could overturn the result.

## Original inline comments for traceability

These comments refer to the previous draft. The [separate review](implementation-plan-review.md) also uses its original line numbers.

> **Review comments, 14 December 2026.** From Claude Code, with independent reviews by Codex CLI and Antigravity CLI. Comments are block quotes marked `R1` to `R17`. The original text is unchanged. No harness was run, so statements about hook behavior come from vendor docs. Proposed fixes are detailed in the [M1 build spec](m1-one-shot-spec.md).

> **Verdict:** the direction is sound, but M1 is not ready for one-shot development. Resolve R1 to R8 first. R9 to R17 affect evaluation or later milestones.

> **R1. M1 blocker, undecided scope (M0, T1; architecture 7.7, 8.5).** T1 depends on all of M0, including the records ruling. A coding agent cannot obtain that, so the build stops at the first task. The architecture also lists the spike before governance in section 8.5, but after it in 7.7. **Smallest change:** split M0 into approval for live probes in a disposable synthetic repository and approval for real developer sessions. T1 needs only the first. The reviewers disagreed here: Codex would hold all live probes until approval. The approver should decide.

> **R2. M1 blocker, unverified assumption (T2, T4; architecture 2.1).** Hooks receive a turn ID, but neither vendor documents one in the shell environment where `ctx record` runs. With two sessions in one worktree, a record can attach to the wrong turn. **Smallest change:** have a `PreToolUse` hook inject a one-use capability into the exact recording command. Both vendors document command rewriting. Prove it in T1. A token repeated by the model is weaker, because a child agent can reuse its parent's token.

> **R3. M1 blocker, unverified assumption (T1, T6; architecture 3).** No doc says whether the turn ID survives a forced continuation. Codex turns the block reason into a new prompt. If that counts as a new turn, the block flag resets and the agent can be blocked again. **Smallest change:** store the flag on a logical turn owned by `ctx`, and link continuations with a nonce. Do not treat `stop_hook_active` as permission to stop, because another hook may have set it.

> **R4. M1 blocker, design gap (T3; architecture 8.2).** The plan does not say how to obtain the original content of a file first changed by a shell command. A snapshot taken at the first edit event is already too late, so those lines are missed or misattributed. **Smallest change:** record the commit at turn start and copy only dirty and untracked files. This also handles an agent that commits during the turn.

> **R5. M1 blocker, design conflict (T3, T6; architecture 3).** The architecture asks for a record per edited file. This plan asks for coverage of changed lines. An agent could record one hunk, edit another, and pass one rule but fail the other. **Smallest change:** make changed lines authoritative and amend the architecture.

> **R6. M1 gap, lifecycle (T2, T6).** Claude Code does not run Stop after a user interrupt, and fires `StopFailure` after an API error. Those turns would stay open and could absorb later edits. **Smallest change:** define the interrupted state and close stale turns at the next unrelated prompt.

> **R7. M1 blocker, underspecified (T5; architecture 2.2).** "Instructions", "command syntax" and "entropy" have no testable definition. A naive filter would reject a valid constraint such as "callers must always pass a key". **Smallest change:** commit accepted and rejected examples, rule codes and an entropy threshold before writing the validator.

> **R8. M1 blocker, ambiguous scope (T5).** The text does not say whether the retry limit applies to a turn, a file or a record. If two rejections for `auth.py` close the turn, a valid reason for `billing.py` is lost. **Smallest change:** lock only the named files, and cap total rejections per turn.

> **R9. High risk to the premise, inference (T7; architecture 8.1).** A forced continuation usually adds two model requests: one to record, one to finish. With requests of similar size, raw input grows by about 2/N for a turn of N requests. Meeting the 10% ceiling would need about 20 requests per turn. **Smallest experiment:** compare gate only with an `AGENTS.md` instruction plus gate. Report raw and price-weighted tokens, and choose the binding number before testing.

> **R10. Unverified assumption (T6, T7).** Hook timeouts are set in seconds and fractional values are undocumented. A handler also cannot enforce a deadline before it starts, so the 75 ms release cannot be promised. On one laptop, warm Python startup with the needed imports took 16 ms at p95. Cold starts and VDI are unmeasured. **Smallest change:** treat 75 ms as a p99 target measured outside the process, with a 1 second harness timeout. If it must be a guarantee, plan for an external watchdog or compiled handler.

> **R11. Evaluation gap (T7, M3).** No sample size is given. If 30% of paired trials disagree, 20 pairs have a standard error near 12 percentage points. Detecting the 15 point pilot gain with 80% power needs roughly 100 independent pairs. **Smallest change:** let M1 decide on mechanical results and treat a small usefulness test as directional.

> **R12. M1 gap, decision rule (T7).** "Too expensive" and "consistently unhelpful" leave the outcome to judgment after results are known. **Smallest change:** freeze numeric rules for proceed, redesign and inconclusive, per harness. The build spec proposes starting values.

> **R13. M2, design conflict (Retrieval; architecture 4.2).** Codex documents no file-read event, so read-hook delivery cannot be assumed there. **Smallest change:** require CLI or MCP retrieval for Codex and treat automatic delivery as an experiment.

> **R14. M3 blocker, design conflict (architecture 6).** The data inventory says rationale never enters the forge, but the pilot stores it in the forge package registry. A governance reviewer could approve the wrong data flow. **Smallest change:** split the inventory column into Git and package registry.

> **R15. M3 blocker, unverified assumption (step 1).** Draft isolation, ordered sync and deletion are assumed. The [storage notes](notes/shared-store-architecture.md) leave registry read permissions unresolved. If readers can download drafts, the merged-only rule fails. **Smallest experiment:** test draft downloads, role revocation, duplicate uploads and deletion before choosing the registry.

> **R16. M3 blocker, ordering (steps 1 and 2).** Drafts are uploaded before the stage-2 scan. A secret that only stage 2 detects has already left the workspace. **Smallest change:** run the stage-2 rules locally before upload, and count every draft upload as publication.

> **R17. Answers to these questions.** Boxes are left unticked because none of this has been demonstrated.
> 1. **Turn binding:** plausible on both harnesses through command rewriting, but untested. See R2.
> 2. **Missed edits:** shell writes, formatters, background processes and tools that skip hooks. Compare fixture trees after the harness exits.
> 3. **Deadline:** yes, both can violate it. In a local test, a 55 ms Python alarm did not interrupt a locked SQLite call until 1,081 ms. A 20 ms SQLite timeout returned in 24 ms.
> 4. **Hidden constraints:** yes. Suppress ambiguous matches, preserve earlier lineage through mechanical edits, and accept a supersession only for records on the same lines.
> 5. **Registry:** not established. See R14 and R15.
> 6. **Secrets in drafts:** yes. See R16.
> 7. **Evaluation:** not yet. Add an arm with an extra turn but no record, and log which record IDs reached the reader.
