# `ctx` Architecture: High-Level Design (HLD) and Low-Level Design (LLD) — v2

11 Dec 2026 (Revised after design review in [ctx-hld-lld-review.md](__legacy__ignore_ctx-hld-lld-review.md); full end-to-end component, data-flow, state-shift, and process-flow diagrams in [ctx-diagrams.md](__legacy__ignore_ctx-diagrams.md))

> **Goal:** A lightweight, repo-aware, harness-agnostic code context system that captures the "why" behind agent-written code, scales across teams safely in a regulated firm, and serves context at agent runtime through hooks, CLI, and MCP.
> **Initial adapters:** Claude Code and OpenAI Codex CLI, backed by a general middleware designed for both hook-based and non-hook harnesses.
> **Storage ladder:** Local-only SQLite (Phase 1) -> A3 package-registry or thin-API S3 store (Phase 2A) -> A4 thin `ctx-api` + S3 + Postgres (+ optional pgvector in Phase 3 when cross-repo semantic triggers fire).

---

## 1. Design Principles and Constraints

1. **Compliance gate before team sharing (Phase 0).** No rationale leaves a developer's laptop until Compliance issues a written ruling on whether redacted agent rationale is a regulated book/record, which selects immutable WORM retention vs. hard-delete semantics.
2. **Zero-block capture, offline-first serve.** Hook invocations enforce a **75 ms** internal timeout (**<80 ms** ceiling, target <5 ms) and fail open (adapter-tested invariant, including harnesses like Copilot that default to fail-closed). Runtime serving reads only from local SQLite (**<20 ms**, zero network calls on the hot path).
3. **Thin adapters, fat general middleware.** Harness-specific code is isolated to event ingestion (hooks, plugins, or watchers), best-effort transcript reading, and response formatting. Attribution, redaction, sync, storage, CLI, and MCP live in harness-agnostic core packages.
4. **No direct laptop credentials to central databases.** Laptops never hold Postgres or write-all S3 credentials. Team sharing goes either through the forge's own package registry + repo permissions (A3) or through a thin stateless `ctx-api` service enforcing SSO/forge identity and repo ACLs (A4).
5. **Line numbers are a cache; re-anchor at serve time.** Central and cached line spans are hints anchored at `at_commit`. Runtime serving projects them onto the reader's arbitrary `HEAD` and dirty worktree using per-line normalized hashes + context windows.
6. **Defense in depth.** Opt-in per repo, per developer, and **per session** (`ctx private on|off`), tool-output stripping, pre-upload blocking redaction with org denylists, `quarantined` state, server-side `merged`-only enforcement, escaped untrusted-data framing, and pointers-only mode under auto-approve permissions.

---

## 2. High-Level Design (HLD)

### 2.1 High-Level Component Diagram

