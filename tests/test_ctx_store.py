"""Tests for the private ``experiments.ctx`` SQLite store (M1 spec sections 7 and 9)."""

from __future__ import annotations

import os
import sqlite3
import stat
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if not (REPO_ROOT / "experiments").is_dir():
    pytest.importorskip("experiments.ctx")

from experiments.ctx import store as store_mod  # noqa: E402
from experiments.ctx.store import (  # noqa: E402
    CONNECT_TIMEOUT_S,
    DB_FILENAME,
    SCHEMA_VERSION,
    Store,
    StoreError,
    StoreIntegrityError,
    StoreLockedError,
    StorePermissionError,
    StoreSchemaError,
    default_store_dir,
    open_store,
    storage_enabled,
)

posix_only = pytest.mark.skipif(
    os.name != "posix", reason="POSIX file modes and ownership do not apply on Windows"
)

TABLES = {"turn", "file", "record", "capability", "metric"}


def _open(root: Path) -> Store:
    store = open_store(root, opt_in=True)
    assert store is not None
    return store


def _insert_turn(conn: sqlite3.Connection, turn_id: str = "t1", state: str = "open") -> None:
    conn.execute(
        "INSERT INTO turn (id, harness, worktree, session, state, nonce, created_ms) "
        "VALUES (?, 'claude', 'wt-synthetic', 's1', ?, 'n1', 0)",
        (turn_id, state),
    )


def _count_turns(store: Store) -> int:
    conn = store.connect()
    try:
        return conn.execute("SELECT count(*) FROM turn").fetchone()[0]
    finally:
        conn.close()


# --- opt-in and private mode -------------------------------------------------


@pytest.mark.parametrize(
    ("opt_in", "private", "expected"),
    [
        (True, False, True),
        (True, True, False),
        (False, False, False),
        (None, False, False),
        ("1", False, False),
        (1, False, False),
        (True, None, False),
        (True, "0", False),
    ],
)
def test_storage_enabled_requires_explicit_bools(opt_in, private, expected) -> None:
    assert storage_enabled(opt_in=opt_in, private=private) is expected


@pytest.mark.parametrize(
    ("opt_in", "private"),
    [(False, False), (True, True), (None, False), ("1", False), (False, True)],
)
def test_disabled_store_creates_nothing(tmp_path: Path, opt_in, private) -> None:
    root = tmp_path / "state" / "ctx"
    assert open_store(root, opt_in=opt_in, private=private) is None
    assert list(tmp_path.iterdir()) == []


def test_opt_in_has_no_default(tmp_path: Path) -> None:
    with pytest.raises(TypeError):
        open_store(tmp_path / "ctx")  # type: ignore[call-arg]
    assert list(tmp_path.iterdir()) == []


def test_disabled_store_ignores_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(store_mod.ENV_OPT_IN, "1")
    assert open_store(tmp_path / "ctx", opt_in=False) is None
    assert list(tmp_path.iterdir()) == []


def test_root_inside_worktree_refused_without_artifacts(tmp_path: Path) -> None:
    worktree = tmp_path / "repo"
    worktree.mkdir()
    with pytest.raises(StorePermissionError):
        open_store(worktree / ".ctx", opt_in=True, worktree=worktree)
    assert list(worktree.iterdir()) == []


def test_root_outside_worktree_allowed(tmp_path: Path) -> None:
    worktree = tmp_path / "repo"
    worktree.mkdir()
    store = open_store(tmp_path / "state", opt_in=True, worktree=worktree)
    assert store is not None
    assert list(worktree.iterdir()) == []


def test_default_store_dir_is_per_user_state(monkeypatch: pytest.MonkeyPatch) -> None:
    path = default_store_dir()
    assert path.is_absolute()
    assert path.parts[-2:] == ("contextplate", "ctx")
    assert Path.cwd().resolve() not in path.resolve().parents


@pytest.mark.skipif(sys.platform in ("win32", "darwin"), reason="XDG applies to Linux/BSD only")
def test_default_store_dir_honours_xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    assert default_store_dir() == tmp_path / "contextplate" / "ctx"
    monkeypatch.setenv("XDG_STATE_HOME", "relative/path")
    assert default_store_dir() == Path.home() / ".local" / "state" / "contextplate" / "ctx"


# --- schema ------------------------------------------------------------------


