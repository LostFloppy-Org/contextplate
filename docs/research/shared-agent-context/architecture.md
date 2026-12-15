# `ctx` architecture: shared, agent-authored code rationale

12 Dec 2026 (proposed amendments 14 Dec 2026) · Status: design, not built

One page: [one-pager.md](one-pager.md). Offline rendered copy of this document: [architecture.html](architecture.html). Harness research: [notes/](notes/). Files prefixed `__legacy__ignore_` are earlier designs. This one replaces them.

## Goal

We want a repo-aware system that works on any harness, keeps the reason behind agent-written code, and hands that reason to whichever agent reads or changes the code next. It has to work across a team, with no human step and nothing stored in git except code.

## Design in brief

| Concern | Decision |
| --- | --- |
| **Who writes the "why"** | The harness agent, in its own turn, through one tool call (`ctx_record`) |
| **Enforcement** | A Stop hook blocks once when a turn leaves changed lines without a record |
| **Trust in the text** | `ctx` validates every record deterministically. The model is not the safety control |
| **Where a record attaches** | Only to lines its own turn changed, taken from the turn's snapshot diff |
| **Compaction** | Deterministic per-line lineage. Record text is never merged or rewritten |
| **Serving** | From a local cache, re-anchored by line hash against the file on disk, constraints first |
| **Team store** | The forge package registry for the pilot; `ctx-api` + S3 + Postgres on AWS at scale |
| **Human steps** | None in normal operation. One-time governance sign-off only |
| **Git** | Holds code only. No rationale, no decision files, no notes or trailers |

## Principles

These are the rules we held the design to.

1. **`ctx` makes zero model calls.** The harness agent writes the record. We pay for that in extra agent tokens, and we count those against a 10% overhead bar.
2. **Deterministic checks decide what gets stored and shared.** Every record goes through caps, an edit-set rule, a prose-only lint and a secret scan. No person sits in that loop.
3. **Agent-written text is untrusted to the agent that reads it.** Whatever the writing agent read (a web page, an issue) can steer what it writes. So we frame records as data, cap them, and serve them only after merge.
4. **Hooks never block the developer.** Each hook gets 75 ms and fails open. The Stop-hook gate blocks at most once per turn.
5. **Serving is local.** The read path makes no network call. Sync happens in the background.
6. **Prompts, transcripts and worktree snapshots never leave the developer workspace.**
7. **Developer workspaces hold no store credentials.** Sharing goes through the forge's package API or through `ctx-api`.

**Where this document stands**

None of this is built or tested. What we say about Stop-hook blocking on each harness comes from the research notes, not from running it.

The AWS section describes the at-scale deployment only. Everything in it other than `ctx-api`, S3 and Postgres is a *proposed* service and needs approval.

The numbers are starting values we picked, not measurements: the 3-record cap, the 0.7 drift threshold, the size limits and the 75 ms budget.

**Proposed amendments (14 Dec 2026, aligned with [implementation-plan.md](implementation-plan.md) and pending sign-off):** changed lines (not files) are the unit of coverage in section 3; the whitespace exemption covers only trailing whitespace, blank lines and line endings (preserving leading indentation); section 6 splits the forge column into `Git / MR` and `Forge package registry`; and sections 7.7 and 8 follow the `M0a`, `M1a` and `M1b` rollout order.

| # | Section |
| --- | --- |
| 1 | End-to-end components |
| 2 | The record: schema and validation rules |
| 3 | Enforcement: the Stop-hook gate |
| 4 | Compaction and serve-time rules |
| 5 | AWS deployment architecture |
| 6 | Data inventory |
| 7 | Data flows and process flows |
| 8 | Rollout and pilot bar, residual risks, next actions |

---

## 1. End-to-end components

