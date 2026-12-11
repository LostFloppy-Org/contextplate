# `ctx` End-to-End Architecture Diagrams (v2)

11 Dec 2026

Companion visual reference to [ctx-hld-lld.md](__legacy__ignore_ctx-hld-lld.md) (and interactive viewer [ctx-hld-lld.html](__legacy__ignore_ctx-hld-lld.html)). Covers:
1. End-to-End Component Topology
2. Data Flow & Trust Boundaries
3. Data Shifts & Record Lifecycle States
4. Process Flows (Capture Hot Path, CI Merge Remap, Serve-Time Re-Anchor)

---

## 1. End-to-End Component Diagram

```mermaid
flowchart LR
    subgraph Author["Author Laptop (Local Trust Zone)"]
        direction TB
        subgraph Harnesses["Agent Harnesses"]
            H1["Claude Code"]
            H2["Codex CLI"]
            H3["Future Harnesses (Cursor, Copilot, Antigravity, Watcher)"]
        end

        subgraph Adapters["Thin Adapter Layer (internal/adapter)"]
            A1["Claude Adapter (Hooks + JSONL)"]
            A2["Codex Adapter (Hooks + Rollout)"]
            A3["EventSource Adapter (Plugin / Watcher)"]
        end

        subgraph Middleware["General Middleware (Go Binary: ctx)"]
            SP["Atomic Spool (JSONL + body_hash dedupe)"]
            SN["Tracked Snapshotter (Private Git Objects, excludes .env)"]
            WK["Background Worker (Bounded Myers Diff + commit_links)"]
            RD1["Stage-1 Pre-Upload Redactor (Strip Tools + Regex/Entropy + Org Denylist)"]
            LDB[("Local SQLite (~/.ctx/ctx.db, 0600) + LRU Cache GC")]
        end
    end

    subgraph Central["Central Shared Plane (A3 Forge Packages OR A4 Thin ctx-api)"]
        direction TB
        API["Auth & Policy Gate (Forge API in A3 / ctx-api in A4: SSO, Repo ACLs, Server-Side merged Filter)"]
        BLOB[("BlobStore (S3 WORM/TTL or Forge Packages: Immutable ULID Bundles)")]
        IDX[("IndexStore (Postgres: ctx_bundles, ctx_commit_links, ctx_line_attributions, ctx_change_log)")]
        VEC[("Optional Phase 3: pgvector HNSW (Approved Host Only)")]
    end

    subgraph CI["CI / Merge Pipeline"]
        direction TB
        RMP["Merge Remapper (Per-Line Hash -> git blame -w -M -> orphaned)"]
        RD2["Stage-2 Secret & Canary Scanner (merged vs quarantined)"]
        A0["A0 PR/MR Why Summary (Human-Reviewed in Merge Request)"]
        CUR["Curated Tier Promoter (ADR / OKF in docs/decisions/)"]
    end

    subgraph Teammate["Teammate Laptop / Cloud Agent (Serve Trust Zone)"]
        direction TB
        SY["Monotonic Sync (SyncSince seq -> Inserts, Remaps, Tombstones)"]
        TDB[("Teammate Local SQLite Cache")]
        RA["Serve-Time Re-Anchor (<10ms vs File on Disk + Live Drift)"]
        FMT["Hardened Formatter (7 Controls: Escaped Delimiters, Pointers-Only Auto-Approve)"]
        SRV["Serving Surfaces (Hooks Push, stdio MCP, CLI, Curated ADR/OKF)"]
        PEER["Teammate Agent (Claude / Codex / Any Harness)"]
    end

    H1 --> A1
    H2 --> A2
    H3 --> A3
    A1 & A2 & A3 --> SP
    A1 & A2 --> SN
    SP & SN --> WK
    WK --> LDB
    LDB -->|"Opt-in, non-private session"| RD1
    RD1 -->|"Redacted ULID bundle (draft)"| API
    API --> BLOB & IDX
    IDX -.->|"Phase 3 async"| VEC

    CI_TRIG["PR/MR Merge Event (Squash / Rebase / Merge / Cherry-Pick)"] --> RMP
    RMP --> API
    RMP --> RD2
    RD2 -->|"merged or quarantined + change_log seq"| API
    RD2 --> A0
    RD2 -.->|"Recurring decision"| CUR

    API -->|"SyncSince(repo_id, last_seq)"| SY
    SY --> TDB
    TDB --> RA
    RA --> FMT
    FMT --> SRV
    CUR -->|"In git (zero hooks)"| SRV
    SRV --> PEER
```