def test_creates_schema_wal_and_version(tmp_path: Path) -> None:
    store = _open(tmp_path / "ctx")
    assert store.path == tmp_path / "ctx" / DB_FILENAME
    conn = store.connect()
    try:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert names >= TABLES
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        indexes = {r[1] for r in conn.execute("PRAGMA index_list('turn')")}
        assert "turn_active" in indexes
    finally:
        conn.close()
    assert store.schema_version() == SCHEMA_VERSION


def test_schema_creation_is_idempotent(tmp_path: Path) -> None:
    root = tmp_path / "ctx"
    first = _open(root)
    with first.transaction() as conn:
        _insert_turn(conn)
    second = _open(root)
    third = _open(root)
    assert second.path == third.path == first.path
    assert third.schema_version() == SCHEMA_VERSION
    assert _count_turns(third) == 1


def test_migrate_twice_is_noop(tmp_path: Path) -> None:
    store = _open(tmp_path / "ctx")
    conn = store.connect()
    try:
        assert store_mod.migrate(conn) == SCHEMA_VERSION
        assert store_mod.migrate(conn) == SCHEMA_VERSION
    finally:
        conn.close()


def test_recovers_uninitialized_database_file(tmp_path: Path) -> None:
    root = tmp_path / "ctx"
    root.mkdir(mode=0o700)
    if os.name == "posix":
        root.chmod(0o700)
    db = root / DB_FILENAME
    fd = os.open(db, os.O_WRONLY | os.O_CREAT, 0o600)
    os.close(fd)
    store = _open(root)
    assert store.schema_version() == SCHEMA_VERSION
    conn = store.connect()
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        conn.close()


def test_newer_schema_refused(tmp_path: Path) -> None:
    store = _open(tmp_path / "ctx")
    conn = store.connect()
    try:
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    finally:
        conn.close()
    with pytest.raises(StoreSchemaError):
        _open(tmp_path / "ctx")


def test_statement_splitter_rejects_incomplete_tail() -> None:
    assert store_mod._statements("-- c\nCREATE TABLE a (x);\n-- tail\n") == [
        "-- c\nCREATE TABLE a (x);"
    ]
    with pytest.raises(StoreSchemaError):
        store_mod._statements("CREATE TABLE a (x)")


# --- constraints and transactions ------------------------------------------------


def test_foreign_keys_on_every_connection(tmp_path: Path) -> None:
    store = _open(tmp_path / "ctx")
    for _ in range(2):
        conn = store.connect()
        try:
            assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        finally:
            conn.close()


def test_foreign_keys_enforced(tmp_path: Path) -> None:
    store = _open(tmp_path / "ctx")
    with pytest.raises(StoreIntegrityError), store.transaction() as conn:
        conn.execute(
            "INSERT INTO record (id, turn, kind, body, created_ms) "
            "VALUES ('r1', 'missing-turn', 'decision', '{}', 0)"
        )
    with pytest.raises(StoreIntegrityError), store.transaction() as conn:
        conn.execute("INSERT INTO file (turn, path) VALUES ('missing-turn', 'a.py')")


def test_state_check_and_single_active_turn(tmp_path: Path) -> None:
    store = _open(tmp_path / "ctx")
    with pytest.raises(StoreIntegrityError), store.transaction() as conn:
        _insert_turn(conn, "bad", state="pending")
    with store.transaction() as conn:
        _insert_turn(conn, "t1")
    with pytest.raises(StoreIntegrityError), store.transaction() as conn:
        _insert_turn(conn, "t2")  # same harness/worktree/session/agent while t1 is open
    with store.transaction() as conn:
        conn.execute("UPDATE turn SET state='closed' WHERE id='t1'")
        _insert_turn(conn, "t2")
    assert _count_turns(store) == 2


def test_rollback_on_python_error(tmp_path: Path) -> None:
    store = _open(tmp_path / "ctx")
    with pytest.raises(RuntimeError, match="synthetic"), store.transaction() as conn:
        _insert_turn(conn)
        raise RuntimeError("synthetic failure")
    assert _count_turns(store) == 0


def test_rollback_on_sqlite_error_keeps_earlier_writes_out(tmp_path: Path) -> None:
    store = _open(tmp_path / "ctx")
    with pytest.raises(StoreIntegrityError), store.transaction() as conn:
        _insert_turn(conn, "t1")
        _insert_turn(conn, "t1")  # duplicate primary key
    assert _count_turns(store) == 0