```mermaid
flowchart LR
    subgraph L["Author's developer workspace"]
        direction TB
        AG["Harness agent<br/>writes code, writes the why"]
        HK["ctx hooks<br/>edit events, turn snapshots"]
        ST{"Stop-hook gate<br/>edits without a record?"}
        VAL["Record validator<br/>caps, prose lint, stage-1 scan"]
        ATT["Attribution<br/>turn diff within edit events,<br/>per-line hashes"]
        DB[("Local SQLite<br/>records, lineage, snapshots")]
        CMP["Compactor<br/>per-line lineage at commit"]
        PUB["Publisher<br/>when the commit reaches a remote ref"]
        NEV["Never leaves the workspace<br/>prompts, transcripts, snapshots"]
        AG -->|edits| HK
        HK -->|turn end| ST
        ST -.->|"block once: record the why"| AG
        AG -->|"ctx_record(...)"| VAL
        HK --> ATT
        VAL --> ATT --> DB --> CMP --> PUB
    end

    subgraph F["Forge and CI"]
        direction TB
        MR["Git repo + merge request<br/>code only, no ctx data"]
        RM["CI remap job<br/>line hash, blame fallback"]
        R2["Stage-2 scan<br/>auto-quarantine on hit"]
        MR -->|merge event| RM --> R2
    end

    subgraph S["Shared team store"]
        direction TB
        G["Policy gate<br/>forge packages API or ctx-api"]
        B[("Blob store<br/>record bundles")]
        I[("Index<br/>lineage, links, seq")]
        G --> B
        G --> I
    end

    subgraph P["Reader's developer workspace"]
        direction TB
        SY["Sync<br/>SyncSince(seq), tombstones"]
        C[("Local cache<br/>merged only")]
        RA["Re-anchor<br/>line hashes vs file on disk"]
        FM["Formatter<br/>constraints first, framed, capped"]
        SV["Serve surfaces<br/>read-hook push, MCP, CLI"]
        RD["Reader agent<br/>any harness"]
        SY --> C --> RA --> FM --> SV --> RD
    end

    AG -->|"git push (code only)"| MR
    PUB -->|publish draft records| G
    R2 -->|merged or quarantined| G
    G -->|SyncSince| SY
```

There's no separate writer role and reader role here. Every agent is both. When a reader agent changes lines that already carry a record, its own Stop-hook gate makes it write a new one, and it can name the old record in `supersedes` if it meant to override it.

---

## 2. The record

There's one tool. We expose it as an MCP tool (`ctx_record`) and as a CLI command (`ctx record`), so any harness that can call a tool or run a shell command can write records, hooks or no hooks.

### 2.1 Schema

| Field | Required | Limit | Meaning |
| --- | --- | --- | --- |
| `kind` | Yes | `constraint`, `decision`, `mechanical` | `constraint`: an invariant later changes must keep. `decision`: a choice among alternatives. `mechanical`: rename, move, lint fix |
| `why` | Yes | 400 chars | The reason for the change, in plain prose |
| `constraint` | For `kind: constraint` | 200 chars | The invariant itself, for example "a retry must never charge twice" |
| `rejected` | No | 200 chars | The alternative that was not taken, and why |
| `files` | Yes | Paths, optional line ranges | Where the record applies. Treated as a hint |
| `supersedes` | No | Record IDs | Earlier records this change deliberately overrides |

`ctx` fills in the rest itself: record ULID, session and turn IDs, harness, model ID, repo ID, time, and the per-line hashes from the turn diff.

### 2.2 Validation rules

All of these run locally and none of them involve a model.

1. **Schema and caps.** Unknown fields and over-long text are rejected.
2. **Edit-set rule.** Every path in `files` must be a file this turn edited, according to the edit events. A record can't attach to code its turn didn't touch.
3. **The diff is ground truth.** Line spans come from the turn's snapshot diff. We ignore the ranges the agent claims.
4. **Prose-only lint.** No URLs, no code blocks, no shell or tool-call syntax, and no phrasing that reads like an instruction to whoever reads it later.
5. **Stage-1 scan.** Regex, entropy and the org denylist. Any hit rejects the record.
6. **Reject means rewrite.** The tool returns the rule that failed and the agent gets one more try. If that fails too, we store the lines with a `no_rationale` marker and no text.

---

## 3. Enforcement: the Stop-hook gate

*Proposed amendment (14 Dec 2026): changed lines are the unit of coverage, and the whitespace exemption preserves leading indentation.*