---

## 2. Data Flow & Trust Boundary Diagram

Shows **what data exists in each zone**, **what is stripped before crossing a trust boundary**, and **what never leaves the laptop**.

```mermaid
flowchart TD
    RAW["Raw Session Data on Author Laptop\n- Full conversation transcript\n- Tool outputs & terminal logs\n- Full worktree snapshots (tracked files only)\n- Private sessions (ctx private on)"]

    GATE1{"Trust Boundary 1: Laptop Egress\n1. Opted-in repo + dev + non-private session?\n2. Strip tool outputs & raw file snapshots\n3. Cap request_excerpt <=500c, response_excerpt <=800c\n4. Stage-1 Redactor (regex + entropy + org denylist)"}

    BLOCK1["BLOCKED Locally\nNever leaves laptop;\nstays in private ~/.ctx"]

    BUNDLE["Immutable Redacted Bundle (ULID, zstd)\n- request_excerpt + response_excerpt\n- plan_ref + commit_links\n- spans: file_path, line_hashes[], context hashes\n- author_id, consent_policy_version, retention_class"]

    GATE2{"Trust Boundary 2: Central Ingest & CI Merge\n1. Authn/Authz (SSO/Forge token + Repo ACL)\n2. Store as status = draft (invisible to teammates)\n3. Surface A0 Why in PR/MR for human review\n4. CI Remap + Stage-2 Secret/Canary Scan"}

    QUAR["status = quarantined\nAlert security; never served to teammates"]

    MERGED["status = merged\nAppended to ctx_change_log (monotonic seq)\nS3 WORM (if records) or TTL (if non-record)"]

    GATE3{"Trust Boundary 3: Teammate Runtime Serve\n1. Server-side merged-only filter\n2. SyncSince(seq) into local SQLite (apply tombstones)\n3. Re-anchor line_hashes[] vs file on disk -> live drift\n4. Suppress drift > 0.7; escape delimiters & tool syntax\n5. Auto-approve mode? -> Pointers-only (zero prose)"}

    OUT["Agent Runtime Context\n- Hook push (<=600 tok index)\n- MCP ctx_why (<=1,500 tok framed excerpt)\n- CLI ctx why / review\n- Metrics logged to ~/.ctx/metrics.jsonl"]

    RAW --> GATE1
    GATE1 -->|"No / Secret Hit"| BLOCK1
    GATE1 -->|"Pass"| BUNDLE
    BUNDLE --> GATE2
    GATE2 -->|"Stage-2 Hit"| QUAR
    GATE2 -->|"Clean + Merged"| MERGED
    MERGED --> GATE3
    GATE3 --> OUT
```

---

## 3. Data Shifts & Record Lifecycle State Diagram

Shows every state transition and representation shift from initial capture through merge, re-anchoring, promotion, and deletion/retention.

```mermaid
stateDiagram-v2
    [*] --> SpoolEvent: Hook fires (<80ms)
    SpoolEvent --> LocalTurn: Worker consumes spool + bounded diff
    note right of LocalTurn
        Private SQLite (~/.ctx/ctx.db)
        Has per-line norm_hashes[] + commit_links
    end note

    LocalTurn --> LocalOnly: Private session / opt-out / Stage-1 redaction block
    LocalOnly --> LocalGC: 30d / 1GB local LRU GC
    LocalGC --> [*]

    LocalTurn --> Draft: Opt-in + Stage-1 clean -> Upload ULID bundle
    Draft --> Quarantined: CI Stage-2 secret/canary hit
    Quarantined --> Deleted: Admin purge (if no legal_hold)

    Draft --> Merged: PR/MR merged + CI remap + Stage-2 clean
    note right of Merged
        Appends seq to ctx_change_log
        Spans marked active or orphaned
    end note

    Merged --> ReAnchored: Teammate SyncSince(seq) + Serve-time disk hash match
    ReAnchored --> ActiveServe: Live drift <= 0.7 (served to agent)
    ReAnchored --> DriftSuppressed: Live drift > 0.7 (hidden unless --all)

    ActiveServe --> PromotedADR: ctx promote -> Human-reviewed ADR/OKF in git
    Merged --> Superseded: Newer decision sets superseded_by (or WORM soft-hide)
    Merged --> Deleted: ctx delete (authorized, legal_hold = false)
    Deleted --> TombstoneSynced: Tombstone in ctx_change_log purges teammate caches
    TombstoneSynced --> [*]
```

