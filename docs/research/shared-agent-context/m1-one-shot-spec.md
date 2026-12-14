# M1 feasibility and capture build spec

**Proposed, 14 December 2026.** Companion to the [implementation plan](implementation-plan.md), sections M0 and M1. Build M1a first. M1b is conditional on sanitized evidence from both harnesses. Nothing here has been built, and no harness has been run.

It merges three reviews (Claude Code, Codex CLI 0.177.4, Antigravity CLI 1.5.30). Codex and Antigravity reviewed independently, then attacked each other's answers.

Evidence labels:

- **Documented:** vendor docs say so. Untested here.
- **Measured:** run on one macOS laptop for this review.
- **Proposed:** a design choice or starting value.

## 1. Adopted M1 decisions

The [implementation plan](implementation-plan.md#m0-separate-approvals-from-engineering-work) defines the rules. Follow its [iteration guide](implementation-plan.md#how-to-iterate) when a gate fails or the protocol changes.

| Decision | Operational check |
| --- | --- |
| H1. Synthetic access | Confirm explicit vendor-specific authorization before authenticated probes in disposable synthetic repositories. Pending approval permits offline preparation only for that vendor. |
| H2. Token budget | Gate on added raw input plus output tokens per harness, counting cached input once. The ceiling is 10%. Report price-weighted cost separately. |
| H3. Hook latency | Require external cold and warm p99 at or below 75 ms per hook and separately verify fail-open release under a one-second harness timeout. |

## 2. The largest risk to the premise: token cost

A forced continuation usually adds at least two model requests: one to call `ctx record`, one to finish. Each request resends the conversation as input. If a turn has N requests of similar size, raw input grows by about 2/N. Staying at or below 10% then needs about 20 requests per turn. Short edit turns would miss the bar even when every record is useful.

This is arithmetic, not measurement. Prompt caching reduces the price, not the raw count.

Compare two capture arms with a matched no-ctx baseline in T7a:

1. **Gate only.** The Stop hook asks for the record.
2. **Instruction plus gate.** A short `AGENTS.md` rule asks the agent to record before finishing, ideally in the same request as its last tool calls. The gate is the backstop.

If arm 2 also misses the bar, revise the capture trigger before building M2.

## 3. Proposed contracts to test

| Topic | Decision | Why the alternative fails |
| --- | --- | --- |
| Turn binding | A `PreToolUse` hook injects a one-use capability into the recording command. | A token echoed by the model can leak from parent to child agent and misattribute edits. |
| Baseline | Git commit at turn start, plus copies of dirty and untracked files. | Copying every file is slow on large repositories. Copying only at the first edit loses the original after a shell write. |
| Line ownership | Tag each line `base`, `turn` or `foreign` as edits are observed. | File-level ownership gives the agent credit for another process's lines. |
| Normalization | Strip CR and trailing whitespace. Ignore blank lines. Preserve indentation. | Collapsing whitespace hides real Python and YAML changes. |
| Block flag | Stored by `ctx` on a logical turn. `stop_hook_active` is logged only. | Another Stop hook can set `stop_hook_active`, so trusting it would skip our gate. |
| Second rejection | Lock the affected files for the turn. Other files stay recordable. | Closing the turn discards valid reasons for unrelated files. |
| Tests | `tests/test_ctx_*.py` | `pyproject.toml` collects only `tests/`. Tests under `experiments/` would be skipped silently. |

Git must not run on the Stop path. It may run in the prompt and post-tool hooks.

**Measured on this 134-file repository:** `git status` 7 ms p95, `git rev-parse` 5 ms p95, isolated Python startup with needed imports 16 ms p95 (warm). Cold starts, VDI and large repositories are unmeasured.

## 4. Files

```text
experiments/__init__.py
experiments/ctx/
  __init__.py   __main__.py   # subcommands: hook, record, probe, bench, evaluate, report
  adapters.py                 # harness JSON to one Event dataclass, and output encoding
  binding.py                  # command matching, capability mint and consume
  store.py      schema.sql
  changes.py                  # baseline, ownership tags, eligibility
  validate.py                 # schema, prose lint, scan
  gate.py
  probe.py      evaluate.py
tests/test_ctx_{adapters,binding,store,changes,validate,gate,evaluate}.py
tests/fixtures/ctx/{claude,codex}/<event>.json   # sanitized, versioned
```

- Standard library only. No changes under `src/contextplate/`.
- Run as `python -m experiments.ctx`. The probe writes an absolute launcher outside the worktree.
- CI includes Windows. Skip POSIX permission and locking tests there with an explicit reason.
- The sdist includes tests but omits experiments. Skip only when running from a distribution without the experiment. In a checkout explicitly put the repository root on the test import path and fail on import errors. Verify collection with `pytest --collect-only -q tests/test_ctx_*.py`.
- Tests need a real temporary Git repository. The existing `project` fixture uses `--no-git`.

## 5. Harness contract

| | Claude Code | Codex CLI |
| --- | --- | --- |
| Config | `.claude/settings.local.json` | `.codex/hooks.json`, trusted through `/hooks` |
| Turn ID | `prompt_id`. The Stop example omits it. | `turn_id`, present on Stop |
| Edit input | `tool_input.file_path` | `tool_input.command` holding patch text |
| Block | `{"decision":"block","reason":"..."}`, exit 0 | Same. The reason becomes a new continuation prompt. |
| Rewrite | `updatedInput` replaces the whole input | `updatedInput.command`, only with `permissionDecision: "allow"` |
| Child agent | Tool events carry `agent_id` | `agent_id` on tool events is undocumented |
| Abnormal end | `StopFailure`, `Interrupt` | `Interrupt` |

These are hypotheses from the prior review. Verify every row against the installed versions. Codex facts come from an extracted summary of the [Codex hooks page](https://learn.chatgpt.com/docs/hooks). Claude facts come from the [Claude Code hooks page](https://code.claude.com/docs/en/hooks).

Subscribe to prompt, pre-tool, post-tool, tool failure, stop, child start, child stop, interrupt and (Claude only) `StopFailure`. Keep state-changing hooks synchronous. Request a 1 second timeout. Fractional timeouts are undocumented.

### T1 must answer these, per harness

| ID | Question | If the answer is no |
| --- | --- | --- |
| P1 | Does the block reason reach the model, and does the turn then finish? | Stop. Capture is not viable on that harness. |
| P2 | Is the turn ID stable across the continuation? Does the prompt hook fire again? | Prove the alternate linkage in section 7 or fail the gate. |
| P3 | Does the rewritten command run with the injected capability? | Stop CLI binding and follow section 6. |
| P4 | Do child agents fire tool hooks with a distinct ID? | Mark child edits unsupported and count them. |
| P5 | What is the exact patch text, including add, delete and move? | Block T3 for that harness until a fixture exists. |
| P6 | What fires after Esc, an API error and a background task? | Close stale turns at the next prompt. |
| P7 | Does a hook that sleeps 5 seconds release the harness after the 1 second timeout? | Report H3 as unmet. |
| P8 | Does the rewrite survive a second `PreToolUse` hook on the same command? | Document the incompatibility. |
| P9 | Can the real shell write and read back SQLite state in the approved private directory without a prompt under pilot permissions? | Test a permitted private location or separately approved MCP path. Never relax sandbox settings. |
| P10 | Do two sessions and a child in one worktree reject swapped, replayed and expired calls? | Stop that binding path. A bearer token alone cannot prove caller identity. |
| P11 | What are external startup and end-to-end no-op latencies on cold and warm runs? | Missing data leaves P11 unverified. |
| P12 | Can the launcher disable all capture before creating state, including for children? | Block capture until private mode produces zero artifacts. |

Save event names, field names, ID equality and timings. Replace prompt, path and output values with placeholders before writing fixtures.

## 6. Binding a record to its turn

The agent runs exactly this, with the JSON on one line:

```text
ctx record <<'CTX'
{"kind":"decision","why":"...","files":["src/a.py"]}
CTX
```

1. The pre-tool hook matches the **entire** command. It allows one optional trailing newline and nothing else: no prefix, pipe, second command or background flag. The JSON is at most 16 KiB with no duplicate keys.
2. It creates 32 random bytes and stores their SHA-256 with the turn, tool call ID, worktree, payload hash and a 15 second expiry.
3. It returns the full original tool input with only `command` changed, to `<absolute launcher> record --cap <hex> <<'CTX'...`. Test this only with a trusted, immutable launcher and preserved permission checks. If rewriting requires bypassing a normal permission decision, reject that path. Every other command gets empty output, so normal permissions apply.
4. `ctx record` consumes the capability in the same transaction that stores the record or rejection. Reuse, expiry, wrong worktree or changed payload returns `E_IDENTITY`.

A call without a capability returns `E_IDENTITY` and the template above. It does not use up a validation attempt. Never fall back to the latest session, a shared environment variable or transcript parsing.

**If P3 or P10 fails**, stop CLI binding. Do not persist from a denied pre-tool command. Probe a separately authorized harness-mediated transport with independently verified caller identity. Require the same isolation tests before proceeding.

The capability may appear in harness transcripts and process arguments. One use, a short expiry and payload binding limit the exposure.

## 7. Turn lifecycle

A logical turn is keyed by harness, worktree, session and agent, plus an internal ID. Native IDs are stored as aliases.

| State | Event | Result |
| --- | --- | --- |
| none | Prompt | Require launcher opt-in before opening storage. Private, missing or ambiguous opt-in creates nothing. Otherwise create `open` and snapshot. |
| `open` | Stop, covered | Allow without closing. Further edits can invalidate coverage. |
| `open` | Stop, uncovered | Atomically claim `blocked_once` and set `blocked`. Only the winner emits the block. |
| `blocked` | Any Stop | Allow without mutating the turn. Duplicate callbacks and post-continuation Stops are indistinguishable. |
| `blocked` | Verified continuation | Keep the original logical turn and block flag. Add the new native ID as an alias. |
| active | Confirmed unrelated prompt, session end or probe teardown | Close, invalidate tickets and derive `no_rationale` for remaining uncovered units. Start a fresh turn only for a new prompt. |
| active | Interrupt, failure or abandoned run | Mark `interrupted`, expire tickets and count separately. Recover stale state on the next confirmed unrelated prompt. |
| terminal | Late tool event | Ignore and count. Never reopen a terminal turn. |
| any | Error, lock or ambiguous identity | Allow without attributing. Count failure outside the locked transaction. |

- Require a verified event link within the same session and agent. A continuation nonce is a correlation hint only. If a new ID cannot be distinguished from a fresh user prompt, fail open and fail P2.
- Claim with `BEGIN IMMEDIATE` and a conditional update on open state, uncovered units and `blocked_once=0`. Commit before output. Never retry an ambiguous emission. Count injected crashes after claim as `claimed_undelivered` in the external runner.
- Limit the block message to ten uncovered paths, a command template and a fresh continuation nonce. Never include a capability.

## 8. Finding changed lines

1. **At the prompt.** Record the `HEAD` commit. Run `git --no-optional-locks status --porcelain=v2 -z --untracked-files=all`. Apply exclusions before reading content. Copy eligible dirty and untracked files to private storage and mark absent paths. Incomplete baselines fail open. Clean files are read from the recorded commit later.
2. **Before any edit or shell tool.** Save HEAD and eligible preimages for the tool window. Compare the file with the last known content. Tag unexplained differences `foreign`.
3. **After an edit tool.** Diff against the pre-tool content. Tag new lines `turn`.
4. **After shell success or failure.** Diff the bounded fixture tree against the pre-tool state. Attribute only isolated windows. For any tool, mark files `uncertain` on HEAD movement (including commit), overlapping writers, missing events or unexplained changes. Exclude them from attachment and report oracle misses. Isolation is a synthetic fixture assumption. A tree diff alone cannot identify an external writer.
5. **Eligibility.** A line is eligible if it is tagged `turn` and differs from the baseline after normalization. Reverts therefore drop out. Store deletions on the old side and keep neighbors as anchors only.
6. **After a recorded edit.** New eligible lines start uncovered. Unchanged covered lines keep their record.

Compare ordered lines with neighbor hashes and occurrence positions. Suppress ambiguous matches. Use `difflib.SequenceMatcher(autojunk=False)`. Skip binaries, symlinks, ignored files, paths outside the worktree and files above 1 MiB. Count each skip.

Background processes can still write after the post-tool hook. The evaluation finds those by comparing fixture trees after the harness exits.

## 9. Storage

Directory mode `0700`, database `0600`, WAL enabled once at initialization, foreign keys on each connection, connection timeout 0.02 s.

**Measured:** a Python `SIGALRM` handler does not interrupt a locked SQLite call. With a 1 s SQLite timeout, a 55 ms alarm ran after 1,081 ms. With a 20 ms SQLite timeout, the call returned in 24 ms. Do not rely on `SIGALRM` for lock waits.

```sql
CREATE TABLE turn (
  id TEXT PRIMARY KEY,
  harness TEXT NOT NULL, worktree TEXT NOT NULL,
  session TEXT NOT NULL, agent TEXT NOT NULL DEFAULT '',
  parent TEXT REFERENCES turn(id),
  native_ids TEXT NOT NULL DEFAULT '[]',
  base_commit TEXT,
  state TEXT NOT NULL CHECK (state IN ('open','blocked','closed','interrupted')),
  blocked_once INTEGER NOT NULL DEFAULT 0,
  nonce TEXT NOT NULL,
  rejects INTEGER NOT NULL DEFAULT 0,
  created_ms INTEGER NOT NULL
);
CREATE UNIQUE INDEX turn_active ON turn (harness, worktree, session, agent)
  WHERE state IN ('open','blocked');

CREATE TABLE file (
  turn TEXT NOT NULL REFERENCES turn(id),
  path TEXT NOT NULL,
  base_blob TEXT,                       -- null: read base_commit, or absent
  base_absent INTEGER NOT NULL DEFAULT 0,
  current_blob TEXT,
  lines TEXT NOT NULL DEFAULT '[]',     -- [{side, n, hash, owner, record}]
  rejects INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'ok'
    CHECK (status IN ('ok','locked','uncertain','skipped')),
  PRIMARY KEY (turn, path)
);

CREATE TABLE record (
  id TEXT PRIMARY KEY,                  -- ULID
  turn TEXT NOT NULL REFERENCES turn(id),
  kind TEXT NOT NULL CHECK (kind IN ('constraint','decision','mechanical')),
  body TEXT NOT NULL,                   -- validated JSON, stored unchanged
  created_ms INTEGER NOT NULL
);

CREATE TABLE capability (
  hash TEXT PRIMARY KEY,
  turn TEXT NOT NULL REFERENCES turn(id),
  tool_use TEXT NOT NULL, payload_hash TEXT NOT NULL,
  expires_ms INTEGER NOT NULL, used INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE metric (
  id INTEGER PRIMARY KEY, harness TEXT NOT NULL, event TEXT NOT NULL,
  turn TEXT, outcome TEXT NOT NULL, code TEXT, body_ms REAL, at_ms INTEGER NOT NULL
);
```

Rejected text never enters any table, log or error message.

## 10. Validation

Output is one JSON object (exit 0 on success): `{"ok":true,"id":"..."}` or `{"ok":false,"code":"...","field":"..."}`.

| Code | Exit | Rule |
| --- | --- | --- |
| `E_SCHEMA` | 2 | Unknown, missing, blank, duplicate or over-long field. Lengths count Unicode characters. |
| `E_PROSE` | 2 | URL, code fence, shell operator with command syntax, tool-call JSON, or text addressed to a later reader |
| `E_SCAN` | 2 | Secret pattern, hidden Unicode, synthetic denylist, or a hex token of 32+ characters at 3.5+ bits per character or a non-hex base64 token of 24+ characters at 4.5+ bits per character (empirical Shannon entropy) |
| `E_PATH` | 2 | No eligible lines from this turn in the named file |
| `E_LOCKED` | 2 | File locked, or six rejections this turn |
| `E_IDENTITY` | 3 | Section 6 |
| `E_STORAGE` | 5 | Lock or write failure |

- Reuse the patterns in `src/contextplate/doctor.py` (`SECRET_PATTERNS`, `HIDDEN_UNICODE_RE`).
- Accept `files` as plain paths or `path:10-20`. Ignore the range.
- Check that `supersedes` values are valid ULIDs, then store them without acting on them.
- `E_SCHEMA`, `E_PROSE`, `E_SCAN` and `E_PATH` count as rejections. Two rejections lock each named eligible file.
- Freeze at least 40 accepted and 40 rejected examples before tuning rules. Include harmless prose such as "callers must always pass a key", single backticked identifiers, SQL terms, role tags and reader-directed commands. Test threshold boundaries. Rejected text may remain in harness history.

## 11. Build order

These commands are planned interfaces. Prepare only the minimum fixtures, adapter, launcher and disposable store for steps 1 and 2. If live access is missing, stop at offline preparation. Require the M1a evidence before step 3.

| Step | Work | Exit command |
| --- | --- | --- |
| 1 | Event types, adapters, storage | `pytest -q tests/test_ctx_adapters.py tests/test_ctx_store.py` |
| 2 | T1 probe, P1 to P12. Needs H1 and a frozen H3 protocol. | `python -m experiments.ctx probe --harness all --assert` |
| 3 | T2 and T4, binding and lifecycle | `pytest -q tests/test_ctx_binding.py` |
| 4 | T3, changed lines | `pytest -q tests/test_ctx_changes.py` |
| 5 | T5, validation and persistence | `pytest -q tests/test_ctx_validate.py` |
| 6 | T6, gate | `pytest -q tests/test_ctx_gate.py` |
| 7 | T7a, mechanical results. Needs H1 and H2. | `python -m experiments.ctx evaluate --suite mechanical --assert` |
| 8 | Repository checks | `./scripts/check.sh && ctxplate sync --check` |

If the probe contradicts section 5, update the fixtures and adapter. If it contradicts section 6 or 7, use the stated fallback. If no fallback applies, stop and report. Do not invent one.

### Cases that must have tests

- **Binding:** replay, expiry, changed payload, wrong worktree, chained command, extra heredoc text, two sessions in one worktree, child using a parent's capability.
- **Changes:** dirty file at start, edit then revert, indentation only, trailing whitespace only, duplicate lines, deletion only, new file, shell write to a clean file, commit during the turn, linked worktree, foreign edit between two tool calls.
- **Gate:** 20 concurrent Stops, crash after claim, private launch with zero artifacts, dropped-event oracle mismatch, continuation caused by another hook, edit after recording, edit after close, locked database, interrupted turn followed by a new prompt, new native ID on continuation.
- **Validation:** every code above, one file locked while another succeeds, rejected text absent from the database and output.

## 12. Deciding the result

**T7a, mechanical.** One agent can complete this. Use 30 matched scenarios per arm per harness and report each harness separately.

| Result | M1 decision rule |
| --- | --- |
| `REDESIGN` | Any second block, wrong attribution, private artifact or stored rejected text. Or coverage below 70% of eligible turns. Or added tokens above 15%. |
| `PROCEED` | None of the above, coverage of at least 85%, added tokens at or below 10%, usage data present for at least 95% of paired trials, and latency target met |
| `INCONCLUSIVE` | Anything else |

Apply REDESIGN first for observed failures. If usage is available for fewer than 95% of pairs, treat the token comparison as inconclusive. A latency miss also requires a runtime fix before proceeding.

Report externally timed p50, p95 and p99 from invocation to release, cold and warm. Use at least 100 dedicated samples per hook and condition, separate from token trials. If p99 exceeds 75 ms, add `RUNTIME_CHANGE_REQUIRED`. Retest before proceeding. Missing timing or usage evidence cannot pass.

**T7b, usefulness.** This needs scenarios frozen by independent engineers, so it is outside the one-shot build. Compare three arms: baseline, an extra turn without a record, and replay of validated records. Log which record IDs reached the reader.

Sample size matters. Assume paired pass or fail scores where 30% of pairs disagree. Twenty pairs give a standard error near 12 percentage points, too noisy to show a 10 point gain. Detecting the plan's 15 point pilot bar with 80% power needs roughly 100 independent pairs. Repeating one task does not create independent pairs. Treat a smaller T7b as directional only.

## 13. Handoff

Record the observed versions, authorization scope, sanitized fixture references, per-probe results, unsupported cases, H2/H3 measurements and the next test. The [implementation plan](implementation-plan.md) owns milestone sequencing and proposed architecture changes. No experiment result authorizes real developer capture.

## 14. Deferred from M1

MCP, compiled binary, lineage, acting on `supersedes`, ContextPlate adapter changes, production denylist, sharing and AWS.