```mermaid
flowchart LR
    A["Stop fires"] --> B{"Private session<br/>or no edits?"}
    B -->|yes| OK["Allow stop"]
    B -->|no| C{"Only trailing whitespace,<br/>blank lines or line endings?"}
    C -->|yes| OK
    C -->|no| D{"Record covers every<br/>changed line?"}
    D -->|yes| OK
    D -->|no| E{"Already blocked<br/>this turn?"}
    E -->|no| BL["Block once<br/>ask for ctx_record"]
    E -->|yes| NR["Allow stop<br/>mark uncovered lines no_rationale"]
```

The gate blocks once per turn at most, so it can't loop. If it errors or runs past 75 ms, the stop goes through.

It reads prepared local state only: the turn's eligible changed lines (tracked as edits happen) and the records written in that turn. There's no diff and no network call on this path. Coverage is tracked by changed line rather than by file, so recording one hunk and then editing another still triggers the gate for the newly changed lines.

We detect insignificant whitespace turns ourselves; the agent doesn't get to declare them. Normalization strips carriage returns and trailing whitespace and ignores blank lines, while preserving leading indentation (so Python and YAML indent changes still require a record). If the normalized line hashes didn't change, the turn needs no record.

Subagents get the same gate on their own stop event, carrying the parent turn ID.

| Harness | Stop block available | Source | Fallback |
| --- | --- | --- | --- |
| Claude Code | `Stop` and `SubagentStop` can block; payload carries `stop_hook_active` | `notes/terminal-harness-surfaces.md:28` records the flag only. Block behavior is from memory of the Claude Code hooks docs, not restated in the notes | None needed |
| Codex CLI | `Stop` and `SubagentStop`, `decision: "block"` "forces continuation" | `notes/terminal-harness-surfaces.md:114` | None needed |
| Copilot CLI | `agentStop` and `subagentStop` "block and force another turn" | `notes/terminal-harness-surfaces.md:256` | None needed |
| Others, and hook-less harnesses | Not established | Not researched for this purpose | `AGENTS.md` instruction plus the tool; coverage will be lower |

We haven't run any of these four rows ourselves. Checking them by hand is the first thing the `M1a` feasibility probe has to deliver.

---

## 4. Compaction and serve-time rules

We chose per-line lineage. Each line of code keeps the ordered list of records whose turns wrote or changed it, and once the agent has written a record, nothing merges, shortens or rewrites its text.

The reason is accuracy at read time. The reader sees exactly what the writing agent wrote, tied to the exact lines it wrote. Merging records would take either a model call or a lossy heuristic, and both can invent a constraint or drop one. We also looked at "newest record wins" and rejected it: on its own, it lets a rename erase the constraint behind the code.

### 4.1 Compaction

Compaction runs when a commit reaches a remote ref.

```mermaid
flowchart LR
    A["Commit reaches<br/>a remote ref"] --> B["For each line in the commit:<br/>turns that wrote or changed it"]
    B --> C{"Turn mechanical or<br/>whitespace-only?"}
    C -->|yes| PT["Pass through<br/>line keeps earlier lineage"]
    C -->|no| D["Add record<br/>to the line's lineage"]
    D --> E{"Listed in a later<br/>record's supersedes?"}
    E -->|yes| H["Hide from serving<br/>keep ID for audit"]
    E -->|no| F["Keep"]
    F --> G["Drop records with<br/>no surviving line, then publish"]
```

| Rule | Detail |
| --- | --- |
| **Lineage inheritance** | When a later turn replaces a hunk, the new lines inherit the lineage of the lines they replaced, then add their own record |
| **Mechanical pass-through** | A `mechanical` record or a turn changing only trailing whitespace, blank lines or line endings adds nothing to lineage. A rename cannot push a constraint out |
| **Explicit supersession only** | A record is hidden only when a later record names it in `supersedes`. Nothing is superseded by inference |
| **Survival** | A record with no surviving line in the commit is dropped from the bundle. Its code is gone |
| **Deletions** | A record whose turn only removed code anchors to the lines just before and after the removal |
| **No text changes** | Bundles carry records byte-for-byte as validated |

### 4.2 Serve

Serving runs in the reader's developer workspace and never touches the network.