---

## 4. Process Flows

### 4.1 Capture Hot Path Process Flow (`<80ms` Fail-Open)

```mermaid
flowchart LR
    S["Agent Triggers Hook"] --> T["Start 75ms Context Timer"]
    T --> D["Detect Harness Dialect from stdin Payload"]
    D --> N["Normalize to CanonicalEvent (8 kinds) + Resolve Per-File repo_id"]
    N --> DD{"Duplicate body_hash?"}
    DD -->|"Yes"| OK0["Exit 0 (No-Op)"]
    DD -->|"No"| SN{"Needs Snapshot? (turn_start / turn_end)"}
    SN -->|"Yes"| GIT["Hash Tracked Modified Files Only (Exclude .gitignore & .env)"]
    SN -->|"No"| AP["Atomic Append to Spool (POSIX O_APPEND / Win LockFileEx)"]
    GIT --> AP
    AP --> RD{"Synchronous Push Hook? (e.g. Claude PostToolUse Read)"}
    RD -->|"No (async capture)"| OK1["Exit 0 (<5ms)"]
    RD -->|"Yes"| SRV["Query Local SQLite + Re-Anchor (<15ms) -> Emit Escaped Index"]
    SRV --> OK2["Exit 0 + Adapter JSON"]
    T -.->|"Any Error or >75ms Timeout"| FO["Fail-Open Exit 0 (Copilot: allow JSON) + Log Warning"]
```

### 4.2 CI Merge Remap Process Flow (Idempotent)

```mermaid
flowchart TD
    M["Merge to Protected Branch (Squash / Rebase / Merge / Cherry-Pick / Revert)"]
    M --> L["Fetch Pre-Merge Commit List from Forge API"]
    L --> Q["Query ctx_commit_links for Draft Bundles"]
    Q --> E{"For Each Span in Bundle"}
    E --> P1["Pass 1: Exact Per-Line Hash Match in Target File / git diff -M Rename"]
    P1 -->|"Matched"| OK["Write Remapped Span (UNIQUE key, span_status = active)"]
    P1 -->|"No Match"| P2["Pass 2: Normalized Per-Line Hash + 2-Line Context Window"]
    P2 -->|"Matched"| OK
    P2 -->|"No Match"| P3["Pass 3: git blame -w -M -C Fallback (Cross-File Moves)"]
    P3 -->|"Matched"| OK
    P3 -->|"No Match"| ORP["Mark span_status = orphaned (Retain Bundle, Log Metric)"]
    OK & ORP --> SC["Stage-2 Secret & Seeded-Canary Scan"]
    SC -->|"Hit"| QR["Set status = quarantined + Append quarantine to ctx_change_log + Alert"]
    SC -->|"Clean"| MG["Set status = merged + Append merge & remap to ctx_change_log"]
    MG --> A0["Update / Verify A0 PR Why Summary"]
```

### 4.3 Teammate Serve-Time Re-Anchor & Hardened Serving Flow (`<20ms` Offline)

```mermaid
flowchart LR
    REQ["Serve Request (Hook / MCP ctx_why / CLI)"] --> DB["Query Local SQLite for (repo_id, file_path) where status = merged"]
    DB --> DISK["Read Target File from Disk & Compute Per-Line norm_hash[]"]
    DISK --> PROJ["Project Cached Spans onto Current Disk Lines via Hash + Context Window"]
    PROJ --> DR{"Live drift_ratio > 0.7 and not --all?"}
    DR -->|"Yes"| SUP["Suppress Span + Increment suppressions_drift Metric"]
    DR -->|"No"| PERM{"Harness in Auto-Approve / Autonomous Mode?"}
    PERM -->|"Yes"| PTR["Emit Pointers Only (Commit SHA, MR Link, Date, Zero Prose)"]
    PERM -->|"No"| ESC["Escape Delimiters & Strip Tool-Call Syntax + Apply Token Cap"]
    ESC --> FRAME["Wrap in Untrusted Dated Data Boundary"]
    PTR & FRAME --> MET["Append Counters to ~/.ctx/metrics.jsonl"]
    MET --> RET["Return to Agent / User (<20ms)"]
```