```mermaid
flowchart LR
    subgraph DevLaptop["Author Laptop (Local, <80ms capture / <20ms serve)"]
        direction TB
        subgraph Harnesses["Agent Harnesses"]
            CC["Claude Code\n(Hooks + JSONL)"]
            CX["Codex CLI\n(Hooks + Rollout)"]
            FH["Future Harnesses\n(Cursor, Copilot, Antigravity,\nPlugin / No-Hook)"]
        end

        subgraph Adapters["Thin Adapter Layer"]
            ACC["Claude Adapter"]
            ACX["Codex Adapter"]
            AFH["EventSource Adapter"]
        end

        subgraph Middleware["General Middleware (Go Binary: ctx)"]
            SP["Spool\n(atomic JSONL + dedupe)"]
            SN["Incremental Snapshotter\n(tracked/modified git objects,\nexcludes .env / no_read)"]
            WK["Background Worker\n(bounded attrib + redact + sync)"]
            DB[("Local SQLite\n(private store + bounded team cache)")]
        end

        subgraph Serve["Runtime Serving Plane"]
            RA["Serve-Time Re-Anchor\n(per-line norm_hash vs disk)"]
            CLI["CLI\n(ctx why, search, review, private)"]
            MCP["MCP Server\n(stdio JSON-RPC 2.0)"]
            HKS["Hook Responder\n(push index where supported)"]
        end
    end

    subgraph CI["CI / Merge Pipeline"]
        RM["Merge Remapper\n(per-line hash + git blame -w -M\n+ 2nd secret scan + A0 PR Why)"]
    end

    subgraph Central["Pluggable Central Plane (A3 Packages OR A4 Thin API)"]
        API["Thin ctx-api Service (A4)\nor Forge Package API (A3)\n(SSO/Forge Auth + Repo ACL +\nServer-Side merged Gate)"]
        S3[("BlobStore (S3 / Packages)\nImmutable redacted bundles\n+ retention/WORM policy")]
        PG[("IndexStore (Postgres)\nMonotonic change log, commit links,\nline hashes, FTS\n(+ optional pgvector in Ph3)")]
    end

    CC --> ACC
    CX --> ACX
    FH --> AFH

    ACC --> SP
    ACX --> SP
    AFH --> SP
    ACC --> SN
    ACX --> SN

    SP --> WK
    SN --> WK
    WK --> DB

    WK -->|"opt-in + pre-upload\nredacted bundle"| API
    API --> S3
    API --> PG

    RM -->|"remap + quarantine/merge"| API

    API -->|"SyncSince(seq)\n(inserts, remaps, tombstones)"| WK

    DB --> RA
    RA --> CLI
    RA --> MCP
    RA --> HKS

    HKS --> CC
    HKS --> CX
    MCP --> CC
    MCP --> CX
    MCP --> FH
```

### 2.2 End-to-End Runtime Sequence

```mermaid
sequenceDiagram
    autonumber
    participant Dev as Author Agent (Claude / Codex)
    participant Adp as Harness Adapter
    participant Core as ctx Middleware (Spool + Worker)
    participant Local as Local SQLite + Git Objects
    participant API as ctx-api (A4) / Forge Packages (A3)
    participant CI as CI Merge Remapper
    participant Peer as Teammate Agent (Any Harness)

    Dev->>Adp: Hook / Event (turn_start, file_edit, turn_end)
    Adp->>Core: Detect dialect, dedupe by body_hash, snapshot tracked modified files
    Core-->>Dev: Return in <80ms (fail-open, non-blocking)

    Core->>Local: Worker diffs bounded by edit hints, stores per-line hashes + commit_links
    Note over Core,Local: Raw transcripts & snapshots stay local only; per-session private mode skips upload

    opt Opted-in session (not private)
        Core->>Core: Strip tool outputs + Stage-1 pre-upload redaction (regex + entropy + org denylist)
        Core->>API: Upload redacted bundle (ULID, status=draft) via authenticated API
    end

    CI->>API: On merge (squash/rebase/merge), look up commit_links, remap via per-line hash + git blame -w -M
    CI->>API: Stage-2 secret/canary scan -> status=merged (or quarantined), append to change_log
    Note over CI,API: A0 "Why" section surfaces bundle summary in PR/MR so merged = human-seen

    Peer->>API: Background SyncSince(repo_id, last_seq) pulls inserts, remaps, supersessions, tombstones
    Peer->>Core: Push hook (Claude PostToolUse(Read) / Codex spike) or MCP ctx_why / CLI
    Core->>Local: Re-anchor cached per-line hashes against file on disk (<20ms)
    Core-->>Peer: Return escaped, untrusted-framed excerpt (or pointers-only in auto-approve mode)
```

### 2.3 Storage Options Ladder (Aligned with Research)

| Stage | Backend | Auth & Trust | When to Use | Estimated Effort |
| --- | --- | --- | --- | --- |
| **A0 (Control)** | PR/MR "Why" summary in squash commit | Existing forge permissions | **Ship in Phase 0.** Required baseline control for pilot | 1 to 2 weeks |
| **A3 (Pilot Default)** | Forge Package Registry (GitLab/GitHub Packages) behind `SyncStore` | Existing forge token + repo ACLs | **Pilot (Phase 2A)** with 6 to 10 devs, 0 new infra | 2 to 3 weeks |
| **A4 (Scale Target)** | Thin `ctx-api` (Go) + **S3** (`BlobStore`) + **Postgres** (`IndexStore`) | SSO / OIDC + repo ACLs + server-side `merged` gate | **Phase 2B** when triggered by legal hold, per-record ACLs, or cross-repo search | 6 to 10 weeks (service + SSO + security review) |
| **A4 + pgvector** | Optional async `ctx_bundle_embeddings` table | Same `ctx-api` + repo-scoped filtering | **Phase 3** only after explicit approval of embedding host and proven cross-repo need | +2 weeks |

