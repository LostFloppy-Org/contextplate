-- Private ctx store, schema version 1 (M1 spec section 9).
-- Table and column names are a contract for later issues; change them only
-- through a new migration in store.py and a bump of SCHEMA_VERSION.
-- Rejected record text never enters any table.
-- Statements are idempotent so a crashed or concurrent first run is harmless.

CREATE TABLE IF NOT EXISTS turn (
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
CREATE UNIQUE INDEX IF NOT EXISTS turn_active ON turn (harness, worktree, session, agent)
  WHERE state IN ('open','blocked');

CREATE TABLE IF NOT EXISTS file (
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

CREATE TABLE IF NOT EXISTS record (
  id TEXT PRIMARY KEY,                  -- ULID
  turn TEXT NOT NULL REFERENCES turn(id),
  kind TEXT NOT NULL CHECK (kind IN ('constraint','decision','mechanical')),
  body TEXT NOT NULL,                   -- validated JSON, stored unchanged
  created_ms INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS capability (
  hash TEXT PRIMARY KEY,
  turn TEXT NOT NULL REFERENCES turn(id),
  tool_use TEXT NOT NULL, payload_hash TEXT NOT NULL,
  expires_ms INTEGER NOT NULL, used INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS metric (
  id INTEGER PRIMARY KEY, harness TEXT NOT NULL, event TEXT NOT NULL,
  turn TEXT, outcome TEXT NOT NULL, code TEXT, body_ms REAL, at_ms INTEGER NOT NULL
);