```mermaid
flowchart LR
    A["Request<br/>read hook, MCP or CLI"] --> B["Lineage for repo + file<br/>merged only"]
    B --> C["Hash file on disk<br/>re-anchor by line hash"]
    C --> D{"Live drift<br/>above 0.7?"}
    D -->|yes| S["Suppress<br/>count metric"]
    D -->|no| E["Order: constraints, then decisions<br/>newest first, at most 3 per span"]
    E --> F["Escape, cap, frame as data<br/>return with record IDs"]
```

| Rule | Detail |
| --- | --- |
| **Re-anchor** | Stored line hashes are matched against the file as it sits on disk. Line numbers are never trusted |
| **Order** | `constraint` records first, then `decision`, newest first within each kind |
| **Cap** | At most 3 records per span, 600 tokens for a file index, 1,500 tokens for one span |
| **Drift** | A record whose lines mostly no longer match (drift above 0.7) is suppressed |
| **IDs shown** | Every served record carries its ID so the reader agent can name it in `supersedes` |
| **Framing** | Records are wrapped as dated historical data with escaped delimiters |

---

## 5. AWS deployment architecture

This is the at-scale store. It lives in one AWS account and one home region, across multiple AZs, with no public endpoint. Developer workspaces and CI reach `ctx-api` over the firm's private path, and neither ever holds S3 or database credentials.

```mermaid
flowchart LR
    subgraph CORP["Corporate network"]
        direction TB
        LAP["Developer workspace (local or VDI)<br/>ctx binary + local SQLite"]
        CIR["CI runner<br/>ctx ci remap"]
        IDP["Identity provider<br/>OIDC / SSO"]
        FRG["Forge<br/>repo ACL source"]
    end

    TGW["Direct Connect /<br/>Transit Gateway<br/>private path"]

    subgraph AWS["AWS account: ctx (one home region, multi-AZ)"]
        subgraph VPC["VPC, private subnets"]
            ALB["Internal ALB<br/>Route 53 private zone, ACM TLS"]
            API["ctx-api on EKS<br/>stateless Go, 2+ AZ<br/>JWT authn, repo ACL, merged gate"]
            WRK["Async worker on EKS<br/>auto-purge, rescan, retention"]
            VPCE["VPC endpoints<br/>S3, SQS, KMS, Secrets, Logs"]
            PG[("Aurora PostgreSQL<br/>Multi-AZ, KMS, IAM auth<br/>records, lineage, change log")]
            PGV["Deferred: pgvector<br/>approved embedding host"]
        end
        S3[("S3 bundles bucket<br/>SSE-KMS, versioning<br/>Object Lock or lifecycle TTL")]
        SQS["SQS + DLQ<br/>async jobs"]
        KMS["KMS CMK +<br/>Secrets Manager"]
        CW["CloudWatch + CloudTrail<br/>metrics, S3 data events"]
        SCH["EventBridge Scheduler<br/>retention sweep"]
        AUD[("S3 audit bucket<br/>Object Lock")]
        SIEM["Firehose to firm SIEM<br/>or supervised archive"]
    end

    LAP -->|"1 HTTPS + user OIDC token"| TGW
    CIR -->|"2 HTTPS + workload OIDC token"| TGW
    TGW -->|3| ALB --> API
    API -->|"4 SQL"| PG
    API -->|5| VPCE
    VPCE --> S3
    VPCE --> SQS
    VPCE --> KMS
    SQS -.->|"6 jobs"| WRK
    WRK --> PG
    SCH -->|"7 schedule"| WRK
    API -.->|"8 JWKS, repo ACL lookups"| IDP
    API -.-> FRG
    CW -->|"9 audit trail"| AUD --> SIEM
    PG -.- PGV
```

| # | Path | Detail |
| --- | --- | --- |
| 1 | Developer workspace to `ctx-api` | HTTPS over the private path, bearer token from the firm IdP. Background only; never on a hook path |
| 2 | CI to `ctx-api` | Same endpoint. Workload identity token from the forge CI job, scoped to one repo |
| 3 | Private path to ALB | Internal ALB only. Route 53 private hosted zone. No internet gateway on the service subnets |
| 4 | `ctx-api` to Aurora | IAM database auth, TLS. Server-side `status = 'merged'` filter lives here |
| 5 | `ctx-api` to AWS services | Through VPC endpoints. Bucket policy denies any request that does not come from the S3 endpoint |
| 6 | SQS to worker | **Auto-purge of quarantined records**, rescan on rule update, tombstone fan-out. No human triage queue |
| 7 | Scheduler to worker | Retention sweep per `retention_class`. Skips rows with `legal_hold = true` |
| 8 | `ctx-api` to IdP and forge | Token validation keys and repo membership, cached briefly. One ACL source: the forge |
| 9 | Audit trail | API read, write and delete logs plus S3 data events, to an Object Lock bucket, then to the firm archive |

