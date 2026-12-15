"""Private SQLite store for ``experiments.ctx`` (M1 spec sections 7 and 9).

Guarantees:

- **Opt-in or nothing.** :func:`open_store` creates no directory and no file unless the
  caller passes ``opt_in=True`` and ``private=False``. Missing, private or ambiguous
  opt-in (anything other than the literal ``True``) returns ``None`` so hooks fail open.
  The launcher decides; this module never reads the environment. Proposed launcher
  variables are :data:`ENV_OPT_IN` and :data:`ENV_PRIVATE`.
- **Private on disk.** The store directory is ``0700`` and the database ``0600``, both
  created under a ``077`` umask so no wider window exists. An existing directory or
  database that is group/world accessible, a symlink, or owned by another user is
  refused rather than repaired. Permission checks run on POSIX only.
- **Outside the worktree.** The default root is the per-user state directory
  (:func:`default_store_dir`). Pass ``worktree`` to refuse a root inside it.
- **Fail fast on locks.** Every connection uses ``timeout=0.02`` and
  ``PRAGMA foreign_keys=ON``. Writes go through ``BEGIN IMMEDIATE`` and roll back on
  error. Lock contention raises :class:`StoreLockedError`. No ``SIGALRM``: it does not
  interrupt a locked SQLite call (spec section 9).
- **Versioned schema.** ``PRAGMA user_version`` holds the schema version. WAL is enabled
  once, when the database file is created.

Rejected record text never enters any table, log or error message. Error messages
here carry SQLite error names only, never bound values.
"""

from __future__ import annotations

import os
import sqlite3
import stat
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 1
"""Current schema version, stored in ``PRAGMA user_version``."""

CONNECT_TIMEOUT_S = 0.02
"""SQLite busy timeout for every connection (spec section 9)."""

DB_FILENAME = "ctx.sqlite3"

ENV_OPT_IN = "CTX_EXPERIMENT_OPT_IN"
"""Proposed launcher variable for the experiment opt-in. Not read by this module."""

ENV_PRIVATE = "CTX_PRIVATE"
"""Proposed launcher variable for private mode. Not read by this module."""

_SCHEMA_PATH = Path(__file__).with_name("schema.sql")
_POSIX = os.name == "posix"


class StoreError(Exception):
    """Base error for the private ctx store."""


class StoreLockedError(StoreError):
    """The database was busy or locked past the connection timeout."""


class StorePermissionError(StoreError):
    """The store location is unsafe: wrong owner, too-wide mode, symlink or in-worktree."""


class StoreSchemaError(StoreError):
    """The database schema is newer than this code or a migration failed."""


class StoreIntegrityError(StoreError):
    """A constraint (foreign key, check, unique, not null) was violated."""


def _load_v1() -> str:
    return _SCHEMA_PATH.read_text(encoding="utf-8")


# version -> loader of the SQL that upgrades from version - 1. Append, never edit.
_MIGRATIONS: dict[int, Callable[[], str]] = {1: _load_v1}


def storage_enabled(*, opt_in: object, private: object = False) -> bool:
    """Return True only for an explicit ``opt_in=True`` with ``private=False``.

    Anything else, including truthy strings such as ``"1"``, counts as missing or
    ambiguous and disables storage.
    """
    return opt_in is True and private is False


def default_store_dir() -> Path:
    """Return the default per-user store root, outside any worktree.

    Windows: ``%LOCALAPPDATA%``. macOS: ``~/Library/Application Support``. Other
    POSIX: ``$XDG_STATE_HOME`` or ``~/.local/state``. Each gets ``contextplate/ctx``.
    """
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        xdg = os.environ.get("XDG_STATE_HOME")
        base = Path(xdg) if xdg and os.path.isabs(xdg) else Path.home() / ".local" / "state"
    return base / "contextplate" / "ctx"


def _classify(exc: sqlite3.Error, action: str) -> StoreError:
    """Map a SQLite error to a typed store error without echoing bound values."""
    code = getattr(exc, "sqlite_errorcode", None)
    name = getattr(exc, "sqlite_errorname", None) or type(exc).__name__
    if code is not None and code & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return StoreLockedError(f"ctx store busy during {action} ({name})")
    if isinstance(exc, sqlite3.IntegrityError):
        return StoreIntegrityError(f"ctx store constraint failed during {action} ({name})")
    return StoreError(f"ctx store error during {action} ({name})")


def _check_private(path: Path, *, is_dir: bool) -> None:
    """Refuse a path that is a symlink, the wrong type, foreign-owned or too open."""
    try:
        st = path.lstat()
    except OSError as exc:
        raise StorePermissionError(f"cannot stat ctx store path ({exc.strerror})") from exc
    if stat.S_ISLNK(st.st_mode):
        raise StorePermissionError("ctx store path is a symlink")
    if is_dir != stat.S_ISDIR(st.st_mode) or (not is_dir and not stat.S_ISREG(st.st_mode)):
        raise StorePermissionError("ctx store path has the wrong file type")
    if not _POSIX:
        return
    if st.st_uid != os.geteuid():
        raise StorePermissionError("ctx store path is not owned by the current user")
    if st.st_mode & 0o077:
        raise StorePermissionError(
            f"ctx store path is group/world accessible (mode {stat.S_IMODE(st.st_mode):o})"
        )


@contextmanager
def _restrictive_umask() -> Iterator[None]:
    """Temporarily set umask 077. Process-wide: do not open stores from many threads."""
    if not _POSIX:
        yield
        return
    old = os.umask(0o077)
    try:
        yield
    finally:
        os.umask(old)


