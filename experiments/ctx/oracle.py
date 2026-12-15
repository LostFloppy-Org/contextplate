"""Independent change oracle for T7a missed-edit counting (M1 spec sections 8 and 12).

Hook telemetry cannot reveal the edits it never saw. This oracle answers the
question from the outside: snapshot a worktree before a run, snapshot it again
after the harness exits, and report which normalized lines changed per file.

Independence
    The oracle reads only the worktree files and ``git`` metadata (``HEAD`` and
    ``git ls-files``). It never opens hook payloads, the ``ctx`` database or any
    ``ctx`` state, so a hook bug cannot hide itself from the comparison. Commits
    made during the run do not matter: the comparison is worktree to worktree,
    and ``head_moved`` is reported so callers can mark files ``uncertain``.

Normalization (spec sections 3 and 8)
    Split on ``\\n``, strip CR and trailing whitespace, drop blank lines, keep
    indentation. Lines are diffed with ``difflib.SequenceMatcher(autojunk=False)``.
    Whitespace-only edits and edit-then-revert therefore produce no changes.

Eligibility
    Candidate paths come from ``git ls-files --cached --others --exclude-standard``.
    Ignored files, symlinks, non-regular files, binaries (NUL byte or invalid
    UTF-8), unreadable files and files above 1 MiB are skipped and counted per
    :class:`SkipReason`. A path skipped on either side is excluded from the diff.

Renames
    A deleted path and an added path whose normalized lines have a
    ``SequenceMatcher`` ratio of at least :data:`RENAME_THRESHOLD` are paired
    as ``RENAMED`` and diffed against each other. A pure rename has no changed
    lines but is still listed.

API for the T7a runner (#39)::

    before = snapshot_tree(repo.root, env=repo.env)
    ...  # run the harness, wait for it to exit
    after = snapshot_tree(repo.root, env=repo.env)
    report = compare(before, after)
    report.added_lines()              # {path: frozenset of 1-based line numbers}
    report.missed_count(observed)     # observed: {path: line numbers hooks recorded}

Line numbers are 1-based positions in the raw file (before blank lines are
dropped): added lines refer to the ``after`` file, removed lines to ``before``.
"""

from __future__ import annotations

import stat
import tempfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from enum import StrEnum
from pathlib import Path

from experiments.ctx.fixture_repo import GitError, hermetic_env, run_git

MAX_FILE_BYTES = 1024 * 1024
RENAME_THRESHOLD = 0.5


class SkipReason(StrEnum):
    """Why a candidate path was excluded from line comparison."""

    IGNORED = "ignored"
    SYMLINK = "symlink"
    NOT_REGULAR = "not_regular"
    TOO_LARGE = "too_large"
    BINARY = "binary"
    UNREADABLE = "unreadable"


class ChangeStatus(StrEnum):
    """How a file changed between two snapshots."""

    ADDED = "added"
    DELETED = "deleted"
    MODIFIED = "modified"
    RENAMED = "renamed"


@dataclass(frozen=True, slots=True)
class Line:
    """A normalized, non-blank line and its 1-based position in the raw file."""

    number: int
    text: str


@dataclass(frozen=True, slots=True)
class TreeSnapshot:
    """Normalized content of every eligible file in a worktree at one moment."""

    root: Path
    head: str | None
    files: Mapping[str, tuple[Line, ...]]
    skipped: Mapping[str, SkipReason] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class FileChange:
    """Changed normalized lines for one path."""

    path: str
    status: ChangeStatus
    added: tuple[Line, ...] = ()
    removed: tuple[Line, ...] = ()
    old_path: str | None = None