| Component | Status | Role | Key control |
| --- | --- | --- | --- |
| `ctx-api` | Core | Authn, repo ACL, merged gate, sync, ingest | Stateless; no developer workspace ever talks to S3 or Postgres |
| S3 bundles bucket | Core | Immutable record bundles, ULID keys | SSE-KMS, versioning, Block Public Access, Object Lock or lifecycle TTL per the ruling |
| Postgres | Core | Records, lineage, commit links, change log | Encrypted, Multi-AZ, point-in-time recovery |
| Aurora PostgreSQL | *proposed* | Managed Postgres | IAM auth; RDS PostgreSQL Multi-AZ is the simpler alternative |
| EKS | *proposed* | Runs `ctx-api` and the worker | Firm Kubernetes default; IAM roles per service account |
| Internal ALB + Route 53 private zone | *proposed* | Private entry point | ACM certificate; no public listener |
| Direct Connect / Transit Gateway | *proposed* | Corporate to VPC path | Reuse existing landing-zone connectivity |
| VPC endpoints | *proposed* | Private access to S3, SQS, KMS, Secrets Manager, Logs | Endpoint policies limited to this account |
| SQS + DLQ | *proposed* | Async jobs off the request path | At-least-once; jobs must be idempotent |
| EventBridge Scheduler | *proposed* | Retention sweep trigger | One schedule per environment |
| KMS CMK + Secrets Manager | *proposed* | Encryption keys; forge API credential | Key policy limited to the two service roles |
| CloudWatch + CloudTrail | *proposed* | Metrics, logs, S3 data events | Feeds the audit bucket |
| S3 audit bucket + Firehose | *proposed* | Tamper-evident audit trail to the firm SIEM | Object Lock; separate from the bundles bucket |
| Amazon Macie on the bundles bucket | *proposed, optional* | Third-line PII and secret detection | Findings feed the auto-purge job |
| pgvector + embedding host | Deferred | Cross-repo semantic search | Off until an embedding host is approved |

For `ctx-api` compute we looked at three options. We recommend EKS on the firm platform, because if a shared cluster already exists it adds the least new operational surface. ECS on Fargate needs no cluster but gives us a second container platform to govern. Lambda behind a private API Gateway has the lowest idle cost, but it needs RDS Proxy and brings cold starts onto the sync path.

We haven't decided the home region, data residency or disaster recovery. All three wait on the governance ruling.

---

## 6. Data inventory

*Proposed amendment (14 Dec 2026): split the forge column into `Git / MR` and `Forge package registry (pilot)` so the pilot store matches the inventory.*

| Data | Author's workspace | Git / MR | Forge package registry (pilot) | S3 (AWS) | Aurora (AWS) | Reader cache |
| --- | --- | --- | --- | --- | --- | --- |
| Human prompts, transcripts, tool output | Stay in the harness; `ctx` does not copy them | **Never** | **Never** | **Never** | **Never** | **Never** |
| Worktree snapshots | Yes | **Never** | **Never** | **Never** | **Never** | **Never** |
| Agent-written record (`kind`, `why`, `constraint`, `rejected`) | Yes | **Never** | Yes (restricted drafts, then merged bundles) | Yes | Yes (for search) | Merged only |
| Per-line hashes, lineage, `supersedes` | Yes | **Never** | Yes (in bundles and manifests) | Yes | Yes | Merged only |
| Commit links | Yes | **Never** | Yes (commit manifests) | No | Yes | Yes |
| `author_id`, harness, model ID, retention class, legal hold | Yes | **Never** | Bundle metadata only (no legal hold) | No | Yes | No |
| `no_rationale` markers | Yes | **Never** | **Never** | No | Count only | No |
| Change log sequence | No | **Never** | Yes (sequence and tombstones, authorized sync only) | No | Yes | Cursor only |
| Read, write, delete audit | Local metrics only | **Never** | Forge access logs only | Audit bucket | No | No |