### 2.4 Harness Capability Matrix (Documented Dec 2026 Surfaces; Hands-On Spike Required in Phase 1)

| Capability | Claude Code (`claude`) | OpenAI Codex CLI (`codex`) | Future Harnesses (`cursor`, `copilot`, `antigravity`, no-hook) |
| --- | --- | --- | --- |
| **Hook / Event Config** | `.claude/settings.json` / managed | `.codex/hooks.json` / `requirements.toml` | `.cursor/hooks.json`, `.github/hooks/*.json`, Antigravity `injectSteps`, or watcher |
| **Turn Boundaries** | `UserPromptSubmit`, `Stop` (`last_assistant_message`), `SubagentStart`/`Stop` | `UserPromptSubmit`, `Stop` (`turn_id`), `SubagentStart`/`Stop` | Adapter-specific or git/file watcher |
| **Edit Capture** | `PreToolUse`/`PostToolUse` (`Edit\|Write\|MultiEdit`), `async: true` | `PreToolUse`/`PostToolUse` (`apply_patch\|Edit\|Write`), `async: true` | `preToolUse`/`afterFileEdit` (Copilot fails closed on error -> adapter must wrap fail-open) |
| **Read Push Surface** | `PostToolUse(Read)` (`offset`/`limit`, <=10k chars) *— hands-on timing spike in Phase 1* | No dedicated Read tool hook; **Phase 1 spike tests `PostToolUse(Bash/exec_command)` shell-read detection** + post-`apply_patch` | Cursor `beforeReadFile` & Copilot `preToolUse` **gate only** (cannot push context); Antigravity `injectSteps` |
| **Context Cap** | 10,000 chars per `additionalContext` | ~2,500 tokens (v0.174 changelog cites 10,000; unresolved, cap conservatively at 2,000 tokens) | Harness-specific; default <=1,500 tokens |
| **Transcript Source** | `~/.claude/projects/<proj>/<session>.jsonl` (30d sweep) | `~/.codex/sessions/.../rollout-*.jsonl` (explicitly unstable; best-effort only) | Best-effort or none |
| **Universal Serve** | Push hook + MCP (stdio) + CLI + curated ADR/OKF | Push spike + `SessionStart` + MCP (stdio) + CLI + curated ADR/OKF | MCP (stdio) + CLI + curated ADR/OKF (reaches no-hook & cloud agents) |

---

## 3. Low-Level Design (LLD)

### 3.1 Low-Level Go Package Layout and Reuse Map