def test_commit_persists(tmp_path: Path) -> None:
    store = _open(tmp_path / "ctx")
    with store.transaction() as conn:
        _insert_turn(conn)
    assert _count_turns(store) == 1


def test_error_messages_omit_bound_values(tmp_path: Path) -> None:
    store = _open(tmp_path / "ctx")
    secret = "synthetic-rejected-text-should-not-leak"
    with pytest.raises(StoreIntegrityError) as info, store.transaction() as conn:
        conn.execute(
            "INSERT INTO record (id, turn, kind, body, created_ms) VALUES (?, 'x', 'bogus', ?, 0)",
            ("r1", secret),
        )
    assert secret not in str(info.value)


def test_locked_database_fails_fast(tmp_path: Path) -> None:
    store = _open(tmp_path / "ctx")
    holder = store.connect()
    try:
        holder.execute("BEGIN IMMEDIATE")
        _insert_turn(holder)
        started = time.monotonic()
        with pytest.raises(StoreLockedError), store.transaction():
            pytest.fail("transaction body must not run while locked")
        elapsed = time.monotonic() - started
        assert elapsed < 1.0
        # Opening the store again while a writer holds the lock still works (no DDL needed).
        assert _open(tmp_path / "ctx").schema_version() == SCHEMA_VERSION
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    assert CONNECT_TIMEOUT_S == 0.02


def test_locked_error_is_store_error() -> None:
    assert issubclass(StoreLockedError, StoreError)
    assert issubclass(StorePermissionError, StoreError)


# --- permissions (POSIX) -----------------------------------------------------------


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@posix_only
def test_directory_and_files_are_private(tmp_path: Path) -> None:
    root = tmp_path / "a" / "b" / "ctx"
    store = _open(root)
    with store.transaction() as conn:
        _insert_turn(conn)
    assert _mode(root) == 0o700
    assert _mode(tmp_path / "a") == 0o700
    assert _mode(store.path) == 0o600
    holder = store.connect()  # keep -wal/-shm alive for inspection
    try:
        holder.execute("SELECT 1 FROM turn").fetchall()
        for sidecar in root.iterdir():
            assert _mode(sidecar) & 0o077 == 0, sidecar.name
    finally:
        holder.close()


@posix_only
def test_umask_restored(tmp_path: Path) -> None:
    old = os.umask(0o022)
    try:
        _open(tmp_path / "ctx")
        assert os.umask(0o022) == 0o022
    finally:
        os.umask(old)


@posix_only
@pytest.mark.parametrize("mode", [0o750, 0o705, 0o770, 0o755])
def test_open_directory_refused(tmp_path: Path, mode: int) -> None:
    root = tmp_path / "ctx"
    root.mkdir()
    root.chmod(mode)
    with pytest.raises(StorePermissionError):
        open_store(root, opt_in=True)
    assert list(root.iterdir()) == []


@posix_only
def test_open_database_file_refused(tmp_path: Path) -> None:
    root = tmp_path / "ctx"
    _open(root)
    (root / DB_FILENAME).chmod(0o644)
    with pytest.raises(StorePermissionError):
        open_store(root, opt_in=True)


@posix_only
def test_foreign_owner_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "ctx"
    root.mkdir(mode=0o700)
    real = os.geteuid()
    monkeypatch.setattr(store_mod.os, "geteuid", lambda: real + 1)
    with pytest.raises(StorePermissionError, match="owned"):
        open_store(root, opt_in=True)


@posix_only
def test_symlinked_database_refused(tmp_path: Path) -> None:
    root = tmp_path / "ctx"
    root.mkdir(mode=0o700)
    target = tmp_path / "elsewhere.sqlite3"
    target.write_bytes(b"")
    target.chmod(0o600)
    (root / DB_FILENAME).symlink_to(target)
    with pytest.raises(StorePermissionError, match="symlink"):
        open_store(root, opt_in=True)


@posix_only
def test_symlinked_directory_refused(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    link = tmp_path / "ctx"
    link.symlink_to(real, target_is_directory=True)
    with pytest.raises(StorePermissionError, match="symlink"):
        open_store(link, opt_in=True)