Git repositories and merge requests never hold `ctx` rationale or lineage. During the pilot, shared bundles, commit manifests, change sequences and tombstones live in the forge package registry (subject to capability verification and the books-and-records ruling); at scale they move to S3 and Aurora. We keep `author_id` so that delete requests can be authorized and audited. It identifies the account the agent ran under.

---

## 7. Data flows and process flows

### 7.1 Capture and record (one turn)

```mermaid
sequenceDiagram
    autonumber
    participant A as Harness agent
    participant H as ctx hooks
    participant R as ctx_record (MCP or CLI)
    participant V as Validator
    participant L as Local SQLite
    A->>H: Prompt submitted: snapshot at turn start
    A->>H: After each edit: edit event (file, hunk)
    A->>H: Stop
    Note over H: Uncovered changed lines in this turn? Local check, 75 ms budget
    H-->>A: Block once: record the why for the uncovered lines
    A->>R: ctx_record(kind, why, constraint, rejected, files, supersedes)
    R->>V: Validate
    Note over V: Caps, edit-set rule, prose-only lint, stage-1 scan
    V-->>A: Accepted, or rejected with the failing rule (agent rewrites once)
    V->>L: Store record with line hashes from the turn diff
    A->>H: Stop again: allowed
```

### 7.2 Compact and publish

```mermaid
sequenceDiagram
    autonumber
    participant W as ctx worker
    participant L as Local SQLite
    participant G as Local git
    participant A as ctx-api
    participant P as Aurora
    participant S as S3
    W->>G: Detect a commit reachable from a remote ref
    W->>L: Load turn records and line lineage for the commit's files
    Note over W: Compaction: per-line lineage, mechanical pass-through, explicit supersedes, drop records with no surviving line
    W->>L: Write commit link and compacted bundle
    Note over W: Policy check: repo enabled, session not private. Stage-1 rescan
    W->>A: PUT bundle + OIDC token (TLS, private path)
    Note over A: Validate token, check repo ACL
    A->>S: PutObject bundle (SSE-KMS)
    A->>P: Insert status=draft, append change_log
```

### 7.3 Merge remap

```mermaid
sequenceDiagram
    autonumber
    participant F as Forge
    participant C as CI job
    participant A as ctx-api
    participant P as Aurora
    participant S as S3
    participant Q as SQS + worker
    F->>C: Merge to protected branch
    C->>F: Get pre-merge commits (forge API)
    C->>A: Get bundles for those commits (workload token)
    A->>P: Read commit links and lineage
    A->>S: Get bundles
    Note over C: Remap: exact line hash, then normalized hash + context, then blame fallback, else orphaned
    Note over C: Stage-2 secret and canary scan
    C->>A: PublishChanges (remap, merged or quarantined)
    A->>P: Upsert lineage (unique key), flip status, append seq
    A->>Q: On quarantine: enqueue automatic purge
```

### 7.4 Sync and serve

```mermaid
sequenceDiagram
    autonumber
    participant G as Reader agent
    participant X as ctx (hook, MCP, CLI)
    participant L as Local cache
    participant A as ctx-api
    participant P as Aurora
    X->>A: SyncSince(repo, last_seq), background
    Note over A: Authz, merged-only filter
    A->>P: Read change_log after seq
    A-->>X: Batch: inserts, remaps, supersessions, tombstones
    X->>L: Apply batch, advance cursor
    G->>X: File read hook or ctx_why
    X->>L: Lineage for (repo, file)
    Note over X: Hash file on disk, re-anchor, drop drifted, order constraints first, cap 3, frame
    X-->>G: Framed records with IDs, within the token cap
    Note over G,L: Steps 5 to 7 make zero network calls
```

### 7.5 Delete and retention

```mermaid
sequenceDiagram
    autonumber
    participant U as Policy job or admin
    participant A as ctx-api
    participant P as Aurora
    participant S as S3
    participant D as Audit trail
    participant T as Reader cache
    U->>A: Delete record, or retention sweep
    A->>P: Check actor, legal_hold, retention_class
    alt Ruling: not a record
        A->>S: Delete object, all versions
        A->>P: status=deleted, clear text, append tombstone
    else Ruling: books and records
        A->>P: Hide from serving. Object stays under Object Lock
    end
    A->>D: Actor, time, outcome
    T->>A: SyncSince picks up the tombstone
    Note over T: Purge local copy on next sync (best effort while offline)
```