```mermaid
flowchart TD
    CMD["cmd/ctx\nCLI router + subcommands"]

    subgraph AdapterPkg["internal/adapter"]
        REG["registry.go\nEventSource + HookAdapter interfaces\npayload dialect detection"]
        CL["claude.go\nClaude hooks + transcript reader"]
        CX["codex.go\nCodex hooks + shell-read spike + rollout"]
    end

    subgraph CorePkg["General Middleware"]
        EVT["internal/event\nCanonicalEvent (8 kinds, multi-repo)\n+ body_hash dedupe"]
        SPL["internal/spool\nOS-safe atomic JSONL spool"]
        SNP["internal/snapshot\nIncremental tracked-file git objects\n(excludes .env / no_read)"]
        WRK["internal/worker\nSpool consumer + commit_links tracker"]
        ATR["internal/attrib\nBounded Myers diff, per-line norm_hash,\ncontext window, serve-time re-anchor"]
        RED["internal/redact\nPre-upload blocker: strip tool output,\nregex + entropy + org denylist"]
        SYN["internal/sync\nMonotonic seq SyncSince + LRU cache GC"]
        CUR["internal/curate\nPromote recurring/flagged records\nto ADR / OKF Markdown files"]
    end

    subgraph StorePkg["internal/store (Tiered Pluggable Interfaces)"]
        IF["interfaces.go\nTier-1 SyncStore (A3 & A4)\nTier-2 SearchIndex (optional A4)"]
        SQL["sqlite.go\nLocal private DB + bounded team cache\n(pure-Go SQLite + FTS5)"]
        PKG["packages.go\nA3 Forge Package SyncStore"]
        APIC["apiclient.go\nA4 ctx-api client (SSO/OIDC)"]
    end

    subgraph ServerPkg["cmd/ctx-api (Phase 2B / A4 Only)"]
        HTTP["HTTP/gRPC API\nAuthn/Authz + Repo ACLs +\nServer-side merged gate"]
        S3P["internal/store/s3.go\nS3 BlobStore + WORM/retention"]
        PGP["internal/store/postgres.go\nPostgres IndexStore + change_log\n(+ optional pgvector Ph3)"]
    end

    subgraph ServePkg["internal/serve"]
        FMT["formatter.go\nEscaped untrusted-data framing,\ntoken cap, auto-approve pointers-only"]
        HSR["hook_serve.go\nAdapter-formatted hook replies"]
        CSR["cli_serve.go\nCLI commands + observability counters"]
        MSR["mcp_serve.go\nStdio JSON-RPC 2.0 MCP server"]
    end

    subgraph CIPkg["internal/ci"]
        RMP["remap.go\nSquash/rebase/merge remapper\n+ git blame -w -M fallback + 2nd scan"]
    end

    CMD --> REG & CSR & MSR & RMP & SYN & CUR
    REG --> CL & CX
    CL & CX --> EVT
    EVT --> SPL & SNP & HSR
    SPL & SNP --> WRK
    WRK --> ATR & RED & SQL & SYN
    SYN --> IF
    IF --> SQL & PKG & APIC
    APIC --> HTTP
    HTTP --> S3P & PGP
    RMP --> ATR & RED & IF
    HSR & CSR & MSR --> FMT
    FMT --> ATR & SQL
```

**Reuse vs. New Build Table (Baseline = Existing Linux/Claude `ctx` Prototype):**

| Package | Origin | Work Required |
| --- | --- | --- |
| `internal/snapshot`, `internal/spool`, `internal/attrib` | **Reuse & extend** from `ctx` | Add incremental tracked-only snapshot (exclude `.env`/`no_read`), per-line hashes + context window, edit-hint bounding, serve-time re-anchor, Windows lock safety |
| `internal/adapter/claude` | **Reuse & refactor** from `ctx` | Extract behind `EventSource`/`HookAdapter` interface, add payload dialect detection + `body_hash` dedupe, subagent `parent_turn_ulid` |
| `internal/adapter/codex` | **New** | Codex hooks (`apply_patch`, `turn_id`, `update_plan`), shell-read push spike, best-effort rollout reader |
| `internal/redact`, `internal/sync`, `internal/ci` | **New** | Pre-upload blocker + org denylist, monotonic change-log sync, `commit_links`, squash/rebase remap + `git blame -w -M` + `orphaned` state |
| `internal/serve/mcp_serve.go`, `internal/curate` | **New** | Stdio JSON-RPC 2.0 MCP server, escaped untrusted framing, pointers-only auto-approve mode, ADR/OKF promotion |
| `cmd/ctx-api`, `internal/store/{s3,postgres}` | **New (Phase 2B / A4)** | Thin authenticated API tier, S3 WORM/delete policy, Postgres `change_log` + FTS (+ optional pgvector in Phase 3) |

### 3.2 Core Interfaces (Go)

#### Broadened Adapter Interface (`internal/adapter/registry.go`)

Supports both stdin-JSON hook harnesses and future plugin/watcher harnesses:

```go
package adapter

import (
    "context"
    "io"

    "ctx/internal/event"
)

// EventSource is implemented by every harness (hooks, plugins, or file/git watchers).
type EventSource interface {
    Name() string // "claude" | "codex" | "cursor" | "copilot" | "watcher"
    DetectPayload(raw []byte) bool
    Normalize(eventHint string, raw []byte) ([]event.CanonicalEvent, error)
    ReadTurnMessages(ctx context.Context, transcriptPath, turnID string) (event.TurnText, error)
}

// HookResponder is optionally implemented by harnesses that support synchronous push replies.
type HookResponder interface {
    EventSource
    // FormatHookReply MUST enforce fail-open semantics (e.g. exit 0 + allow on Copilot) on any internal error.
    FormatHookReply(eventName string, out event.ServeOutput) (stdout []byte, exitCode int)
    RenderHookConfig(ctxBinaryPath string) ([]byte, error)
}
```

