# Review comments on `implementation-plan.md`

**14 December 2026.**

**Reviewed:** [implementation-plan.md](implementation-plan.md) (158 lines).
**Supporting docs:** [architecture.md](architecture.md), [notes/terminal-harness-surfaces.md](notes/terminal-harness-surfaces.md), and [pyproject.toml](../../../pyproject.toml).
**Reviewers:** Synthesized from independent reviews by Antigravity, Codex CLI (`gpt-6.3-astra`), and Claude CLI (cross-checking Codex's findings). No live harness probes or tests were run for this review.

Citation key: `PLAN:L56` is line 56 of `implementation-plan.md`; `ARCH:L157` is line 157 of `architecture.md`; `NOTES:L48` is line 48 of `notes/terminal-harness-surfaces.md`.

---

## 1. Verdict

**Revise before handing M1 to an implementation agent.**

The milestone ladder, isolation of the M1 experiment from ContextPlate, and refusal to commit to production storage before proving capture are the right calls. However, M1 specifies desired outcomes without specifying the mechanisms that make attribution trustworthy. An agent attempting to one-shot M1 today would have to invent harness behavior and could produce passing tests with silent misattribution or sandbox failures.

**Highest-leverage structural change:** split M1 into two phases:

1. **M1a (Feasibility Gate, T1):** Run live probes on Claude Code and Codex CLI in a disposable synthetic repo to prove turn binding, sandboxed SQLite writes, forced continuation, subagent payloads, and no-op hook latency. Freeze sanitized JSON fixtures.
2. **M1b (One-Shot Core, T2 to T7):** Implement the capture engine in one shot against a normative specification appendix (section 5 below) and the frozen M1a fixtures.

**Note on M0 gating T1:** M0 currently blocks T1 on a written books-and-records ruling (`PLAN:L56`). A synthetic disposable-repo probe touches no real developer sessions. Gate real sessions and the M3 pilot on M0, not M1a (confirm with the approver that synthetic prompts sent to model vendors are acceptable).

---

## 2. Answers to the seven reviewer questions

| # | Question (`PLAN:L150-L156`) | Classification | Assessment | Priority |
| --- | --- | --- | --- | --- |
| 1 | Bind `ctx record` to the originating turn without trusting agent-supplied IDs or transcripts? | Unverified assumption | **Unproven.** Hook payloads carry session/turn IDs, but a shell child process does not. `CLAUDE_ENV_FILE` (`NOTES:L48`) is session-scoped and cannot separate turns or parallel subagents; Codex has no documented equivalent. | **M1 blocker** |
| 2 | Which edits bypass observation, and how to detect misses independently? | Missing mechanism | Shell writes (`sed -i`, formatters, generators), MCP tools, background processes, failed commands that still write, and opted-out tool paths. Detect misses using an independent scripted filesystem oracle outside hook telemetry. | **M1 blocker** |
| 3 | Can cold process startup or a locked DB violate the 75 ms deadline before app timeout logic runs? | Design conflict | **Yes.** Interpreter startup and OS scheduling precede Python timeout logic, and an unbounded SQLite lock wait defeats the budget. | **M1 blocker** |
| 4 | Can `mechanical`, ambiguous line matches, or unrelated `supersedes` hide a valid constraint? | Design gap | **Yes.** All three can suppress or misattach constraints; the 3-record serving cap can also hide an active constraint on hot lines. | M1 validation / M2 lineage |
| 5 | Does the forge registry support draft isolation, authz, ordered sync, and deletion? Reconcile with `ARCH` §6. | Design conflict + unverified | **Direct contradiction.** `ARCH:L332` (§6 Data inventory) marks Forge/git as **No** for agent-written records, while `ARCH:L21,L501` and `PLAN:L112` store pilot bundles in the forge package registry. Registry semantics are unnamed and unverified. | **M3 blocker** |
| 6 | Can a seeded secret reach draft storage before CI detects it? | Design conflict | **Yes, by design.** Stage-2 scanning runs in CI after merge (`ARCH:L408`), after immutable draft upload on push (`ARCH:L387`). Any draft upload must count as publication. | **M3 blocker** |
| 7 | Does evaluation separate better rationale from extra inference time and prove reader delivery? | Evaluation gap | **No.** Paired trials confound extra inference/reflection turns, recording, and retrieval, and do not prove the reader actually received the record in context. | **M1 eval blocker** |

---

## 3. M1 blockers

### B1. No trusted turn-binding mechanism for `ctx record`
- **Where:** `PLAN` M1 (T1, T2, T4, `L56-L60`); `ARCH` §2.1, §3; `NOTES` Q1 `L48`, Q2 `L126-L133`.
- **Type:** Unverified assumption.
- **Failure scenario:** Two sessions (or a parent and subagent) share a worktree and both edit `payments.py`. Session A invokes `ctx record` via shell. Because `ctx record` only sees JSON on stdin and `cwd`, it cannot tell which session or logical turn launched it. Even with one session, a delayed background command can outlive its turn.
- **Impact:** Silent misattribution of rationale to the wrong turn, or `ctx record` unable to bind without falling back to "latest active session" (which `PLAN:L57` forbids).
- **Smallest fix:** Have the runtime mint a random one-time capability bound to `(harness, session_id, native_turn_id, agent_id)`, storing only `ticket_sha256` in SQLite. Evaluate two delivery paths in M1a/T7:
  1. **Stop-block ticket (baseline):** Winning Stop hook embeds the ticket in `reason`; agent echoes the runtime-issued capability in `ctx record`. Proves the block reason reached the model and works identically for CLI and MCP.
  2. **`PreToolUse` rewrite or `UserPromptSubmit` ticket (lower token cost):** Avoids forcing a continuation turn on every edit turn, and `PreToolUse` injection avoids leaking a model-echoed token to child agents.
  If neither binds cleanly on a harness, return `IDENTITY_UNBOUND`, allow Stop, and report the unsupported path.

### B2. Harness sandboxes and approval prompts may block `ctx record` writes
- **Where:** `PLAN` M1 (T4, T5, `L59-L60`); `ARCH` §8.2 (`L521`).
- **Type:** Unverified assumption.
- **Failure scenario:** Hooks run outside the agent's tool sandbox and write to `~/.ctx/ctx.db` cleanly. When the agent runs `ctx record` via its shell tool, Codex `workspace-write` denies writes outside the workspace and temp roots, or the harness prompts the user for shell approval (breaking "no human step").
- **Impact:** 0% capture coverage in realistic sandboxed mode despite passing local unit tests.
- **Smallest fix:** Require M1a (T1) to execute a real SQLite write through each harness's shell tool under pilot sandbox and approval settings. If denied, select a narrow writable path or MCP before M1b rather than weakening the sandbox.

### B3. Duplicate-Stop race can finalize `no_rationale` prematurely
- **Where:** `PLAN` M1 (T6, `L47-L50,L61`); `ARCH` §3 (`L159-L162`).
- **Type:** Missing concurrency specification.
- **Failure scenario:** Two Stop events fire concurrently for the same turn. Process 1 atomically claims `block_claimed = 1` and emits a block. Process 2 sees `block_claimed = 1`, assumes this is the second Stop after continuation, marks all uncovered lines `no_rationale`, and allows completion while Process 1 is still waiting for the agent to record.
- **Impact:** A boolean prevents duplicate blocking, but does not prevent duplicate finalization. Valid records are lost or racing against a closed turn.
- **Smallest fix:** Claim the block inside `BEGIN IMMEDIATE` by updating `block_claimed_at` and `ticket_sha256` only where null and uncovered lines exist; emit a block only if `rowcount == 1`. **Stop must never finalize `no_rationale`.** The losing Stop returns allow without mutating state; derive `no_rationale` only at turn close. Also treat `stop_hook_active` as a secondary guard only (another Stop hook may have set it).

### B4. Direct conflict between file-level and line-level coverage
- **Where:** `ARCH` §3 (`L157`: "Record exists for every edited file?"); `PLAN` M1 (T3, T5, T6, `L58-L61,L88`).
- **Type:** Design conflict.
- **Failure scenario:** Agent edits hunk A in `payments.py`, records a reason for `payments.py`, then edits hunk B in `payments.py` in the same turn and stops. `ARCH` §3 allows Stop because a record exists for `payments.py`; `PLAN` T3 requires later edits to invalidate earlier coverage.
- **Impact:** Different agents implementing `ARCH` vs. `PLAN` will build incompatible coverage gates.
- **Smallest fix:** Freeze one authoritative predicate across both docs: the agent names files, the runtime attaches the record to currently uncovered line units in those files, later edits create new uncovered line units, and Stop checks `uncovered_count > 0` from precomputed state.

### B5. Shell writes, `HEAD` moves, and unsafe whitespace-only skipping
- **Where:** `ARCH` §2.2 rule 2 (`L141`), §3 (`L168`), §8.2 (`L522`); `PLAN` M1 (T3, `L58,L140`).
- **Type:** Design conflict and missing algorithm.
- **Failure scenarios:**
  1. Agent runs `sed -i` via shell. T3 detects the file change and Stop asks for a record, but `ARCH` §2.2 rule 2 restricts `files` to edit-event paths and rejects the record.
  2. Agent runs `git pull` or `git checkout` during a turn, attributing external commits to the agent's turn.
  3. On Claude Code, a failed shell command (`PostToolUseFailure`) partially writes a file before exiting non-zero.
  4. Stripping all whitespace makes Python/YAML indentation changes (e.g. dedenting a line out of an `if` block) look "whitespace-only" and skip the gate.
  5. `ARCH` §8.2 snapshots only tracked modified files, missing newly created or pre-existing untracked files.
- **Impact:** Rejected valid records, false attribution of external code, or silent bypass of semantic indentation bugs.
- **Smallest fix:**
  - Define the edit set as structured edits (`PreToolUse`/`PostToolUse`) plus unambiguous shell-window deltas (including `PostToolUseFailure`), excluding windows where `HEAD` moved or concurrent writers touched the file.
  - Capture dirty and eligible untracked files in the turn baseline.
  - For M1, treat only trailing whitespace, line endings, and blank lines as non-semantic. Preserve leading indentation and compare ordered sequences with neighbor hashes, never bare hash sets.

### B6. 75 ms deadline cannot be guaranteed inside Python
- **Where:** `PLAN` M1 (`L23,L90`); `ARCH` Principle 4 (`L32`), §3 (`L164`); `NOTES` Q1 `L74`.
- **Type:** Design conflict.
- **Failure scenario:** Cold Python startup plus SQLite lock contention exceeds 75 ms before application timeout logic executes. Separately, `NOTES:L74` suggests `async: true` for capture hooks, which races with Stop reading prepared state.
- **Impact:** Missed deadlines or flaky coverage if hooks run asynchronously.
- **Smallest fix:**
  - Keep capture hooks synchronous (reject `async: true` for state-mutating hooks).
  - Run hooks with `python3 -I -S` and a direct script; benchmark a no-op hook first.
  - Use tightly bounded SQLite `busy_timeout` (e.g. 20 ms on Stop, 2 s on `ctx record`), failing open on lock timeout.
  - Treat 75 ms as a measured p99 target for M1 with the harness hook timeout (1 s) as the hard backstop; if Python startup alone violates 75 ms, that measurement triggers a compiled hook binary in M2. *(Codex suggested an external watchdog wrapper; Claude rightly pushed back that a per-hook wrapper adds its own startup cost in M1.)*

### B7. Turns that never reach Stop leak open state
- **Where:** `PLAN` M1 (T2, `L57,L140`); `NOTES` Q1 `L14`, Q2 `L99`.
- **Type:** Missing lifecycle edge case.
- **Failure scenario:** User hits Esc (`Interrupt` on Codex) or an API error fires (`StopFailure` on Claude Code). Stop never runs, leaving the turn open and its capability ticket unexpired.
- **Impact:** Next turn may collide with stale state or lose visibility into dropped turns.
- **Smallest fix:** Subscribe to `Interrupt` and `StopFailure` where available, and have `UserPromptSubmit` close any prior open turn in the same session as `interrupted`, expiring its ticket. Report interrupted turns separately.

### B8. Repository CI silently skips `experiments/ctx/tests/`
- **Where:** `PLAN` (`L23,L136`); [pyproject.toml](../../../pyproject.toml#L59-L62).
- **Type:** Concrete repository trap.
- **Failure scenario:** `pyproject.toml` sets `pythonpath = ["src"]` and `testpaths = ["tests"]`. Deterministic M1 tests placed under `experiments/ctx/tests/` will not be collected by `pytest` or `./scripts/check.sh`.
- **Impact:** Unverified M1 code passes CI with zero tests executed.
- **Smallest fix:** Place deterministic tests in `tests/test_ctx_*.py` (or `tests/experiments/ctx/` with unique module basenames) guarded by `pytest.importorskip("experiments.ctx")` so sdist builds remain clean. Keep authenticated live probes outside default pytest discovery.

### B9. Evaluation confounds extra inference time and unproven delivery
- **Where:** `PLAN` M0 (`L33`), M1 T7 (`L92-L94`).
- **Type:** Evaluation design gap.
- **Failure scenario:** A forced continuation gives the writer an extra reasoning pass, improving code quality even if the reader never sees the rationale. Conversely, a reader might succeed from code alone even if the hook failed to deliver the record.
- **Impact:** False positive on the 15-point improvement bar or misdiagnosed failures.
- **Smallest fix:** Add a placebo arm (matched neutral continuation without rationale delivery), log served record IDs to verify delivery, and separate M1 feasibility criteria (positive controls, zero misattribution, zero repeat blocks) from M3 quantitative coverage targets. Also test proactive recording (`AGENTS.md` / prompt-time ticket) vs. reactive Stop-only gating because a forced Stop continuation adds ~2 full-context requests per turn and may blow the 10% token budget on short turns.

---

## 4. M2 to M4 risks (track now, do not block M1a)

| Milestone | Issue & citation | Failure scenario | Smallest resolution |
| --- | --- | --- | --- |
| **M2** | **`mechanical` and `supersedes` abuse** (`ARCH` §2.1, §4.1, §8.3) | Agent labels a substantive change `mechanical` (dropping new rationale) or names an unrelated valid ULID in `supersedes` (hiding an active constraint). | Preserve inherited constraints on `mechanical`; forbid `mechanical` from carrying `supersedes`; restrict `supersedes` to same-repo, older, merged records in the replaced lines' lineage. |
| **M2** | **Duplicate-line lineage ambiguity** (`ARCH` §4.1, §8.2 `L524`) | Two identical `return None` lines in one file share a `line_hash`; the proposed lineage key cannot distinguish them. | Key lineage with occurrence ordinal, hunk ancestry, and neighbor context hashes; orphan ambiguous matches. |
| **M2** | **Commit compaction vs. partial staging / rebase** (`ARCH` §4.1, §7.2) | Developer stages half a file, amends, or rebases across multiple turns; turn-level records attach to code that never shipped. | Compact against the actual commit tree and its parent diff, not raw turn history. |
| **M2** | **Drift formula & 3-record cap** (`ARCH` §4.2 `L232-L233`) | Four active constraints sit on one hot span; drift > 0.7 has no defined denominator. | Define the drift denominator, tie-breaking, and a truncation indicator pointing to `ctx why --all`. |
| **M3 blocker** | **Forge data-inventory contradiction & unverified registry semantics** (`ARCH` §6 `L332` vs. §8.1 `L501`; `PLAN` `L112,L154`) | `ARCH` §6 excludes rationale from the forge, yet M3 uses the forge package registry. Ordinary repo readers may be able to download draft packages directly. | Split `ARCH` §6 into Git/MR vs. Forge Package Registry, get sign-off, name the forge product, and run a capability spike proving draft ACL isolation, ordered sync, and deletion with separate test identities. |
| **M3 blocker** | **Secret reaches draft storage before Stage-2 scan** (`ARCH` §7.2-7.3; `PLAN` `L114-L115,L155`) | A secret that bypasses stage-1 is uploaded as an immutable draft bundle on push, before CI runs stage-2 at merge. | Run identical stage-1 + stage-2 rules on the exact serialized bundle (including paths/metadata) **before** upload; count any seeded secret in draft storage as a pilot failure. |
| **M3 / M4** | **Deletion granularity vs. commit bundles** (`ARCH` §7.5 `L450` vs. §8.2 `L523`) | Multiple records are packed into one immutable commit bundle, while §7.5 deletes individual objects. Deleting one record wipes unrelated rationale in the same commit. | Store one immutable object per record plus a separate lineage manifest (starts in M3 pilot bundles, not just M4 S3). |
| **M3** | **Publish/merge race & offline revocation** (`ARCH` §7.2-7.5) | Merge CI runs before the author's background publisher uploads the draft; a revoked user keeps reading local SQLite cache indefinitely. | Define late-bundle reconciliation/retry on merge and an explicit offline cache TTL reconciled with revocation policy. |

---

## 5. Minimum spec appendix needed to one-shot M1b

Before delegating M1b to a coding agent, freeze these seven short contracts (either as an appendix to `implementation-plan.md` or in a companion build spec):

1. **S1. Harness Adapter Contract:** Sanitized M1a JSON fixtures pinned to exact CLI versions, mapped into one `NormalizedEvent` dataclass. Core logic never inspects raw vendor payloads.
2. **S2. Identity & Lifecycle State Machine:** Logical turn states (`open`, `awaiting_record`, `closed`, `interrupted`), child turns with independent `block_claimed` and `parent_id`, capability TTL, and an explicit launch-time private-session signal checked before snapshotting.
3. **S3. Disposable SQLite DDL & Transactions:** Exact tables (`turn`, `turn_file`, `change_unit`, `record`, `attempt`), `0700`/`0600` permissions, WAL enabled once at init, `PRAGMA foreign_keys=ON` per connection, `BEGIN IMMEDIATE` Stop claim, and `claimed_undelivered` counter on crash-after-commit.
4. **S4. Attribution & Diff Algorithm:** Bounded fixture eligibility rules (binary, ignored, max size, symlink policy), `SequenceMatcher(autojunk=False)`, ordered line units with neighbor hashes, explicit `deletion` unit, and `ambiguous` marking on outside writes or `HEAD` movement.
5. **S5. Recording & Validation Contract:**
   - UTF-8 JSON on stdin (16 KiB max), reject duplicate keys and unknown fields, path strings only in M1, quoted heredoc (`<<'EOF'`) in Stop instructions so apostrophes do not break shell quoting.
   - Exact CLI exit codes (`0` accepted, `2` rejected, `3` unbound identity, `4` operational error) and JSON stdout schema (`status`, `rule`/`code`, `field`, `retry_allowed`).
   - **Golden lint corpus:** freeze at least 40 valid engineering constraints (explicitly allowing `"must"`, `"never"`, `"do not"`, single backticked identifiers, SQL/code terms) and 40 adversarial strings (URLs, code fences, role tags, shell commands, reader-directed meta-instructions). Use separate hex vs. base64 entropy thresholds.
   - Document that rejected text still appears in the harness transcript even when kept out of `ctx` storage and diagnostics.
6. **S6. M2-Ready Python Seam:** Keep stdlib-only typed boundaries: `normalize_event`, `resolve_binding`, `observe_changes`, `validate_record`, `persist_record`, `claim_stop`, `encode_response`.
7. **S7. Deterministic vs. Live Test Matrix:** Deterministic subprocess tests under `tests/` (20 concurrent Stops, locked DB, crash after claim, dropped-event oracle check, golden lint corpus, private-session zero-artifact check) kept separate from opt-in live harness probes and multi-arm evaluations.