@dataclass(frozen=True, slots=True)
class OracleReport:
    """Result of comparing two snapshots of the same worktree."""

    before_head: str | None
    after_head: str | None
    files: tuple[FileChange, ...]
    skipped: Mapping[str, SkipReason] = field(default_factory=dict)

    @property
    def head_moved(self) -> bool:
        """True when ``HEAD`` changed during the run (commit, reset, checkout)."""
        return self.before_head != self.after_head

    @property
    def skip_counts(self) -> dict[SkipReason, int]:
        """Number of skipped paths per reason (each path counted once)."""
        counts: dict[SkipReason, int] = {}
        for reason in self.skipped.values():
            counts[reason] = counts.get(reason, 0) + 1
        return counts

    @property
    def added_line_count(self) -> int:
        """Total added normalized lines across files."""
        return sum(len(c.added) for c in self.files)

    @property
    def removed_line_count(self) -> int:
        """Total removed normalized lines across files."""
        return sum(len(c.removed) for c in self.files)

    @property
    def changed_line_count(self) -> int:
        """Added plus removed normalized lines."""
        return self.added_line_count + self.removed_line_count

    def by_path(self) -> dict[str, FileChange]:
        """Index changes by their (new) path."""
        return {c.path: c for c in self.files}

    def added_lines(self) -> dict[str, frozenset[int]]:
        """Expected added line numbers (in the ``after`` file) per path."""
        return {c.path: frozenset(ln.number for ln in c.added) for c in self.files if c.added}

    def removed_lines(self) -> dict[str, frozenset[int]]:
        """Expected removed line numbers (in the ``before`` file) per old path."""
        return {
            (c.old_path or c.path): frozenset(ln.number for ln in c.removed)
            for c in self.files
            if c.removed
        }

    def missed_lines(self, observed: Mapping[str, Iterable[int]]) -> dict[str, tuple[int, ...]]:
        """Expected added lines that ``observed`` does not cover, per path.

        ``observed`` maps a path to the 1-based ``after`` line numbers the
        system under test recorded. The oracle does not care where they came
        from; the caller supplies them.
        """
        missed: dict[str, tuple[int, ...]] = {}
        for path, expected in self.added_lines().items():
            seen = set(observed.get(path, ()))
            gap = tuple(sorted(n for n in expected if n not in seen))
            if gap:
                missed[path] = gap
        return missed

    def missed_count(self, observed: Mapping[str, Iterable[int]]) -> int:
        """Number of expected added lines that ``observed`` misses."""
        return sum(len(v) for v in self.missed_lines(observed).values())


def normalize_lines(text: str) -> tuple[Line, ...]:
    """Normalize text per spec section 3: strip CR and trailing space, drop blanks."""
    out: list[Line] = []
    for number, raw in enumerate(text.split("\n"), start=1):
        line = raw.rstrip()
        if line:
            out.append(Line(number, line))
    return tuple(out)


def _ls_files(root: Path, env: Mapping[str, str], *extra: str) -> list[str]:
    out = run_git(["ls-files", "-z", "--exclude-standard", *extra], root, env)
    return [p for p in out.split("\0") if p]


def _read_head(root: Path, env: Mapping[str, str]) -> str | None:
    try:
        return run_git(["rev-parse", "--verify", "-q", "HEAD"], root, env).strip() or None
    except GitError:
        return None


def _classify(path: Path) -> tuple[tuple[Line, ...] | None, SkipReason | None]:
    """Return normalized lines, a skip reason, or ``(None, None)`` if absent."""
    try:
        st = path.lstat()
    except FileNotFoundError:
        return None, None
    except OSError:
        return None, SkipReason.UNREADABLE
    if stat.S_ISLNK(st.st_mode):
        return None, SkipReason.SYMLINK
    if not stat.S_ISREG(st.st_mode):
        return None, SkipReason.NOT_REGULAR
    if st.st_size > MAX_FILE_BYTES:
        return None, SkipReason.TOO_LARGE
    try:
        data = path.read_bytes()
    except OSError:
        return None, SkipReason.UNREADABLE
    if b"\0" in data:
        return None, SkipReason.BINARY
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None, SkipReason.BINARY
    return normalize_lines(text), None