#### Tiered Storage Interfaces (`internal/store/interfaces.go`)

**Tier 1 (`SyncStore`)** is the minimal contract satisfied by **both** A3 (Forge Packages) and A4 (`ctx-api` + S3 + Postgres). **Tier 2 (`SearchIndex`)** is optional and only wired when A4 is active.

```go
package store

import "context"

// SyncStore (Tier 1): satisfied by both A3 (Forge Packages) and A4 (ctx-api + S3 + Postgres).
type SyncStore interface {
    PutBundle(ctx context.Context, repoID string, bundle RedactedBundle) error
    GetBundle(ctx context.Context, repoID, bundleULID string) (RedactedBundle, error)
    SyncSince(ctx context.Context, repoID string, sinceSeq int64, limit int) (ChangeBatch, error)
    PublishChanges(ctx context.Context, repoID string, changes []ChangeEvent) error
}

// SearchIndex (Tier 2, optional): satisfied only by A4 (ctx-api + Postgres [+ pgvector]).
type SearchIndex interface {
    Search(ctx context.Context, req SearchRequest) ([]SearchHit, error)
    CheckLegalHold(ctx context.Context, repoID, bundleULID string) (bool, error)
}
```

### 3.3 Canonical Event Schema (`internal/event`)

- **Multi-repo aware:** `session_id` is session-global; `repo_id` (canonical forge project ID, e.g. `gitlab:48219` or `github:1475227344`, never a mutable URL string) and `repo_root` are resolved **per touched file path**.
- **8 canonical event kinds:** `session_start`, `turn_start`, `subagent_start`, `file_read`, `file_edit_pre`, `file_edit_post`, `subagent_stop`, `turn_end`.
- **Subagent isolation:** `subagent_start` / `subagent_stop` carry `parent_turn_ulid` so a child subagent finishing never prematurely closes the parent turn's attribution window.
- **Deduplication:** Every event computes `body_hash = sha256(session_id + turn_id + kind + tool.file_path + tool.action)` so dual-loaded hooks (e.g. Copilot reading `.claude/settings.json`) are deduplicated idempotently.
- **Honest field names:** `request_excerpt` (capped at 500 chars) and `response_excerpt` (capped at 800 chars, from `Stop.last_assistant_message` or transcript). Never called "summary" when no LLM summarized it.

### 3.4 Attribution, Per-Line Hashing, Commit Links, and Serve-Time Re-Anchoring

1. **Bounded capture attribution:**
   - `internal/snapshot` hashes only **git-tracked + modified files** (explicitly excluding `.gitignore` and ContextPlate `[protect].no_read` patterns like `.env` so secrets never enter `~/.ctx/objects`).
   - `file_edit_pre` / `file_edit_post` tool payloads record the exact files and edit hunks touched by the agent. Attribution diffs `tree(turn_start)` -> `tree(turn_end)` **intersected with those edit-hint bounds**, preventing human edits, format-on-save, or concurrent sessions from being misattributed to the agent.
2. **Per-line hashes + context windows (formatter-tolerant):**
   - Each attributed span stores:
     - `at_commit`: base commit SHA + `turn_ulid`.
     - `line_hashes[]`: ordered list of `sha256(normalize(line))` for every non-blank line in the span (normalizing whitespace, trailing commas, and quote style).
     - `context_before_hash` / `context_after_hash`: 2-line neighbor hashes to disambiguate duplicated boilerplate (`if err != nil {`).
3. **Commit linking (`commit_links`):**
   - A lightweight `post-commit` hook (or worker polling `HEAD` on `turn_end` / `ctx sync`) writes `(turn_ulid, repo_id, commit_sha, branch)` into `commit_links` whenever local commits contain attributed spans. This gives the CI remap job an exact link from pre-squash commits to bundles.
