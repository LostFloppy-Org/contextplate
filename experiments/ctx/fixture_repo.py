"""Disposable, hermetic Git repositories for ``experiments.ctx`` tests and T7a runs.

The M1 spec (section 8) needs synthetic worktrees in known states so the change
tracker and the independent oracle (``experiments.ctx.oracle``) can be compared.
This module builds them with the ``git`` CLI only.

Hermeticity
    Every command runs with :func:`hermetic_env`: inherited ``GIT_*`` variables
    that redirect the repository, config or templates are dropped,
    ``GIT_CONFIG_GLOBAL`` points at an empty file inside the fixture base
    directory, ``GIT_CONFIG_NOSYSTEM=1`` disables the system config, and author,
    committer and dates are fixed. ``GIT_CONFIG_GLOBAL`` alone does not stop git
    reading its *default* ``core.excludesFile`` and ``core.attributesFile``
    (``$XDG_CONFIG_HOME/git/ignore`` or ``~/.config/git/ignore``, and
    ``.../git/attributes``), so :func:`run_git` also passes
    ``-c core.excludesFile= -c core.attributesFile=`` on every call, and
    ``git init`` gets ``--template=`` so no template hooks are copied. Commits
    are therefore reproducible, and no user config, ignore file, attributes
    file, template, hook or signing key can leak in.

API
    ``create_fixture_repo(base, state, files=None) -> FixtureRepo``
        Build a repository under ``base`` in one of the :class:`FixtureState`
        states. ``FixtureRepo.root`` is the worktree to run against; for
        ``LINKED_WORKTREE`` it is the linked worktree and ``main_root`` is the
        primary checkout.

    ``FixtureRepo`` helpers simulate what an agent or a shell does during a
    run: ``write``, ``append``, ``delete``, ``rename``, ``commit``, ``git``.
    They touch only the worktree and never record anything, so the oracle
    sees them exactly as it would see a missed shell write.

All content is synthetic. Nothing here launches an agent harness.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

AUTHOR_NAME = "ctx fixture"
AUTHOR_EMAIL = "fixture@example.invalid"
FIXED_DATE = "2026-01-01T00:00:00+00:00"

# Inherited variables that would redirect git to another repository or config.
_LEAKY_GIT_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_NAMESPACE",
    "GIT_CEILING_DIRECTORIES",
    "GIT_CONFIG",
    "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT",
    "GIT_TEMPLATE_DIR",
    "GIT_EXEC_PATH",
)

# Pinned per-command settings so platform defaults do not change content or output.
_GIT_FLAGS = (
    "-c",
    "init.defaultBranch=master",
    "-c",
    "core.autocrlf=false",
    "-c",
    "core.safecrlf=false",
    "-c",
    "core.quotepath=false",
    "-c",
    "commit.gpgsign=false",
    "-c",
    "tag.gpgsign=false",
    # Empty values override git's XDG defaults, which GIT_CONFIG_GLOBAL does not cover.
    "-c",
    "core.excludesFile=",
    "-c",
    "core.attributesFile=",
)

DEFAULT_FILES: Mapping[str, str] = {
    "README.md": "# Fixture\n\nSynthetic repository for ctx tests.\n",
    "src/app.py": (
        "def greet(name):\n"
        "    message = f'hello {name}'\n"
        "    return message\n"
        "\n"
        "\n"
        "def farewell(name):\n"
        "    return f'bye {name}'\n"
    ),
    "src/config.yaml": "service:\n  name: fixture\n  replicas: 1\n",
    "docs/notes.txt": "alpha\nbeta\ngamma\n",
    ".gitignore": "*.log\nbuild/\n",
}


class FixtureState(StrEnum):
    """Starting state of a fixture worktree."""

    CLEAN = "clean"
    DIRTY = "dirty"
    UNTRACKED = "untracked"
    LINKED_WORKTREE = "linked_worktree"


class GitError(RuntimeError):
    """A git command failed. The message carries the command and stderr."""


def hermetic_env(config_dir: Path, base: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return an environment that isolates git from user, system and caller config.

    ``config_dir`` receives an empty ``gitconfig`` used as ``GIT_CONFIG_GLOBAL``.
    """
    config_dir.mkdir(parents=True, exist_ok=True)
    global_cfg = config_dir / "gitconfig"
    if not global_cfg.exists():
        global_cfg.write_text("", encoding="utf-8")
    source = dict(os.environ if base is None else base)
    env = {k: v for k, v in source.items() if k not in _LEAKY_GIT_VARS}
    env.update(
        {
            "GIT_CONFIG_GLOBAL": str(global_cfg),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": AUTHOR_NAME,
            "GIT_AUTHOR_EMAIL": AUTHOR_EMAIL,
            "GIT_AUTHOR_DATE": FIXED_DATE,
            "GIT_COMMITTER_NAME": AUTHOR_NAME,
            "GIT_COMMITTER_EMAIL": AUTHOR_EMAIL,
            "GIT_COMMITTER_DATE": FIXED_DATE,
            "GIT_TERMINAL_PROMPT": "0",
            "LC_ALL": "C",
        }
    )
    return env