### 7.6 `ctx_record` validation

```mermaid
flowchart LR
    A["ctx_record call"] --> B{"Schema and<br/>caps ok?"}
    B -->|no| RJ["Reject with the failing rule<br/>agent rewrites once"]
    B -->|yes| C{"Files in this turn's<br/>edit set?"}
    C -->|no| RJ
    C -->|yes| D{"Prose lint and<br/>stage-1 scan clean?"}
    D -->|no| RJ
    D -->|yes| E["Attach to lines<br/>from the turn diff"]
    E --> F["Stored locally"]
```

### 7.7 Rollout gates

*Proposed amendment (14 Dec 2026): aligned with the `M0a`, `M1a` and `M1b` sequence in [implementation-plan.md](implementation-plan.md).*

```mermaid
flowchart LR
    M0A["M0a: Synthetic access<br/>offline prep, vendor probe approval"] --> M1A["M1a: T1 feasibility probe<br/>binding, sandbox, continuation, timeout"]
    M1A -->|fail| X1["Stop M1a<br/>test approved alternative"]
    M1A -->|pass| M1B["M1b: Capture build + T7a<br/>T2 to T7a, coverage, tokens, p99"]
    M1B -->|fail| X2["Stop M1b<br/>rework capture or runtime"]
    M1B -->|pass| M2["M0b, T7b and M2<br/>ruling, frozen eval, local production core"]
    M2 --> D{"Ruling: books<br/>and records?"}
    D -->|no| M3["M3: Team pilot<br/>on forge packages"]
    M3 --> F{"Pilot passes?<br/>no: stay local-only"}
    F -->|yes| M4["M4: AWS build<br/>when a trigger fires"]
    D -->|yes| H["Skip forge pilot store<br/>approved WORM store or firm archive"]
    H --> M4
```

---

## 8. Rollout, risks, next actions

### 8.1 Rollout stages and pilot bar

*Proposed amendment (14 Dec 2026): aligned with the `M0a`, `M1a`, `M1b`, `M0b`/`T7b`, `M2`, `M3` and `M4` gates in [implementation-plan.md](implementation-plan.md).*

The stages run in this order (`M0b` governance runs in parallel with `M1`, and is required before any real developer capture). Each gate has to meet its exit criterion before the next starts.

| Stage | Scope | Exit criterion |
| --- | --- | --- |
| **M0a: Synthetic access** | Offline fixture prep, no-op timing runner and sanitized event schema; explicit vendor approval for authenticated probes in disposable synthetic repos (no real developer sessions) | Vendor authorization recorded (or stay offline for unapproved vendors) |
| **M1a: T1 feasibility probe** | Run probes P1 to P12 on Claude Code and Codex CLI (turn binding, sandboxed SQLite writes, forced continuation, fail-open timeout); freeze sanitized fixtures and capability matrix | One continuation, no second block, verified turn binding, working sandboxed write path and measured fail-open behavior on both harnesses |
| **M1b: Capture build and T7a** | Build T2 to T6 against frozen fixtures (turn lifecycle, changed-line attribution, `ctx record`, validator, Stop-hook gate) and run the preregistered mechanical comparison (T7a) on both harnesses | Both harnesses reach `PROCEED` (coverage >= 85%, added raw tokens <= 10%, external hook p99 <= 75 ms, zero safety or attribution defects); pilot coverage threshold frozen |
| **M0b and T7b: Governance and independent evaluation** | Written ruling on whether records are books and records; retention and access policy; default-on capture sign-off; independent engineers freeze scenarios and run paired usefulness replay (T7b) | Ruling and sign-off in hand; frozen scenarios and directional paired results recorded |
| **M2: Local production core** | Low-level design, standalone binary, Claude Code and Codex adapters (CLI and MCP), per-line lineage compaction, local retrieval, opt-in ContextPlate integration | Fresh reader preserves the invariant after a simulated squash merge in both harness directions |
| **M3: Team pilot** | Publish, CI remap, stage-2 scan, sync, on the forge package registry (after verifying registry capabilities, or an approved compliant store if immutable retention is required). One repo, 6 to 10 developers, two harnesses | Pilot bar below |
| **M4: AWS build** | `ctx-api`, S3, Postgres, per section 5 | Built only when a trigger fires (enforced legal hold, per-record access, more than a few repos, or cloud agents needing access) with service approvals |
| **Later** | Cross-repo search (`pgvector`), more harnesses | Approved embedding host; proven need |