4. **CI Merge Remapping (`ctx ci remap`):**
   - Handles **squash merges, rebase merges, merge commits, cherry-picks, and reverts** (triggered on push to protected branches, reading merge-base / PR pre-squash commits from forge API).
   - Remap pipeline per span:
     1. Exact per-line hash match within same/renamed file (`git diff -M`).
     2. Normalized per-line hash + context-window match (tolerates reformatting/rewrapping).
     3. Fallback: `git blame -w -M -C` (recovers code moved across files).
     4. Unmatched spans are marked `status = 'orphaned'` (never silently dropped) and logged for metrics.
   - Writes remapped rows idempotently via `UNIQUE (repo_id, commit_sha, file_path, start_line, end_line, bundle_ulid)` and appends a `remap` event to `ctx_change_log`.
5. **Serve-time re-anchoring at arbitrary `HEAD` / dirty worktree (<10 ms):**
   - When serving `file_path` at lines `L1..L2` on a teammate's checkout:
     1. Fetch candidate spans for `(repo_id, file_path)` from local SQLite (not filtered strictly by exact `commit_sha`!).
     2. Hash the lines of `file_path` **as it currently sits on disk** in memory.
     3. Match each candidate's `line_hashes[]` (+ context window) against the on-disk line hash array to project the span's live `[current_start, current_end]` and compute live `drift_ratio = 1.0 - (matched_lines / total_lines)`.
     4. Suppress spans with `drift_ratio > 0.7` unless `--all` is passed.

### 3.5 Compliance, Retention, and Deletion Model (Phase 0 Input)

| Compliance Ruling | S3 / BlobStore Behavior | `ctx delete` Behavior | Audit & Hold |
| --- | --- | --- | --- |
| **Non-record / Engineering metadata (Privacy-led)** | Standard S3 lifecycle TTL (e.g. 365d) | Author or admin authorized; hard-deletes S3 object, flips Postgres `status = 'deleted'`, clears `request_excerpt`/`response_excerpt`, appends `tombstone` to `ctx_change_log` | Audit log records delete actor + timestamp |
| **Books & Records (Regulated archive)** | S3 Object Lock (WORM) matching firm retention class; no hard delete | `ctx delete` blocked if `legal_hold = true` or within retention window; only soft-hides from agent runtime (`status = 'superseded'`) | Full read/write/delete audit log routed to firm archive |

### 3.6 Storage Schemas (Updated for Change-Log Sync, Compliance, and Idempotency)

#### A. Central Postgres Schema (A4; pgvector Deferred to Phase 3)