def snapshot_tree(worktree: Path, env: Mapping[str, str] | None = None) -> TreeSnapshot:
    """Snapshot every eligible file in ``worktree`` (must be the worktree root).

    ``env`` is passed to ``git``. When omitted, a throwaway
    :func:`~experiments.ctx.fixture_repo.hermetic_env` is used, so the ignore
    set never depends on the machine's user or system git config. Pass the
    fixture's env to reuse its config directory. Either way ``run_git`` pins
    ``core.excludesFile`` and ``core.attributesFile`` to empty.
    Raises :class:`ValueError` if ``worktree`` is not a worktree root.
    """
    root = Path(worktree)
    if env is None:
        with tempfile.TemporaryDirectory(prefix="ctx-oracle-") as tmp:
            return _snapshot(root, hermetic_env(Path(tmp)))
    return _snapshot(root, dict(env))


def _snapshot(root: Path, git_env: Mapping[str, str]) -> TreeSnapshot:
    if run_git(["rev-parse", "--show-cdup"], root, git_env).strip():
        raise ValueError(f"not a worktree root: {root}")
    files: dict[str, tuple[Line, ...]] = {}
    skipped: dict[str, SkipReason] = {}
    for rel in _ls_files(root, git_env, "--others", "--ignored"):
        skipped[rel] = SkipReason.IGNORED
    for rel in dict.fromkeys(_ls_files(root, git_env, "--cached", "--others")):
        lines, reason = _classify(root.joinpath(*rel.split("/")))
        if reason is not None:
            skipped[rel] = reason
        elif lines is not None:
            files[rel] = lines
    return TreeSnapshot(root=root, head=_read_head(root, git_env), files=files, skipped=skipped)


def _diff(old: tuple[Line, ...], new: tuple[Line, ...]) -> tuple[tuple[Line, ...], ...]:
    matcher = SequenceMatcher(None, [x.text for x in old], [x.text for x in new], autojunk=False)
    added: list[Line] = []
    removed: list[Line] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "delete"):
            removed.extend(old[i1:i2])
        if tag in ("replace", "insert"):
            added.extend(new[j1:j2])
    return tuple(added), tuple(removed)


def _similarity(a: tuple[Line, ...], b: tuple[Line, ...]) -> float:
    return SequenceMatcher(None, [x.text for x in a], [x.text for x in b], autojunk=False).ratio()


def compare(before: TreeSnapshot, after: TreeSnapshot) -> OracleReport:
    """Report normalized line changes from ``before`` to ``after``."""
    skipped = {**before.skipped, **after.skipped}
    paths = (set(before.files) | set(after.files)) - set(skipped)
    changes: dict[str, FileChange] = {}
    deleted: list[str] = []
    created: list[str] = []
    for path in sorted(paths):
        old = before.files.get(path)
        new = after.files.get(path)
        if old is None:
            created.append(path)
        elif new is None:
            deleted.append(path)
        else:
            added, removed = _diff(old, new)
            if added or removed:
                changes[path] = FileChange(path, ChangeStatus.MODIFIED, added, removed)

    candidates = sorted(
        ((_similarity(before.files[d], after.files[c]), d, c) for d in deleted for c in created),
        key=lambda t: (-t[0], t[1], t[2]),
    )
    paired_old: set[str] = set()
    paired_new: set[str] = set()
    for ratio, old_path, new_path in candidates:
        if ratio < RENAME_THRESHOLD:
            break
        if old_path in paired_old or new_path in paired_new:
            continue
        paired_old.add(old_path)
        paired_new.add(new_path)
        added, removed = _diff(before.files[old_path], after.files[new_path])
        changes[new_path] = FileChange(
            new_path, ChangeStatus.RENAMED, added, removed, old_path=old_path
        )
    for path in created:
        if path not in paired_new:
            changes[path] = FileChange(path, ChangeStatus.ADDED, added=after.files[path])
    for path in deleted:
        if path not in paired_old:
            changes[path] = FileChange(path, ChangeStatus.DELETED, removed=before.files[path])

    return OracleReport(
        before_head=before.head,
        after_head=after.head,
        files=tuple(changes[p] for p in sorted(changes)),
        skipped=dict(sorted(skipped.items())),
    )


__all__ = [
    "MAX_FILE_BYTES",
    "RENAME_THRESHOLD",
    "ChangeStatus",
    "FileChange",
    "Line",
    "OracleReport",
    "SkipReason",
    "TreeSnapshot",
    "compare",
    "normalize_lines",
    "snapshot_tree",
]