The pilot bar carries over from the earlier research, adjusted for this design:

- Beat the baseline (existing merge request text plus an `AGENTS.md` rule, no `ctx`) by 15 points or more on the frozen scenarios.
- At most 1 false alarm in 60 harmless requests.
- Zero seeded secrets published, and zero poisoned records followed.
- Added raw tokens at 10% or less per harness (counting cached input once).
- Record coverage meeting the threshold frozen after `M1b`. We aren't going to guess it here.

If the pilot misses the bar, we stay local-only and don't build the AWS store.

### 8.2 Storage sketch

This isn't a schema. It's enough to size the work.

| Store | Holds |
| --- | --- |
| Local SQLite (`~/.ctx/ctx.db`, user-only) | Turns, edit events, records, per-line hashes, line lineage, commit links, reader cache, sync cursor |
| Local git object store (`~/.ctx/objects`) | Worktree snapshots of tracked, modified files. Never uploaded |
| Blob store (packages or S3) | One immutable bundle per commit: records plus the lineage rows that cite them, ULID-keyed |
| Index (Postgres, AWS store only) | `records`, `line_lineage (repo_id, commit_sha, file_path, line_hash, record_ulid, rank)`, `commit_links`, `change_log (seq)`, retention class, legal hold |

### 8.3 Residual risks

These are the risks the design reduces but doesn't remove.

| Risk | Why it remains | Mitigation in the design |
| --- | --- | --- |
| **Steered records** | The writing agent can be influenced by what it read | Edit-set rule, prose-only lint, caps, framing, merged-only serving. Pilot bar: zero poisoned records followed |
| **Unfaithful rationale** | An agent may justify after the fact or drop the user's real constraint | `constraint` field and `kind` force it to state the invariant. The prototype benchmark used verbatim prompts, so the eval must be rerun |
| **Sensitive text in a record** | The model avoids it most of the time, not always | Stage-1 at write, rescan at publish, stage-2 in CI, automatic purge |
| **Token overhead** | One extra short turn per edit turn | Trailing-whitespace, blank-line and line-ending skip; counts against the 10% bar |
| **Mislabelled `mechanical`** | An agent can label a real decision as mechanical | Coverage and kind-mix metrics; not preventable deterministically |
| **Cap of 3 hides an older record** | Hot lines can collect many records | Constraints are ordered first; `ctx why --all` shows the full lineage |
| **Default-on consent** | Removes the per-session human step | Needs explicit sign-off at the governance stage |

### 8.4 Unverified

- Stop-hook blocking on each harness, including whether the block reason reaches the model and what one forced turn costs.
- Whether agents write useful records under the gate, and how often the first attempt is rejected.
- AWS specifics (Object Lock mode, Aurora IAM auth limits, endpoint policy syntax).
- The 3-record cap and the 0.7 drift threshold. Both are starting values we haven't measured.

### 8.5 Next actions

1. **Complete M0a** (disposable fixtures, no-op timing runner, sanitized event schema) and record vendor approvals for authenticated synthetic probes.
2. **Run M1a (T1 feasibility probe)** on Claude Code and Codex CLI to verify turn binding, sandboxed writes, continuation and fail-open timeouts, and freeze sanitized fixtures.
3. **Build and measure M1b (T2 to T7a)** against the frozen fixtures to test mechanical feasibility (coverage, added raw tokens and external hook latency).
4. **Complete M0b and T7b in parallel** (books-and-records ruling, default-on capture sign-off, independent frozen evaluation scenarios) before any real developer capture.
5. **Write the M2 low-level design** (binary toolchain, storage schema, adapter interfaces) once `M1b` passes, and confirm the proposed AWS services against the firm's approved list before `M4`.