```sql
CREATE TABLE ctx_bundles (
    bundle_ulid            TEXT PRIMARY KEY,
    repo_id                TEXT NOT NULL,          -- numeric forge project ID, e.g. gitlab:48219
    s3_uri                 TEXT NOT NULL,
    harness                TEXT NOT NULL,
    author_id              TEXT NOT NULL,          -- SSO / forge user ID (for delete authz & opt-out purge)
    parent_bundle_ulid     TEXT REFERENCES ctx_bundles(bundle_ulid), -- subagent lineage
    consent_policy_version TEXT NOT NULL,
    retention_class        TEXT NOT NULL DEFAULT 'standard',
    legal_hold             BOOLEAN NOT NULL DEFAULT FALSE,
    merge_request_id       TEXT,
    status                 TEXT NOT NULL DEFAULT 'draft', -- draft | quarantined | merged | superseded | deleted
    superseded_by          TEXT REFERENCES ctx_bundles(bundle_ulid),
    request_excerpt        TEXT NOT NULL,          -- redacted, <=500 chars
    response_excerpt       TEXT NOT NULL,          -- redacted, <=800 chars
    tsv                    TSVECTOR GENERATED ALWAYS AS (
                             to_tsvector('simple', request_excerpt || ' ' || response_excerpt)
                           ) STORED,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE ctx_commit_links (
    repo_id      TEXT NOT NULL,
    commit_sha   TEXT NOT NULL,
    bundle_ulid  TEXT NOT NULL REFERENCES ctx_bundles(bundle_ulid),
    branch       TEXT,
    PRIMARY KEY (repo_id, commit_sha, bundle_ulid)
);

CREATE TABLE ctx_line_attributions (
    id                  BIGSERIAL PRIMARY KEY,
    repo_id             TEXT NOT NULL,
    commit_sha          TEXT NOT NULL,
    file_path           TEXT NOT NULL,
    start_line          INT NOT NULL,
    end_line            INT NOT NULL,
    line_hashes         TEXT[] NOT NULL,           -- per-line normalized hashes for serve-time re-anchoring
    context_before_hash TEXT,
    context_after_hash  TEXT,
    span_status         TEXT NOT NULL DEFAULT 'active', -- active | orphaned
    bundle_ulid         TEXT NOT NULL REFERENCES ctx_bundles(bundle_ulid),
    UNIQUE (repo_id, commit_sha, file_path, start_line, end_line, bundle_ulid)
);

-- Monotonic change log propagates inserts, status flips, remaps, supersessions, and tombstones.
CREATE TABLE ctx_change_log (
    seq          BIGSERIAL PRIMARY KEY,
    repo_id      TEXT NOT NULL,
    event_type   TEXT NOT NULL, -- upsert | merge | quarantine | remap | supersede | tombstone
    bundle_ulid  TEXT NOT NULL,
    payload_json JSONB NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_attr_file   ON ctx_line_attributions (repo_id, file_path);
CREATE INDEX idx_changelog   ON ctx_change_log (repo_id, seq);
CREATE INDEX idx_bundles_tsv ON ctx_bundles USING GIN (tsv);
```

*Note on `pgvector` (Phase 3 only):* When a cross-repo semantic trigger fires and an internal embedding host is approved, add `ctx_bundle_embeddings(bundle_ulid, repo_id, model_id, embedding VECTOR(<dim>))` with `pgvector >= 0.8` iterative HNSW scans for filtered `repo_id` recall, enforced strictly within the caller's authorized `repo_id` set in `ctx-api`.

#### B. Local SQLite (`~/.ctx/ctx.db`, mode `0600`) & Cache Sizing

- Stores `local_turns`, `local_spans` (with `line_hashes_json`), `commit_links`, `team_cache_bundles` (with `status`, `superseded_by`), `team_cache_spans`, and `sync_cursor(repo_id PK, last_seq)`.
- **Sizing & GC:** Raw worktree snapshots and transcripts stay strictly local with configurable retention (default 30 days, LRU cap 1 GB via `ctx gc`). Team cache prefetches manifests + pointers for active branches/recent commits and evicts unused bundle bodies beyond 100 MB per repo.
- **Driver & Spool:** Pure-Go SQLite (`modernc.org/sqlite` with FTS5 enabled; benchmark FTS5 lookup latency in Phase 1). Spool uses atomic `O_APPEND` writes (<4 KB) on POSIX and `LockFileEx` on Windows.

### 3.7 Security, Injection Hardening, and Curated Tier

1. **Redaction (Pre-Upload Blocking + Stage-2 CI):**
   - Stage 1 runs **before upload** and **blocks** upload on match (never uploads first). Combines: tool-output stripping, regex + Shannon entropy detectors, and an **org-supplied denylist** (internal hostnames, client identifiers).
   - Stage 2 re-scans in CI on merge; any hit flips `status = 'quarantined'` and alerts. Validated with a **seeded-canary test suite** (zero leaked canaries required).
2. **Prompt Injection Controls (All 7 Controls):**
   1. Tool-output stripping.
   2. Server-side `status = 'merged'` enforcement (only human-seen PR/MR rationale served to teammates).
   3. `quarantined` state on failed scan.
   4. Escaped untrusted-data framing (strip/escape any occurrence of `[end ctx rationale]` and tool-call-like XML/JSON syntax inside stored excerpts).
   5. Hard size caps (<=600 tokens index, <=1,500 tokens `ctx_why`).
   6. **Pointers-only mode** when the harness runs in auto-approve / autonomous permission mode (returns only commit SHA, MR link, and date — zero prose body).
   7. Age and live `drift_ratio` displayed on every record.
