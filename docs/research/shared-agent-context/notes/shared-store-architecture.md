# Shared, team-level store for coding-agent context tied to one git repo: storage, sync, attribution and governance (as of Dec 2026)

Scope note: this covers storage/sync/attribution/governance only. Entire and git-ai appear only for their storage mechanics. Hook APIs and the wider product landscape are out of scope. Sources were fetched 2026-12-06/07 unless a date is given. Some fetches came from cached copies dated Oct–Nov 2026, as noted inline. "ctx" figures (80 ms hook deadline, ~670 MB/month for a busy week, 15,662 actions/week) come from the assignment brief, not from external sources.

---

## Q1. Option 1: commit records into the repo as files (.ctx/ or .specstory/-style folder)

### Takeaway
Committing records is the only option that survives a server-side squash merge with no extra machinery, because the files ride along in the squashed tree, and it inherits repo ACLs for free. It is the worst option for governance. Deleting anything means rewriting history, and GitLab says copies survive in MR diffs, job logs, exports, backups and search indexes. Size limits can block pushes and MR creation, and the records add review noise. The two leading tools with storage designs in this space (Entire, git-ai) both deliberately keep transcripts OFF the working branches.

### Cited Findings
- Entire keeps prompts and transcripts out of source branches: "prompts, transcripts, session context, and checkpoint metadata live in checkpoint storage", and "Entire does not add extra commits to your working branch." — [Entire checkpoint storage](https://docs.entire.com/guides/checkpoints/checkpoint-storage); [Entire sessions overview](https://docs.entire.com/guides/sessions/overview.md)
- git-ai: agent sessions "are scanned and redacted, and saved outside of Git," which keeps repos lean and keeps "PII or secrets from leaking." — [git-ai README](https://raw.githubusercontent.com/git-ai-project/git-ai/main/README.md) (cached 2026-11-25)
- GitLab repository size is "the accumulated size of all files in the repository" (like `du` on the hashed storage path) and is recalculated at most every 15 minutes. When the limit is exceeded, "certain operations like pushing, creating merge requests, and uploading LFS objects are restricted." Self-managed admins set the limit; GitLab.com limits are "pre-defined" on a linked page. — [GitLab repository size](https://docs.gitlab.com/user/project/repository/repository_size/)
- Removing data from GitLab history means either `git filter-repo` or the "Remove blobs" feature (Owner role; Settings > Repository > Repository maintenance), followed by housekeeping and "Prune unreachable objects". "Redact text" replaces exact matches with `***REMOVED***`; regex and glob are not supported. Removal does NOT delete copies in "job logs, MR diffs, exports, backups, or search indexes", and GitLab advises rotating exposed secrets. — [GitLab repository size / sensitive data](https://docs.gitlab.com/user/project/repository/repository_size/)
- GitLab secret push protection scans only diffs. It does not check a file or diff patch larger than 1 MiB, and it skips the whole push if the push changes more than 3,150 paths or 350,000 lines. On a scan timeout, GitLab accepts the push. — [GitLab secret push protection](https://docs.gitlab.com/user/application_security/secret_detection/secret_push_protection/)

### Inferences
- Squash merge is a plus here, not a problem. Files on the feature branch are carried into the squash commit's tree, so the records reach the target branch without any MR-API remapping. Records that store line numbers or commit SHAs, though, will point at pre-squash commits that are no longer on main. Records should therefore key on content (file path + line-content hash), not commit SHA.
- To avoid merge conflicts, use one immutable file per session or record (for example `.ctx/records/<ulid>.json`) with no shared index file. The index can be rebuilt locally. A shared `index.json` or SQLite file in the repo would conflict on every concurrent MR.
- Review noise and bloat: at ctx's measured rate (~670 MB/month for one busy developer, including worktree snapshots, per the brief), committing raw data is not viable. Only small redacted excerpts are plausible: prompt + agent message, no tool outputs, no snapshots.
- Reviewers do see the records in the MR. In a regulated firm that is arguably a governance advantage: human review before anything is published. In practice it is noise that reviewers will skim.
- Transcript files larger than 1 MiB, or bulk pushes, would bypass GitLab's push-time secret scanning. Scanning has to happen client-side before the commit.
- Right-to-delete is effectively impossible across all clones and forks once a file has been pushed.

### Gaps
- No primary source fetched for SpecStory's `.specstory/` layout or its merge-conflict behavior. Treat it as an example the user supplied.
- GitLab.com's actual numeric repository size limit as of Dec 2026 was not retrieved; the docs page defers to a linked limits page.

---

## Q2. Option 2: git notes (refs/notes/*)

### Takeaway
Notes attach metadata to a commit SHA without touching the code history, and they inherit repo ACLs. However, they are not fetched or pushed by default. They do not follow cherry-picks or server-side squash/rebase merges. Their rewrite-following on local amend/rebase is opt-in. A single notes ref is a serialization point that git-ai found breaks down at ~1k commits/hour. GitHub does not display notes. GitLab's display of custom notes namespaces is unclear (sources conflict). git-ai is the main adopter and has added an opt-in HTTP backend to escape these limits.

### Cited Findings
- **Storage model.** Notes default to `refs/notes/commits`; override with `core.notesRef`, `GIT_NOTES_REF` or `--ref`. "A notes ref is usually a branch which contains 'files' whose paths are the object names for the objects they describe", with two-hex-digit directory fanout. "Every notes change creates a new commit at the specified notes ref." — [git-notes docs](https://git-scm.com/docs/git-notes)
- **Rewrite following.** `notes.rewrite.<command>` covers only `amend` and `rebase` (default true). However, `notes.rewriteRef` "Does not have a default value; you must configure this variable to enable note rewriting." `notes.rewriteMode` can be `overwrite`, `concatenate` (default), `cat_sort_uniq` or `ignore`. The git-notes page does not mention cherry-pick at all. — [git-notes docs](https://git-scm.com/docs/git-notes)
- **Merging.** `git notes merge` strategies are `manual` (default), `ours`, `theirs`, `union` and `cat_sort_uniq`. They can be set per ref with `notes.<name>.mergeStrategy`. — [git-notes docs](https://git-scm.com/docs/git-notes)
- **Push/fetch.** The default fetch refspec written by `git remote add` is `+refs/heads/*:refs/remotes/origin/*`, so only branches are fetched by default. — [Pro Git: The Refspec](https://git-scm.com/book/en/v2/Git-Internals-The-Refspec). Notes need an explicit refspec such as `+refs/notes/*:refs/notes/*`. Gerrit's reviewnotes plugin uses `refs/notes/review`, fetched explicitly. — [Tyler Cipriani, "Git notes: git's coolest, most unloved feature" (2022)](https://tylercipriani.com/blog/2022/11/19/git-notes-gits-coolest-most-unloved-feature/)
- **Forge UI.** GitHub "opted to stop displaying commit notes in 2014" — [Cipriani (2022)](https://tylercipriani.com/blog/2022/11/19/git-notes-gits-coolest-most-unloved-feature/). git-ai's docs say: GitHub "Notes can be pushed but aren't displayed in the web UI". GitLab has "Native support for Git notes with web UI visibility". Bitbucket notes "can be pushed but aren't displayed". — [git-ai: How Git AI works](https://usegitai.com/docs/how-git-ai-works). CONFLICT/UNCERTAINTY: GitLab issue #15029, "Add support for git-notes in commit messages", asks for notes in custom namespaces (for example `refs/notes/accurev`) to be shown via configuration and appears still open (last edited May 28, 2025 by bot). That suggests custom namespaces such as `refs/notes/ai` or `refs/notes/ctx` are not shown in GitLab's UI even if `refs/notes/commits` might be. — [GitLab issue 15029](https://gitlab.com/gitlab-org/gitlab/-/issues/15029)
- **git-ai's notes design (spec v3.0.0).** Logs "MUST be stored under the `refs/notes/ai` namespace" and implementations "MUST NOT use the default `refs/notes/commits`". There is at most one log per commit. A note has an attestation section (file → session/prompt key → line ranges), then `---`, then JSON metadata (`schema_version` "authorship/3.0.0", `base_commit_sha`, `prompts`, `sessions`, `humans`). The `messages` array was removed in v1.3.4 and "MUST NOT appear in new notes". Prompt records may carry a `messages_url` "pointer to externally-stored conversation transcript". Stash attribution lives in `refs/notes/ai-stash`. — [Git AI Standard v3.0.0](https://raw.githubusercontent.com/git-ai-project/git-ai/main/specs/git_ai_standard_v3.0.0.md) (cached 2026-10-15)
  - Note: an older DeepWiki description shows prompts with `messages` inside the note and a notes merge using the "ours" strategy. This reflects pre-v1.3.4 behavior and conflicts with the current spec. — [DeepWiki git-ai storage architecture](https://deepwiki.com/acunniffe/git-ai/8.1-storage-architecture)
- **git-ai sync.** "Authorship Log notes are synced to the remote repository after successful pushes or fetches." Early versions required manual refspecs, which was "cumbersome". git-ai wraps git (overhead ~10–20 ms per command), and notes sync took ~0.007–0.011 s for 1,000 to 100,000 notes. — [How Git AI works](https://usegitai.com/docs/how-git-ai-works)
- **Notes at scale.** git-ai's 2026-05-11 changelog says the default notes ref works at most scales, but on repos landing "~1k commits/hour" the fetch-merge-push cycle "can lose to contention" and some notes pushes get dropped. It added an opt-in HTTP backend (`notes_backend.kind = "http"`) that replaces `refs/notes/ai` with a "commit-addressable HTTP store" with a local SQLite cache and async daemon flush. `git push` no longer touches the notes ref, `git pull` pre-warms the cache for up to 500 commits, and `git ai notes migrate` bulk-uploads existing notes. — [git-ai changelog 2026-05-11](https://usegitai.com/changelog/2026-05-11)
- Other git-ai changelog fixes: "Authorship notes survive rebases" and "Notes tree fanout consistency" (Apr 25, 2026); "Squash merge fix — notes stay on the right commits" (Jun 8, 2026); "pull --rebase no longer drops authorship notes when the daemon starts cold" (Jul 6, 2026). The changelog page carries a banner "Git AI is now part of OpenAI" (no date shown). — [git-ai changelog](https://usegitai.com/changelog)

### Inferences
- Notes are keyed by commit SHA. Two developers adding notes for different commits write different paths in the notes tree, so the content merge is trivial. The ref update is still non-fast-forward, so every writer must fetch → `git notes merge` → push, retrying on rejection. That is the contention git-ai hit. With a strategy like `cat_sort_uniq` or `union`, merges are automatic but not truly conflict-free under concurrency.
- Notes attach to commits, not to sessions or lines. A turn that never becomes a commit (abandoned, squashed away, amended) has nowhere to hang unless you key on the pre-squash commit and remap later. For ctx, notes fit "commit → record IDs + line ranges" pointers better than transcript bodies (git-ai removed `messages` from notes for this reason).
- Squash merge on GitLab: the server creates a new SHA, and notes on the branch commits do not follow (see Q7). Remapping must happen in CI or a webhook.
- Deletion: removing a note creates a new notes commit, but the old blob stays reachable from notes history until that history is rewritten or squashed (for example by resetting the notes ref to a fresh orphan commit) and the server prunes. Every developer's clone that fetched the notes still has a copy.
- No size limit specific to notes was found. They count toward repository size like any other objects (see Q1 on GitLab limits).

### Gaps
- Could not confirm from GitLab docs whether GitLab's UI shows `refs/notes/commits` and/or custom notes refs as of Dec 2026. git-ai's claim and the open GitLab issue conflict.
- Could not find GitLab docs on whether protected branches or push rules apply to `refs/notes/*`. They are documented for branches and tags; for other refs I found nothing either way.
- No date found for the git-ai/OpenAI transaction. Only the banner was seen.

---

## Q3. Option 3: custom refs or an orphan/shadow branch (refs/ctx/*, Entire-style checkpoints)

### Takeaway
Entire is the reference design. It started with one orphan branch (`entire/checkpoints/v1`) and from CLI 0.10.0 made per-checkpoint refs (`refs/entire/checkpoints/<shard>/<id>`, ULID IDs) the default. Those refs are pushed by a pre-push hook to one chosen "checkpoint sync remote" and linked to code commits with an `Entire-Checkpoint` commit trailer. Per-record refs are append-only and do not conflict. They inherit repo ACLs but share git's deletion problem.

### Cited Findings
- Entire's default (ref-based) backend gives each checkpoint "its own ref at `refs/entire/checkpoints/<shard>/<id>`" with 26-char ULID IDs. The branch-based backend keeps all checkpoints on `entire/checkpoints/v1` under `<first two chars>/<rest of ID>/` with 12-char hex IDs. Repos enabled before CLI 0.10.0 stay branch-based until switched, and a backend switch "deletes nothing". — [Entire checkpoint storage](https://docs.entire.com/guides/checkpoints/checkpoint-storage)
- Entire "pushes it when you push". Ref-based checkpoints "are pushed as queued per-checkpoint refs by the pre-push hook". With multiple remotes, Entire picks one checkpoint sync remote, and `entire status` shows how many checkpoints have not reached it. Settings live in `.entire/settings.json` or `.entire/settings.local.json`. — [Entire checkpoint storage](https://docs.entire.com/guides/checkpoints/checkpoint-storage)
- Linking: Entire adds "an `Entire-Checkpoint` trailer" to the commit message, and "Entire stores checkpoint metadata in your repository, in its own Git ref or on the checkpoints branch depending on the storage backend." — [Entire sessions overview](https://docs.entire.com/guides/sessions/overview.md)
- Entire signs checkpoint commits by default with the user's Git key. Its optional OpenAI Privacy Filter runs at push time but "only runs on the `entire/checkpoints/v1` branch backend". — [Entire privacy and redaction](https://docs.entire.io/guides/configuration/privacy-and-redaction.md) (cached 2026-10-16)
- Precedent for storing a whole database under a custom ref in a normal git repo: Dolt "supports using Git repositories as Dolt remotes" over HTTPS or SSH, storing data under "by default `refs/dolt/data`". — [Dolt remotes](https://www.dolthub.com/docs/concepts/dolt/git/remotes/)
- Default clones fetch only `refs/heads/*`, so custom refs are not downloaded unless a refspec is added. That keeps ordinary clones lean. — [Pro Git: The Refspec](https://git-scm.com/book/en/v2/Git-Internals-The-Refspec)

### Inferences
- Per-record refs (`refs/ctx/<user>/<session-ulid>`) are the most concurrency-friendly git option. Every write creates a new ref, nothing is ever fast-forwarded, and there are no merges. The cost is ref-count growth: tens of thousands of refs per year for a busy team, given 18 sessions plus 207 subagents per developer-week in the brief. A single orphan branch is the opposite: one ref, but every writer must rebase or merge onto it before pushing. That is presumably why Entire moved its default to per-checkpoint refs in 0.10.0 (Entire's docs do not state the reason).
- A trailer in the commit message, like `Entire-Checkpoint`, survives GitLab squash merges only if the squash commit message keeps it. GitLab's default squash message is the MR's squash commit description or a custom message, set via templates (Q7). A squash commit template that aggregates trailers, or a CI remap step, is needed.
- Deleting a per-record ref is cheap (`git push origin :refs/ctx/...`) and makes those objects unreachable on the server once housekeeping prunes them. That is much easier than removing blobs from a branch's history, but clones that already fetched the ref keep a copy.
- Signed commits (Entire's default) add tamper evidence, which is useful for audit, but make history rewrites for deletion more visible and disruptive.

### Gaps
- No GitLab documentation found on: whether non-branch/non-tag refs can be protected; whether push rules apply to them; whether there is a ref-count or ref-namespace quota; or how GitLab housekeeping treats unreachable objects from deleted custom refs, beyond the generic "prune unreachable objects".
- No primary source on ref-advertisement performance with very large ref counts (protocol v2 ref-prefix filtering would mitigate it, but this was not verified here).
- Gerrit `refs/changes/*` and GitHub `refs/pull/*` were not researched in depth in the time available.

---

## Q4. Option 4: separate object store (S3/GCS/Artifactory/GitLab generic packages), content-addressed by repo + commit/blob hash

### Takeaway
An object store keyed by commit SHA (or record ULID), plus a small index and a local SQLite cache, is the pattern git-ai adopted in 2026 to escape notes contention ("commit-addressable HTTP store" with local SQLite cache). Inside a GitLab shop, the Generic Packages registry offers a bucket-like store with GitLab auth, deletion and cleanup policies, and no new infrastructure. Deletion is a normal API call, not a history rewrite.

### Cited Findings
- git-ai HTTP notes backend: a "commit-addressable HTTP store" with a "local SQLite cache and an async daemon flush". Reads are local-first, and `git pull` pre-warms up to 500 commits. — [git-ai changelog 2026-05-11](https://usegitai.com/changelog/2026-05-11)
- GitLab Generic Packages: `PUT`/`GET /projects/:id/packages/generic/:package_name/:package_version/:file_name`, one API call per file. Auth options are a personal access token (`api` scope), a project access token, a CI/CD job token (recommended for pipelines) or a deploy token (`read_package_registry`/`write_package_registry`). By default, duplicate name+version uploads "are added to the existing package", and owners can disable duplicates. Packages can be deleted via UI or API, and there are cleanup policies. S3-compatible storage limits a single PUT to 5 GB. — [GitLab generic packages](https://docs.gitlab.com/user/packages/generic_packages/)
- Litestream (for comparison) replicates to "S3, GCS, Azure, SFTP, file, NATS, WebDAV, Alibaba OSS", showing the usual set of object-store backends a Go tool can target. — [Litestream VFS guide](https://litestream.io/guides/vfs/)

### Inferences
- Simplest design: immutable objects at `<repo-id>/sessions/<session-ulid>.jsonl.zst` (records) plus `<repo-id>/commits/<sha>.json` (commit → record pointers and line ranges). Every writer creates new keys, so writes never conflict. An index can be a periodic compaction job or simply "list prefix".
- With GitLab Generic Packages, one "package version" per session (or per day per user) maps naturally to append-only, and package-registry access follows GitLab project permissions and tokens, so there are no new IAM silos.
- Size/cost (illustrative, unsourced assumptions): if a 10-developer team shipped ctx's full ~670 MB per busy developer-month, that is ~6.7 GB/month, ~80 GB/year. That is trivial for object storage at commodity per-GB-month prices, and far too large for a git repo. Shipping only redacted prompt + agent-message records (no worktree snapshots or tool outputs) should cut this by one to two orders of magnitude. This needs measuring on ctx data.
- Weak spots: no built-in query; a per-record ACL needs its own metadata; consistency of "list" depends on the store. Deletion is easy, but object versioning or backup copies must also be purged.

### Gaps
- Did not verify whether reading Generic Packages requires Reporter role or follows project visibility; the page does not say.
- No authoritative S3/GCS/Artifactory price was fetched, so cost figures above are illustrative only.
- Artifactory was not researched.

---

## Q5. Option 5: central service (Postgres/SQLite-backed API, exposed via MCP and hooks), multi-repo/team tenancy

### Takeaway
A central service is the only option where deletion, retention, legal hold, per-record visibility, audit logging and cross-repo tenancy are first-class rather than bolted on. git-ai's commercial path ("secure prompt store", self-host or cloud, plus an HTTP notes backend) shows the market converging here for teams. The price is a real service with auth, an SLO and a security review. Hooks must still read from a local cache because of latency.

### Cited Findings
- git-ai for teams offers a "secure prompt store" that you can "Self-host it or run it in our cloud". Hosted "Squash and Merge / Rebase and Merge" attribution requires "Git AI for Teams or Open Source CI Actions". — [git-ai README](https://raw.githubusercontent.com/git-ai-project/git-ai/main/README.md)
- git-ai's Aug 10, 2026 release collapses "GitHub, GitLab, Bitbucket, and Azure identities ... into a single person", an example of identity mapping that a central service must do across forges. — [git-ai changelog](https://usegitai.com/changelog)
- The git-ai spec keeps transcripts outside git and lets prompt records carry a `messages_url` "pointer to externally-stored conversation transcript". This is the split of "attribution pointers in git, bodies in a service". — [Git AI Standard v3.0.0](https://raw.githubusercontent.com/git-ai-project/git-ai/main/specs/git_ai_standard_v3.0.0.md)

### Inferences
- Minimal service shape: one Postgres (or even SQLite plus Litestream for backup) with tables `records(id, repo, session, author, visibility, created_at, retention_class, legal_hold, body_ref)` and `line_spans(repo, commit_sha, path, start, end, content_hash, record_id)`. It needs an ingest endpoint called by the local worker or CI, and a read endpoint used by the background sync, with MCP as an optional extra read surface for harnesses that lack hooks.
- Tenancy: key everything by GitLab project ID and check access by calling the GitLab API with the user's token, or by mirroring project membership. That gives "inherit repo permissions" without a second ACL system (see Q12).
- This is the natural home for the cross-harness story: any harness's transcript adapter writes the same record schema.

### Gaps
- No public, documented reference architecture or numbers for git-ai's self-hosted prompt store were found.
- MCP server design and hook APIs are out of scope for this note.

---

## Q6. Option 6: replicated local SQLite (Litestream, LiteFS, libSQL/Turso, cr-sqlite, Dolt)

### Takeaway
None of these gives a simple, mature "every developer writes locally, team shares one database" model. Litestream and LiteFS are single-writer. Turso Sync and cr-sqlite allow independent local writes but resolve conflicts by last-writer-wins. cr-sqlite's maturity is unclear, LiteFS is getting "limited updates", and Turso's corporate status is in flux. Dolt is the most interesting fit: it can use the GitLab repo itself as a remote under `refs/dolt/data`, and push/pull do merges. But it is a heavy new dependency and inherits git's deletion problem. Since ctx records are append-only and insert-only, the CRDT machinery buys little over "each developer uploads immutable files".

### Cited Findings
- **Litestream VFS** (v0.5.x is current) reads a replicated DB "directly from object storage without restoring it to local disk first". It fetches pages on demand and polls for new LTX files; `PollInterval` defaults to 1 s, and 100–500 ms is suggested for low-latency reads. `PRAGMA litestream_lag` exposes staleness. The first access to a page "incurs storage/network latency before it is cached". The VFS is read-only, and writes fail with `attempt to write a readonly database`. — [Litestream VFS guide](https://litestream.io/guides/vfs/)
- **Litestream writable VFS**: writes go to a local buffer that syncs to object storage "every second or so (or on clean shutdown)". "we don't allow multiple writers", and nothing is "truly durable" until sync. It is described as narrowly scoped (Sprites cold start); ordinary apps should use Litestream as a sidecar. — [Fly.io: Litestream Writable VFS](https://fly.io/blog/litestream-writable-vfs/) (no date on page)
- **LiteFS**: Ben Johnson: "LiteFS hasn't been discontinued but we've refocused effort … so it's been getting limited updates", with no plan for significant work (quoted in a Feb 13, 2025 thread). — [Fly community: status of LiteFS](https://community.fly.io/t/what-is-the-status-of-litefs/23883). LiteFS Cloud was sunset (thread title). — [Fly community: Sunsetting LiteFS Cloud](https://community.fly.io/t/sunsetting-litefs-cloud/20829)
- **Turso Sync**: a local DB file bootstraps from the remote; `push()` sends local changes "as logical statements" with conflicts resolved by "last push wins"; `pull()` applies remote changes; offline writes are kept "in the local database file until they can be synced". It is described as the "modern equivalent of the `offline: true` flag" of libSQL embedded replicas. No GA/beta status was shown on the page. — [Turso Sync docs](https://docs.turso.tech/sync). A turso.tech blog page title seen in Dec 2026 search results carried the banner "Turso is joining Supabase to give every agent its own database" (details unverified). — [turso.tech blog](https://turso.tech/blog/local-first-cloud-connected-sqlite-with-turso-embedded-replicas)
- **cr-sqlite**: a loadable extension that allows "merging different SQLite databases together that have taken independent writes". Changesets are exchanged via the `crsql_changes` virtual table. It "Automatically handles merge conflicts. No options for manual merging". LWW is the default. "inserts into CRRs are 2.5x slower than inserts into regular SQLite tables". The extension must load on every connection, schema changes need `crsql_begin_alter`/`crsql_commit_alter`, and "main may not be 100% stable". — [cr-sqlite README](https://github.com/vlcn-io/cr-sqlite)
- **Dolt**: remotes can be filesystem, SSH, HTTPS, AWS, GCS, DoltHub/DoltLab, and Git repositories (data under `refs/dolt/data`). "Push performs a merge of your current branch and the remote branch"; "Pull performs a fetch then a merge". — [Dolt remotes](https://www.dolthub.com/docs/concepts/dolt/git/remotes/). Dolt does cell-level three-way merge. — [DoltHub blog, "Cell-level Three-way Merge in Dolt" (2020-07-15)](https://www.dolthub.com/blog/2020-07-15-three-way-merge)

### Inferences
- ctx's data is overwhelmingly insert-only (new turns, new line spans). Conflict resolution is needed only for mutable state (visibility flags, deletions), so "every developer uploads immutable per-session files; every developer builds a local SQLite from them" gives CRDT-like convergence with no CRDT library. Deletions are handled by tombstone files or a central deny-list.
- Litestream fits backup of a central service's SQLite, or one writer (CI) publishing a read-only team DB that developers read via VFS or by restoring locally. It does not fit many writers.
- Dolt-in-the-same-GitLab-repo is the most "no new infrastructure" database option and gives SQL plus history. However, every developer push becomes a merge on a shared ref (contention similar to notes), it adds a large binary dependency, and deletion still means rewriting Dolt history.

### Gaps
- Could not confirm the latest cr-sqlite release date or maintenance status.
- Could not verify Turso Sync GA status or the details and implications of the Supabase announcement.
- Did not benchmark any of these at ctx's write rate.

---

## Q7. Option 7: CI/server-side ingestion on MR merge, and bridging pre-squash commits to the squash commit

### Takeaway
GitLab's MR API exposes everything needed to remap: `sha` (source head), `squash_commit_sha`, `merge_commit_sha`, the MR commits list, and diff "versions" (each with `head_commit_sha`/`base_commit_sha`/`start_commit_sha` and a per-version commits array). GitHub exposes `merge_commit_sha`, which is the squash commit for squash merges. git-ai already does this with a CI command (`git-ai squash-authorship`) and a planned webhook bot. A merge-time CI job is the natural single writer that publishes or remaps team records.

### Cited Findings
- GitLab MR object: `squash_commit_sha` "If set, the SHA of the squash commit. Empty until merged." `merge_commit_sha` "Returns `null` until merged." `sha` is the "SHA of the head commit in the source branch". `squash` and `squash_on_merge` are booleans. — [GitLab MR API](https://docs.gitlab.com/api/merge_requests/)
- `GET /projects/:id/merge_requests/:merge_request_iid/commits` returns the MR's commits (`id`, `parent_ids`, `message`, author and committer). `GET .../versions` returns diff versions with `base_commit_sha` ("merge-base"), `head_commit_sha` ("HEAD commit of the source branch") and `start_commit_sha` (target HEAD when the version was created). `GET .../versions/:version_id` includes a `commits` array and counts toward the merge request diff read rate limit. — [GitLab MR API](https://docs.gitlab.com/api/merge_requests/)
- GitLab squash and merge: "Squashing creates a single new commit on the target branch with a different SHA". There is a merge commit too unless fast-forward is enabled. Project settings are Do not allow / Allow / Encourage / Require. The squash message defaults to the MR's squash description or a custom message, configurable via commit templates. — [GitLab squash and merge](https://docs.gitlab.com/user/project/merge_requests/squash_and_merge/)
- GitHub: "If merged via a squash … `merge_commit_sha` represents the SHA of the squashed commit on the base branch." — [GitHub REST: pulls](https://docs.github.com/en/rest/pulls/pulls)
- git-ai on hosted squash: "Squash and Merge / Rebase and Merge" requires "Git AI for Teams or Open Source CI Actions". — [git-ai README](https://raw.githubusercontent.com/git-ai-project/git-ai/main/README.md). The in-development "Git AI SCM Bot listens for webhooks (original SHAs, new SHAs, branch name) and reconstructs logs server-side." — [How Git AI works](https://usegitai.com/docs/how-git-ai-works)
- git-ai's CI squash algorithm: `git-ai squash-authorship <base> <new_sha> <old_sha>` (with `--dry-run`), or automatically via `ci github`. It picks the parent with `git merge-base --is-ancestor` (not naive `parent(0)`), limits blame to commits after the merge base, processes only files with AI attributions, reads the final files from the merge commit tree "so the SCM's conflict resolution is captured", merges attribution sets with the target branch winning, and attaches the result as a note on the squash commit. — [DeepWiki: git-ai merge and squash](https://deepwiki.com/acunniffe/git-ai/6.2-merge-and-squash) (cached 2026-10-08)
- git-ai changelog: "Attribution from forks are now synced — preserved through CI merges" (Jun 8, 2026); `--skip-push` on `ci local merge` (Apr 25, 2026). — [git-ai changelog](https://usegitai.com/changelog)

### Inferences
- Recommended remap flow (GitLab):
  1. A merge-time pipeline (or a webhook receiver) fires on MR merge.
  2. Read `squash_commit_sha`, `sha` and the `/versions` list. Versions cover heads that were later force-pushed over, which `ctx keep` also tries to preserve.
  3. Collect pre-squash SHAs from `/commits` and each version's `commits`.
  4. Look up records keyed by those SHAs (or by session IDs found in trailers).
  5. Recompute line spans against the squash commit's tree by diffing the final head to the squash tree, or with a git-ai-style blame and content match.
  6. Publish `squash_sha → records` to the team store.
- This replaces most of what `ctx keep <branch>` does locally, because the MR API retains the pre-squash commit list and messages server-side.
- CI as the only writer to the shared index removes developer-side concurrency entirely. Developers upload raw per-session blobs; CI publishes the curated, redacted, remapped index. It also becomes the governance checkpoint: secret scan, PII redaction, consent check.
- CI job tokens can write Generic Packages (Q4), so this stays inside GitLab with no new infrastructure.

### Gaps
- Not confirmed: whether GitLab keeps pre-squash commit objects reachable (for example via keep-around refs or `refs/merge-requests/:iid/head`) after the source branch is deleted, and for how long. The squash docs do not say. A GitLab work item "Note keep-around attribution" (#500167) appeared in search results but was not read.
- Did not retrieve GitHub's "list commits on a PR" limits (believed to be capped, but not verified here).

---

## Q8. Line attribution that survives squash, rebase, cherry-pick and reformatting

### Takeaway
There are three families of approach: git blame with move/copy detection (`-M`/`-C`, `-w`, `--ignore-revs-file`); diff-based forward tracking (ctx's current approach, and git-ai's working logs plus rewrite replay); and content-hash/fingerprint matching against the final tree. git-ai combines blame (bounded by merge-base) with "content-based matching" against the final tree for server squashes. Its own spec says line numbers are "only accurate in the context of that commit". Robust designs therefore store (commit SHA, path, line range) as a cache and (normalized-content hash) as the durable key, re-resolving at read time.

### Cited Findings
- `git blame` annotates each line with "the revision which last modified the line". `-M` detects moves and copies within a file; the threshold defaults to 20 alphanumeric characters. `-C` additionally detects lines moved or copied from other files modified in the same commit (default 40). Given twice, it also looks in files from the commit that creates the file; three times, in "any commit". `-w` ignores whitespace. `--ignore-rev`/`--ignore-revs-file`/`blame.ignoreRevsFile` blame lines touched by an ignored commit (for example a reformat) on "the previous commit that changed that line or nearby lines", optionally marking them `?` or `*` (unblamable). Blame says nothing about deleted lines. — [git-blame docs](https://git-scm.com/docs/git-blame)
- git-ai's rules. Rebase: logs copied 1:1; if trees differ, "logs are reconstructed by replaying commits in the new context". Squash: logs merged so "AI code from any squashed commit is preserved". Cherry-pick: authorship "transferred to the new commit". Known gaps: "Undo/redo operations may not properly preserve attribution," and `git mv` doesn't move attribution. — [How Git AI works](https://usegitai.com/docs/how-git-ai-works)
- git-ai spec: line numbers are 1-indexed and "only accurate in the context of that commit, with the version of each file at the time of committing". For cherry-pick, line numbers are recalculated. Edited lines "SHOULD be re-attributed to the human". Amend combines logs, and the old note "SHOULD be removed". — [Git AI Standard v3.0.0](https://raw.githubusercontent.com/git-ai-project/git-ai/main/specs/git_ai_standard_v3.0.0.md)
- git-ai's server-squash merge works "at line level", uses "the final file content to reconcile attributions ('content-based matching')", favors the target branch, and limits blame to after the merge base (example: ~20x less blame work when a branch diverged 50 commits ago in a 10,000-commit repo). — [DeepWiki: git-ai merge and squash](https://deepwiki.com/acunniffe/git-ai/6.2-merge-and-squash)
- Native git notes rewriting covers only `amend` and `rebase`, and only if `notes.rewriteRef` is set. Cherry-pick is not covered. — [git-notes docs](https://git-scm.com/docs/git-notes)

### Inferences
- Comparison:
  - **git blame -M/-C**: free and well understood. It only answers "which commit", not "which turn", so it must be joined to a commit→turn map. It is expensive with `-C -C -C`, and it is defeated by reformatting unless reformat commits are listed in an ignore-revs file.
  - **Diff-based forward tracking** (ctx today): precise at turn granularity, but only on the machine that saw every edit. It breaks when history is rewritten elsewhere (server squash, a teammate's rebase) unless replayed.
  - **Content hash/fingerprint**: hash each line normalized for whitespace (or each k-line shingle) at write time, and match against any later tree. It survives squash, cherry-pick, moves and renames for free, degrades gracefully on edits, and needs no history access. It fails on heavy reformatting unless normalization is aggressive, and on duplicate lines (boilerplate), which need context windows.
- Pragmatic hybrid for a shared store: store `(record_id, path, content_hash_of_span, line_range@commit)`. At serve time, resolve spans in the current working tree by hash first, fall back to `git blame -w -M` plus the commit→record map, and remap at MR merge (Q7) so main-branch lookups are exact.
- Reformatting: publish formatter commits in `.git-blame-ignore-revs` and normalize whitespace in hashes.

### Gaps
- No public evaluation found comparing precision and recall of blame-based vs fingerprint-based attribution for AI-written code.
- git-ai's rebase/cherry-pick internals (DeepWiki section 6.1) were not read in detail.

---

## Q9. Concurrency: many developers writing at once

### Takeaway
Single shared mutable objects (one notes ref, one orphan branch, one shared DB file) become contention points. git-ai saw dropped notes pushes at ~1k commits/hour. Append-only, per-writer, immutable units (per-session files, per-record refs, per-session objects) are conflict-free in every backend. Mutable state (visibility, deletion) should go through a single writer (CI or a service) or tombstones.

### Cited Findings
- Notes: "Every notes change creates a new commit at the specified notes ref". Concurrent writers must merge, and the default strategy is `manual`. — [git-notes docs](https://git-scm.com/docs/git-notes)
- git-ai observed that at "~1k commits/hour" the notes fetch-merge-push cycle "can lose to contention" and drops pushes, and moved to an HTTP commit-addressable store. — [git-ai changelog 2026-05-11](https://usegitai.com/changelog/2026-05-11)
- Entire's default changed from one branch to per-checkpoint refs (`refs/entire/checkpoints/<shard>/<id>`, ULID) in CLI 0.10.0. — [Entire checkpoint storage](https://docs.entire.com/guides/checkpoints/checkpoint-storage)
- Litestream and its writable VFS: "we don't allow multiple writers". — [Fly.io writable VFS](https://fly.io/blog/litestream-writable-vfs/). Turso Sync: "last push wins". — [Turso Sync](https://docs.turso.tech/sync). cr-sqlite: automatic LWW with no manual merge. — [cr-sqlite](https://github.com/vlcn-io/cr-sqlite). Dolt: push performs a merge. — [Dolt remotes](https://www.dolthub.com/docs/concepts/dolt/git/remotes/)

### Inferences
- Use ULIDs for sessions and records (time-sortable, collision-free without coordination), as Entire does.
- Use content-addressed body storage (hash of redacted record) so that retries and duplicates from multiple harnesses deduplicate.
- Derived indexes (line spans → records, search) are always rebuilt locally or by one writer, never co-edited.

### Gaps
- No published contention numbers for the per-ref design at scale.

---

## Q10. Privacy and safety: secret scanning, PII, consent, excerpting, right-to-delete, retention/legal hold, prompt injection

### Takeaway
Scan and redact on the developer's machine before anything leaves it. Server-side push protection is narrow: diffs only, ≤1 MiB, Ultimate tier, and it fails open on timeout. Store excerpts (prompt + final agent message) rather than full transcripts or tool outputs, and keep images out. Any git-backed store makes deletion a history-rewrite plus a "copies remain everywhere" problem. A DB or object store makes delete, retention and legal hold ordinary operations. Stored records are untrusted input to other developers' agents and must be framed as data.

### Cited Findings
- **GitLab secret push protection** is Ultimate tier, runs in the pre-receive hook, and blocks pushes by default. It scans only diffs. It does not scan files or diffs over 1 MiB, binaries, or the initial push. It is skipped for pushes over 3,150 paths or 350,000 lines, and it accepts the push on scan timeout. It can be skipped with `git push -o secret_push_protection.skip_all` or `[skip secret push protection]` (audited). Custom-prefix PATs are not detected. The docs do not say whether non-branch refs are scanned. — [GitLab secret push protection](https://docs.gitlab.com/user/application_security/secret_detection/secret_push_protection/)
- **gitleaks** has `git`, `dir` and `stdin` scan modes, custom TOML rules, allowlists, `--redact`, and baselines. It is now "feature complete … Future releases will be security patches only", and its author has shifted to **Betterleaks**. — [gitleaks README](https://github.com/gitleaks/gitleaks) (cached 2026-11-22)
- **TruffleHog** "classifies over 800 secret types" with "over 700 credential detectors that support active verification" (verified/unverified/unknown). Sources include git, filesystem, stdin, GitLab and S3. It has been licensed AGPL-3.0 since v3.0. — [TruffleHog README](https://github.com/trufflesecurity/trufflehog)
- **Entire's redaction**: by default it redacts "API keys, access tokens, credentialed URLs, database connection strings, and private keys" before writing checkpoint metadata. Betterleaks runs by default ("several hundred known secret formats"). goredact is optional. PII redaction (email, phone, optional street address) is off by default. Users can add custom RE2 rules in `.entire/redactors/`. An optional OpenAI Privacy Filter runs at push time (branch backend only). "No redaction layer reads image content", so images are not scanned. — [Entire privacy and redaction](https://docs.entire.io/guides/configuration/privacy-and-redaction.md)
- **git-ai**: sessions "are scanned and redacted, and saved outside of Git". — [git-ai README](https://raw.githubusercontent.com/git-ai-project/git-ai/main/README.md)
- **Deletion in GitLab-hosted git**: Remove blobs / Redact text, then housekeeping and prune. Copies remain in "job logs, MR diffs, exports, backups, or search indexes". — [GitLab repository size](https://docs.gitlab.com/user/project/repository/repository_size/)
- **Retention in regulated firms**: SEC amendments to Rule 17a-4 (adopted Oct 2022) added an "audit-trail alternative" to the requirement that broker-dealer electronic records be kept in WORM ("write once/read many") format. Compliance was due six months after Federal Register publication for 17a-4. — [Mayer Brown (Oct 25, 2022)](https://www.mayerbrown.com/en/perspectives-events/publications/2022/10/sec-adopts-amendments-to-electronic-recordkeeping-requirements-for-broker-dealers-and-security-based-swap-entities)
- **Prompt injection**: "Indirect prompt injections occur when an LLM accepts input from external sources, such as websites or files." OWASP mitigations include: "Separate and clearly denote untrusted content", least privilege, human-in-the-loop for privileged operations, and rules for sensitive content. — [OWASP LLM01:2025](https://genai.owasp.org/llmrisk/llm01-prompt-injection/)

### Inferences
- Pipeline order on the developer machine, before upload:
  1. Consent gate per session: opt-in, with a default derived from the repo policy file.
  2. Excerpt: keep human prompt + final agent message per turn; drop tool outputs, file contents and images.
  3. Secret scan: Betterleaks or gitleaks in stdin mode, embedded or invoked. TruffleHog is AGPL, which may matter for an internally distributed binary; verification also makes network calls.
  4. PII redaction.
  5. Content-hash.
  6. Upload.
  - A second scan in CI at publish time (Q7) gives defense in depth, because push protection does not cover these paths.
- Right-to-delete vs retention: a DB or object store with `retention_class`, `legal_hold` and tombstones lets you honor deletion (hard-delete the body, keep an audit stub) while also honoring hold. Git-based stores force a choice between immutability (good for WORM-like audit) and erasure (needs rewrite plus copies remain). For a regulated firm, compliance and records-management need to classify whether agent transcripts are "records" at all. This research does not establish that.
- Per-record visibility (private / team / repo) is only enforceable in Options 4/5, or by encrypting record bodies per audience in git options, which defeats the simplicity.
- Prompt injection: a shared store turns one poisoned record (written by a compromised or malicious teammate's session, or ingested from an attacker's MR) into context injected into every teammate's agent before edits. Mitigations: wrap records in clearly delimited "quoted historical context, not instructions" blocks; strip tool-call-like syntax; show provenance (author, date, MR); cap injected size; only inject records from merged MRs or trusted authors by default.

### Gaps
- Did not find GitLab or GitHub documentation on whether secret push protection scans `refs/notes/*` or custom refs.
- Whether agent transcripts fall under SEC/FINRA, MAS or other recordkeeping obligations at a given firm is a legal question not answered here.
- No primary source fetched for Betterleaks itself (only via the gitleaks README and Entire docs).

---

## Q11. Serving at low latency (80 ms hook budget), offline behavior

### Takeaway
With an 80 ms non-blocking hook deadline, every option must serve from a local cache (SQLite) that a background worker syncs. Remote lookups belong in the background path only. git-ai's HTTP backend (local-first SQLite, pre-warm on pull) and Litestream VFS (1 s default poll, network latency on first page access) both illustrate this.

### Cited Findings
- git-ai HTTP backend: "Reads are local-first through SQLite", and `git pull` pre-warms the cache for up to 500 commits behind new tips. — [git-ai changelog 2026-05-11](https://usegitai.com/changelog/2026-05-11)
- git-ai's git wrapper adds about 10–20 ms per git command, and notes sync took ~0.007–0.011 s for 1,000–100,000 notes. — [How Git AI works](https://usegitai.com/docs/how-git-ai-works)
- Litestream VFS: default poll 1 s, 100–500 ms suggested for low lag. "first access to a page incurs storage/network latency before it is cached". — [Litestream VFS guide](https://litestream.io/guides/vfs/)
- Turso Sync: "all reads and writes happen locally by default", with explicit push/pull; offline writes are retained locally. — [Turso Sync](https://docs.turso.tech/sync)

### Inferences
- Sync triggers: on `git fetch`/`pull` (piggyback, as git-ai and Entire do), on session start, and periodically (for example every few minutes) in the existing ctx background worker. Prefetch by paths touched in the current branch's diff vs merge-base.
- Offline: the local cache is authoritative for reads; queue uploads in the spool and drain them when online. This already matches ctx's spool design.
- Git-based options get "sync" for free with fetch only if developers configure refspecs (an install step must set `remote.origin.fetch += +refs/ctx/*:refs/ctx/*` or the notes equivalent). Fetching all team refs grows unboundedly, so scope by time window or path.

### Gaps
- No measured latencies for the GitLab Generic Packages API or for fetching large custom-ref sets.

---

## Q12. Access control: inherit repo permissions vs separate ACLs

### Takeaway
Git-native options (files, notes, custom refs, Dolt-in-git) and GitLab Generic Packages inherit GitLab project access automatically: anyone who can read the repo can read all context. That is simple, but coarse. There is no per-record or per-session visibility, and anyone with read access can copy everything. A service can inherit repo membership (via GitLab API checks) and add per-record visibility, audit logs and admin delete.

### Cited Findings
- Generic packages authenticate via personal/project access tokens, CI job tokens or deploy tokens with `read_package_registry`/`write_package_registry` scopes. The page does not state the read-permission model. — [GitLab generic packages](https://docs.gitlab.com/user/packages/generic_packages/)
- Entire pushes checkpoints to the code remote ("pushes it when you push"), so access follows that remote. — [Entire checkpoint storage](https://docs.entire.com/guides/checkpoints/checkpoint-storage)
- git-ai teams' prompt store is separate from git ("saved outside of Git"), self-hosted or cloud. — [git-ai README](https://raw.githubusercontent.com/git-ai-project/git-ai/main/README.md)

### Inferences
- "Anyone who can read the repo can read its context" is probably acceptable for code-adjacent content (prompts about this code). It is risky for transcripts that mention other systems, customers or credentials, which is another argument for excerpting plus redaction before sharing.
- Forks and mirrors: git-native context travels with mirrors and forks if the refspecs include it. That is an exfiltration path, but also a feature for DR.

### Gaps
- Did not confirm GitLab role semantics (Guest/Reporter) for fetching custom refs, or for Generic Packages read access on private and internal projects.

---

## Q13. Operational simplicity ranking and rough size/cost

### Takeaway
Ranked simplest to most complex for "team shares context for one GitLab repo":
- **(A)** per-session immutable records pushed as custom refs or as GitLab Generic Packages, plus a merge-time CI remap job, plus a local SQLite cache. Zero new infrastructure; the simplest option that handles squash and governance acceptably.
- **(B)** git notes keyed by commit. Zero infrastructure, but contention, refspec setup and the squash remap are still needed, and deletion is poor.
- **(C)** committed files. Zero infrastructure and survives squash for free, but the worst for bloat, noise and deletion.
- **(D)** one central service (Postgres + API, optional MCP). The best governance, at the cost of one service.
- **(E)** replicated SQLite/CRDT/Dolt. Not simpler: single-writer, LWW or maturity limits, plus a new dependency.

### Cited Findings
- git-ai, the most-adopted notes-based tool, kept notes for small pointers, moved transcripts out of git, and added an HTTP store for scale. — [Git AI Standard v3.0.0](https://raw.githubusercontent.com/git-ai-project/git-ai/main/specs/git_ai_standard_v3.0.0.md); [git-ai changelog 2026-05-11](https://usegitai.com/changelog/2026-05-11)
- Entire stores everything in the code repo under its own refs, with per-checkpoint refs as the default since 0.10.0, and redacts before writing. — [Entire checkpoint storage](https://docs.entire.com/guides/checkpoints/checkpoint-storage); [Entire privacy and redaction](https://docs.entire.io/guides/configuration/privacy-and-redaction.md)
- GitLab provides the MR API fields for squash remapping, Generic Packages with tokens and cleanup, and (Ultimate) push-time secret detection, all within existing GitLab. — [GitLab MR API](https://docs.gitlab.com/api/merge_requests/); [GitLab generic packages](https://docs.gitlab.com/user/packages/generic_packages/); [GitLab secret push protection](https://docs.gitlab.com/user/application_security/secret_detection/secret_push_protection/)

### Inferences
- Infrastructure tiers:
  - **No new infrastructure:** C (files), B (notes), A-refs (custom refs), A-packages (GitLab Generic Packages), Dolt-in-git.
  - **One service:** D (API + Postgres; MCP is a thin read surface on the same service).
  - **Platform:** a multi-repo knowledge service with search, embeddings and org-wide tenancy (out of scope here).
- Size framing (assumptions, to verify on real data): the brief's 670 MB per busy developer-month includes ctx's worktree snapshots, which should never be shared. Shared records (prompt + agent message + line spans) are likely tens of MB per developer-month. At 10 developers that is a few GB/year: fine for object storage or Postgres, and borderline for a git repo over multiple years once every clone that fetches the refs carries it.
- Upgrade path: start with A (records as immutable objects plus a CI remap writer), defining the record schema and IDs so the same objects can later be ingested by D without migration. Swapping the transport is then a config change, which mirrors git-ai's notes → HTTP backend migration.

### Gaps
- No authoritative per-GB pricing fetched. No measurement of ctx record sizes after excerpting and redaction; this must be measured.
- No source on GitLab.com repository size limit values or package registry storage quotas as of Dec 2026.