def run_git(args: Sequence[str], cwd: Path, env: Mapping[str, str]) -> str:
    """Run ``git`` with pinned flags and return stdout as text.

    Raises :class:`GitError` with stderr on a non-zero exit.
    """
    cmd = ["git", *_GIT_FLAGS, *args]
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        env=dict(env),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="surrogateescape",
        check=False,
    )
    if proc.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed ({proc.returncode}): {proc.stderr.strip()}")
    return proc.stdout


@dataclass(slots=True)
class FixtureRepo:
    """A disposable worktree plus the environment used to drive it."""

    root: Path
    env: dict[str, str]
    state: FixtureState
    main_root: Path | None = None
    initial_head: str = ""
    notes: dict[str, str] = field(default_factory=dict)

    def git(self, *args: str) -> str:
        """Run a git command in :attr:`root` and return stdout."""
        return run_git(args, self.root, self.env)

    def head(self) -> str | None:
        """Return the ``HEAD`` commit, or ``None`` for an unborn branch."""
        try:
            return self.git("rev-parse", "--verify", "-q", "HEAD").strip() or None
        except GitError:
            return None

    def path(self, rel: str) -> Path:
        """Return the absolute path for a worktree-relative POSIX path."""
        return self.root.joinpath(*rel.split("/"))

    def write(self, rel: str, text: str) -> Path:
        """Write ``text`` verbatim (no newline translation), creating parents."""
        target = self.path(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))
        return target

    def write_bytes(self, rel: str, data: bytes) -> Path:
        """Write raw bytes, creating parents."""
        target = self.path(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target

    def read(self, rel: str) -> str:
        """Read a file as UTF-8 without newline translation."""
        return self.path(rel).read_bytes().decode("utf-8")

    def append(self, rel: str, text: str) -> Path:
        """Append ``text`` to a file, as ``echo ... >> file`` would."""
        target = self.path(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("ab") as fh:
            fh.write(text.encode("utf-8"))
        return target

    def delete(self, rel: str) -> None:
        """Remove a file from the worktree (not from the index)."""
        self.path(rel).unlink()

    def rename(self, old: str, new: str) -> Path:
        """Move a file within the worktree, as ``mv`` would."""
        target = self.path(new)
        target.parent.mkdir(parents=True, exist_ok=True)
        self.path(old).replace(target)
        return target

    def commit(self, message: str, paths: Sequence[str] = ()) -> str:
        """Stage ``paths`` (or everything) and commit. Returns the new ``HEAD``."""
        self.git("add", "-A", "--", *(paths or ["."]))
        self.git("commit", "-q", "--no-verify", "--allow-empty", "-m", message)
        head = self.head()
        assert head is not None
        return head


def create_fixture_repo(
    base: Path,
    state: FixtureState | str = FixtureState.CLEAN,
    files: Mapping[str, str] | None = None,
) -> FixtureRepo:
    """Create a fixture repository under ``base`` in the requested state.

    ``files`` is the committed baseline (defaults to :data:`DEFAULT_FILES`).
    State extras, recorded in ``FixtureRepo.notes``:

    - ``DIRTY``: ``docs/notes.txt`` gains an uncommitted line.
    - ``UNTRACKED``: ``src/new_module.py`` exists but is not tracked.
    - ``LINKED_WORKTREE``: ``root`` is a linked worktree on branch ``feature``.
    """
    state = FixtureState(state)
    base = Path(base)
    env = hermetic_env(base / ".fixture-git-config")
    main = base / "repo"
    main.mkdir(parents=True, exist_ok=False)
    run_git(["init", "-q", "--template=", str(main)], base, env)
    repo = FixtureRepo(root=main, env=env, state=state)
    baseline = DEFAULT_FILES if files is None else files
    for rel, text in baseline.items():
        repo.write(rel, text)
    repo.initial_head = repo.commit("fixture: baseline")

    if state is FixtureState.DIRTY:
        target = "docs/notes.txt" if "docs/notes.txt" in baseline else next(iter(baseline))
        repo.append(target, "dirty line before run\n")
        repo.notes["dirty"] = target
    elif state is FixtureState.UNTRACKED:
        repo.write("src/new_module.py", "VALUE = 1\n")
        repo.notes["untracked"] = "src/new_module.py"
    elif state is FixtureState.LINKED_WORKTREE:
        linked = base / "linked"
        repo.git("worktree", "add", "-q", "-b", "feature", str(linked))
        repo.main_root = main
        repo.root = linked
        repo.notes["branch"] = "feature"
    return repo


__all__ = [
    "AUTHOR_EMAIL",
    "AUTHOR_NAME",
    "DEFAULT_FILES",
    "FIXED_DATE",
    "FixtureRepo",
    "FixtureState",
    "GitError",
    "create_fixture_repo",
    "hermetic_env",
    "run_git",
]