def connect(path: Path) -> sqlite3.Connection:
    """Open a configured connection: 20 ms timeout, autocommit, foreign keys on."""
    try:
        conn = sqlite3.connect(os.fspath(path), timeout=CONNECT_TIMEOUT_S, isolation_level=None)
    except sqlite3.Error as exc:
        raise _classify(exc, "connect") from exc
    try:
        conn.execute("PRAGMA foreign_keys=ON")
    except sqlite3.Error as exc:
        conn.close()
        raise _classify(exc, "connect") from exc
    return conn


@contextmanager
def immediate(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Run the block in a ``BEGIN IMMEDIATE`` transaction; commit, or roll back on error.

    SQLite errors raised by the block are re-raised as :class:`StoreError` subclasses.
    Other exceptions propagate unchanged after the rollback.
    """
    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.Error as exc:
        raise _classify(exc, "begin") from exc
    try:
        yield conn
    except BaseException as exc:
        if conn.in_transaction:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error as rollback_exc:
                raise _classify(rollback_exc, "rollback") from exc
        if isinstance(exc, sqlite3.Error):
            raise _classify(exc, "transaction") from exc
        raise
    try:
        conn.execute("COMMIT")
    except sqlite3.Error as exc:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise _classify(exc, "commit") from exc


def _statements(script: str) -> list[str]:
    """Split a SQL script into complete statements, dropping comment-only tails."""
    out: list[str] = []
    buf = ""
    for line in script.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            out.append(buf.strip())
            buf = ""
    leftover = [ln for ln in buf.splitlines() if ln.strip() and not ln.strip().startswith("--")]
    if leftover:
        raise StoreSchemaError("schema script ends with an incomplete statement")
    return out


def _user_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def migrate(conn: sqlite3.Connection) -> int:
    """Bring the schema up to :data:`SCHEMA_VERSION` and return the resulting version.

    Each step runs in its own ``BEGIN IMMEDIATE`` transaction and re-reads the version
    inside it, so concurrent first runs apply each migration once. Idempotent.
    """
    try:
        current = _user_version(conn)
    except sqlite3.Error as exc:
        raise _classify(exc, "schema read") from exc
    if current > SCHEMA_VERSION:
        raise StoreSchemaError(
            f"ctx store schema version {current} is newer than supported {SCHEMA_VERSION}"
        )
    for version in range(current + 1, SCHEMA_VERSION + 1):
        statements = _statements(_MIGRATIONS[version]())
        with immediate(conn):
            if _user_version(conn) >= version:
                continue
            for statement in statements:
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {int(version)}")
    try:
        return _user_version(conn)
    except sqlite3.Error as exc:
        raise _classify(exc, "schema read") from exc


class Store:
    """Handle to an initialized private store. Open with :func:`open_store`."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def connect(self) -> sqlite3.Connection:
        """Open a new configured connection to this store."""
        return connect(self.path)

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Open a connection, run the block under ``BEGIN IMMEDIATE``, then close it."""
        conn = self.connect()
        try:
            with immediate(conn):
                yield conn
        finally:
            conn.close()

    def schema_version(self) -> int:
        """Return the stored ``PRAGMA user_version``."""
        conn = self.connect()
        try:
            return _user_version(conn)
        except sqlite3.Error as exc:
            raise _classify(exc, "schema read") from exc
        finally:
            conn.close()


def _refuse_inside(root: Path, worktree: Path | None) -> None:
    if worktree is None:
        return
    resolved = root.resolve()
    tree = worktree.resolve()
    if resolved == tree or tree in resolved.parents:
        raise StorePermissionError("ctx store root must be outside the worktree")


def open_store(
    root: Path | None = None,
    *,
    opt_in: object,
    private: object = False,
    worktree: Path | None = None,
) -> Store | None:
    """Create or open the private store under ``root``; return ``None`` when disabled.

    ``opt_in`` has no default on purpose: callers must pass the launcher's decision.
    When :func:`storage_enabled` is false nothing is created and nothing is touched.
    """
    if not storage_enabled(opt_in=opt_in, private=private):
        return None
    root = Path(root) if root is not None else default_store_dir()
    _refuse_inside(root, worktree)
    db_path = root / DB_FILENAME

    with _restrictive_umask():
        try:
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as exc:
            raise StorePermissionError(f"cannot create ctx store ({exc.strerror})") from exc
        _check_private(root, is_dir=True)

        created = False
        try:
            fd = os.open(db_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        except OSError as exc:
            raise StorePermissionError(f"cannot create ctx database ({exc.strerror})") from exc
        else:
            os.close(fd)
            created = True
        _check_private(db_path, is_dir=False)

        # Keep the umask while SQLite may create -wal and -shm files.
        conn = connect(db_path)
        try:
            # WAL once, at initialization. user_version 0 also covers a crash between
            # creating the file and finishing the first migration.
            try:
                needs_wal = created or _user_version(conn) == 0
                mode = conn.execute("PRAGMA journal_mode=WAL").fetchone()[0] if needs_wal else "wal"
            except sqlite3.Error as exc:
                raise _classify(exc, "enable WAL") from exc
            if str(mode).lower() != "wal":
                raise StoreError("ctx store could not enable WAL")
            migrate(conn)
        finally:
            conn.close()
    return Store(db_path)


__all__ = [
    "CONNECT_TIMEOUT_S",
    "DB_FILENAME",
    "ENV_OPT_IN",
    "ENV_PRIVATE",
    "SCHEMA_VERSION",
    "Store",
    "StoreError",
    "StoreIntegrityError",
    "StoreLockedError",
    "StorePermissionError",
    "StoreSchemaError",
    "connect",
    "default_store_dir",
    "immediate",
    "migrate",
    "open_store",
    "storage_enabled",
]