3. **Curated Tier (ADR / OKF Promotion):**
   - `ctx promote <bundle_ulid>` (or CI suggestion on recurring decisions) drafts a reviewed, repo-resident Markdown decision file (ADR or OKF `type: decision` with `superseded_by` lifecycle) in `docs/decisions/`. Because it lives in git after human review, it reaches **no-hook harnesses (Zed, Aider) and cloud agents** with zero hooks.

### 3.8 Serving Contracts (CLI, MCP, Hooks) and Observability

- **CLI:** `ctx enable`, `ctx private on|off`, `ctx hook <event>` (auto-detects harness dialect from payload), `ctx why <path>[:a-b] [--all]`, `ctx history <path>`, `ctx search <q>`, `ctx review <base..head>`, `ctx sync [--publish]`, `ctx promote <id>`, `ctx gc`, `ctx delete <id>`, `ctx serve-mcp`, `ctx ci remap`.
- **MCP (stdio JSON-RPC 2.0):** `ctx_file_index` (<=600 tokens), `ctx_why` (<=1,500 tokens), `ctx_search`, `ctx_plan`.
- **Observability:** Every serve call logs local counters (`injections`, `hits`, `bytes_injected`, `suppressions_drift`, `suppressions_auto_approve`, `reanchor_ms`) to `~/.ctx/metrics.jsonl` so pilot token overhead (<=10% bar) is directly measurable. `ctx-api` emits structured read/write/delete audit logs.

---

## 4. Phased Implementation Plan & Pilot Pass Bar

1. **Phase 0: Governance & Baseline Gate (1 to 2 weeks — Hard Precondition for Team Sharing)**
   - Obtain written Compliance ruling on books-and-records, retention, and legal hold.
   - Ship **A0** (MR/PR "Why" section preserved in squash commit) as the live pilot control arm.
   - Have third-party engineers (who did not build `ctx`) author and freeze the evaluation scenarios.
   - Scope ContextPlate prerequisite PR separately: add generic binary hook support + Codex `.codex/hooks.json` adapter (with vendor docs link).
2. **Phase 1: Local Core + Two-Harness Serving Spike (2 to 3 weeks)**
   - Build/refactor local `ctx` binary with `claude` and `codex` adapters, incremental snapshots, bounded per-line attribution, serve-time re-anchoring, `commit_links`, `ctx private`, CLI, and stdio MCP.
   - **First deliverable (Spike):** Hands-on test of Claude `PreToolUse` vs `PostToolUse(Read)` timing AND Codex `PostToolUse(Bash/exec_command)` shell-read push vs MCP pull. Decide Codex's serving strategy from measured recall, not assumption.
   - Benchmark snapshot latency on macOS, Linux, and Windows/VDI + pure-Go SQLite FTS5 latency.
3. **Phase 2A: A3 Team Pilot (2 to 3 weeks)**
   - Implement `internal/redact` (with org denylist + seeded canaries), `SyncStore` on Forge Packages (A3), `ctx ci remap`, and monotonic `change_log` sync.
   - **Two-week pilot pass bar** (1 repo, 6 to 10 opted-in devs, Claude + Codex):
     - Beats A0 control by **>=15 percentage points** on third-party scenarios.
     - **<=1 false alarm in 60** harmless requests.
     - **0 seeded secrets** published and **0 injected instructions** followed.
     - **>=70% developer opt-in** and **<=10% added token overhead**.
   - **Stop rule:** If the pilot misses the bar over A0, **stop at A0** and do not build A4.
4. **Phase 2B: A4 Scale Tier (6 to 10 weeks, Only on Named Trigger)**
   - Triggered only if pilot passes AND org requires legal hold, per-record ACLs, or cross-repo search.
   - Build thin `ctx-api` (SSO/OIDC + repo ACLs + server-side `merged` gate) over S3 (`BlobStore`) and Postgres (`IndexStore`), complete security review and SLO setup.
5. **Phase 3: Optional Semantic Search & Additional Harnesses (2+ weeks)**
   - Add `ctx_bundle_embeddings` (`pgvector`) once an internal embedding host is approved.
   - Add Cursor, Copilot, Antigravity CLI, and watcher/plugin adapters behind `EventSource`.
