"""Tests for the disposable fixture repositories and the independent change oracle."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if not (REPO_ROOT / "experiments").is_dir():
    pytest.importorskip("experiments.ctx")

from experiments.ctx.fixture_repo import (  # noqa: E402
    AUTHOR_EMAIL,
    FixtureRepo,
    FixtureState,
    GitError,
    create_fixture_repo,
    hermetic_env,
)
from experiments.ctx.oracle import (  # noqa: E402
    MAX_FILE_BYTES,
    ChangeStatus,
    Line,
    OracleReport,
    SkipReason,
    compare,
    normalize_lines,
    snapshot_tree,
)

NOT_WINDOWS = pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell and symlinks")


def _repo(tmp_path: Path, state: FixtureState = FixtureState.CLEAN) -> FixtureRepo:
    return create_fixture_repo(tmp_path, state)


def _run(repo: FixtureRepo, mutate: Callable[[FixtureRepo], object]) -> OracleReport:
    before = snapshot_tree(repo.root, env=repo.env)
    mutate(repo)
    after = snapshot_tree(repo.root, env=repo.env)
    return compare(before, after)


# --- normalization -------------------------------------------------------------------------


def test_normalize_strips_cr_trailing_space_and_blanks_but_keeps_indent() -> None:
    text = "a  \r\n\r\n    b\t\n\n  \nc"
    assert normalize_lines(text) == (Line(1, "a"), Line(3, "    b"), Line(6, "c"))


# --- fixture states ------------------------------------------------------------------------


def test_hermetic_env_drops_leaky_vars_and_pins_identity(tmp_path: Path) -> None:
    env = hermetic_env(tmp_path / "cfg", base={"GIT_DIR": "/elsewhere", "PATH": "x"})
    assert "GIT_DIR" not in env
    assert env["PATH"] == "x"
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"
    assert Path(env["GIT_CONFIG_GLOBAL"]).read_text(encoding="utf-8") == ""
    assert env["GIT_AUTHOR_EMAIL"] == AUTHOR_EMAIL


def test_clean_fixture_is_reproducible(tmp_path: Path) -> None:
    a = create_fixture_repo(tmp_path / "a")
    b = create_fixture_repo(tmp_path / "b")
    assert a.initial_head == b.initial_head
    assert a.git("status", "--porcelain") == ""
    assert a.git("rev-parse", "--abbrev-ref", "HEAD").strip() == "master"
    assert a.git("log", "-1", "--format=%ae").strip() == AUTHOR_EMAIL


def test_dirty_fixture_has_modified_file(tmp_path: Path) -> None:
    repo = _repo(tmp_path, FixtureState.DIRTY)
    assert repo.git("status", "--porcelain").strip() == "M docs/notes.txt"


def test_untracked_fixture_has_untracked_file(tmp_path: Path) -> None:
    repo = _repo(tmp_path, FixtureState.UNTRACKED)
    assert repo.git("status", "--porcelain").strip() == "?? src/new_module.py"


def test_linked_worktree_fixture(tmp_path: Path) -> None:
    repo = _repo(tmp_path, FixtureState.LINKED_WORKTREE)
    assert repo.main_root is not None and repo.root != repo.main_root
    assert (repo.root / ".git").is_file()
    assert repo.git("rev-parse", "--abbrev-ref", "HEAD").strip() == "feature"
    assert repo.head() == repo.initial_head


def test_git_error_carries_stderr(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    with pytest.raises(GitError, match="no-such-ref"):
        repo.git("rev-parse", "--verify", "no-such-ref")


# --- oracle --------------------------------------------------------------------------------


def test_no_change_reports_nothing(tmp_path: Path) -> None:
    report = _run(_repo(tmp_path), lambda r: None)
    assert report.files == () and report.changed_line_count == 0
    assert not report.head_moved


def test_shell_write_to_clean_file(tmp_path: Path) -> None:
    def shell_write(r: FixtureRepo) -> None:
        # A subprocess the hooks never see, portable across platforms.
        code = "open('src/app.py', 'a').write('\\n\\ndef extra():\\n    return 42\\n')"
        subprocess.run([sys.executable, "-c", code], cwd=r.root, check=True)

    repo = _repo(tmp_path)
    report = _run(repo, shell_write)
    change = report.by_path()["src/app.py"]
    assert change.status is ChangeStatus.MODIFIED
    assert [ln.text for ln in change.added] == ["def extra():", "    return 42"]
    assert change.removed == ()
    lines = repo.read("src/app.py").split("\n")
    assert all(lines[ln.number - 1].rstrip() == ln.text for ln in change.added)


@NOT_WINDOWS
def test_posix_shell_redirect(tmp_path: Path) -> None:
    def shell(r: FixtureRepo) -> None:
        subprocess.run(["sh", "-c", "echo delta >> docs/notes.txt"], cwd=r.root, check=True)

    report = _run(_repo(tmp_path), shell)
    assert report.added_lines() == {"docs/notes.txt": frozenset({4})}


def test_modify_replaces_line(tmp_path: Path) -> None:
    report = _run(_repo(tmp_path), lambda r: r.write("docs/notes.txt", "alpha\nBETA\ngamma\n"))
    change = report.by_path()["docs/notes.txt"]
    assert change.added == (Line(2, "BETA"),)
    assert change.removed == (Line(2, "beta"),)


def test_deletion(tmp_path: Path) -> None:
    report = _run(_repo(tmp_path), lambda r: r.delete("docs/notes.txt"))
    change = report.by_path()["docs/notes.txt"]
    assert change.status is ChangeStatus.DELETED
    assert [ln.text for ln in change.removed] == ["alpha", "beta", "gamma"]
    assert report.added_lines() == {}
    assert report.removed_lines() == {"docs/notes.txt": frozenset({1, 2, 3})}


def test_deletion_of_lines_only(tmp_path: Path) -> None:
    report = _run(_repo(tmp_path), lambda r: r.write("docs/notes.txt", "alpha\ngamma\n"))
    change = report.by_path()["docs/notes.txt"]
    assert change.added == () and change.removed == (Line(2, "beta"),)


def test_pure_rename_has_no_changed_lines(tmp_path: Path) -> None:
    report = _run(_repo(tmp_path), lambda r: r.rename("docs/notes.txt", "docs/moved.txt"))
    assert len(report.files) == 1
    change = report.files[0]
    assert change.status is ChangeStatus.RENAMED
    assert (change.old_path, change.path) == ("docs/notes.txt", "docs/moved.txt")
    assert report.changed_line_count == 0


def test_rename_with_edit_reports_only_the_edit(tmp_path: Path) -> None:
    def mutate(r: FixtureRepo) -> None:
        r.rename("src/app.py", "src/main.py")
        r.append("src/main.py", "VERSION = 2\n")

    report = _run(_repo(tmp_path), mutate)
    change = report.by_path()["src/main.py"]
    assert change.status is ChangeStatus.RENAMED and change.old_path == "src/app.py"
    assert [ln.text for ln in change.added] == ["VERSION = 2"]
    assert change.removed == ()


def test_unrelated_delete_and_add_are_not_paired(tmp_path: Path) -> None:
    def mutate(r: FixtureRepo) -> None:
        r.delete("docs/notes.txt")
        r.write("docs/other.txt", "completely\ndifferent\ncontent\n")

    statuses = {c.path: c.status for c in _run(_repo(tmp_path), mutate).files}
    assert statuses == {
        "docs/notes.txt": ChangeStatus.DELETED,
        "docs/other.txt": ChangeStatus.ADDED,
    }


def test_edit_then_revert_drops_out(tmp_path: Path) -> None:
    def mutate(r: FixtureRepo) -> None:
        original = r.read("src/app.py")
        r.write("src/app.py", original + "TEMP = 1\n")
        r.write("src/app.py", original)

    assert _run(_repo(tmp_path), mutate).files == ()


def test_whitespace_only_changes_are_ignored_but_indentation_is_not(tmp_path: Path) -> None:
    def trailing(r: FixtureRepo) -> None:
        r.write("docs/notes.txt", "alpha   \r\n\r\nbeta\t\r\ngamma\r\n")

    assert _run(_repo(tmp_path / "t"), trailing).files == ()

    def indent(r: FixtureRepo) -> None:
        r.write("src/config.yaml", "service:\n  name: fixture\nreplicas: 1\n")

    change = _run(_repo(tmp_path / "i"), indent).by_path()["src/config.yaml"]
    assert change.added == (Line(3, "replicas: 1"),)
    assert change.removed == (Line(3, "  replicas: 1"),)


def test_duplicate_lines_are_located(tmp_path: Path) -> None:
    report = _run(
        _repo(tmp_path), lambda r: r.write("docs/notes.txt", "alpha\nbeta\nbeta\ngamma\n")
    )
    change = report.by_path()["docs/notes.txt"]
    assert len(change.added) == 1 and change.added[0].text == "beta"
    assert change.removed == ()


def test_new_file_and_dirty_baseline(tmp_path: Path) -> None:
    repo = _repo(tmp_path, FixtureState.DIRTY)

    def mutate(r: FixtureRepo) -> None:
        r.append("docs/notes.txt", "during run\n")
        r.write("src/added.py", "X = 1\n\nY = 2\n")

    report = _run(repo, mutate)
    # The pre-existing dirty line is part of the baseline, not the run.
    assert report.added_lines() == {
        "docs/notes.txt": frozenset({5}),
        "src/added.py": frozenset({1, 3}),
    }
    assert report.by_path()["src/added.py"].status is ChangeStatus.ADDED


def test_untracked_file_edited(tmp_path: Path) -> None:
    repo = _repo(tmp_path, FixtureState.UNTRACKED)
    report = _run(repo, lambda r: r.append("src/new_module.py", "VALUE_2 = 2\n"))
    assert report.added_lines() == {"src/new_module.py": frozenset({2})}


def test_commit_during_run_compares_worktree_and_flags_head(tmp_path: Path) -> None:
    def mutate(r: FixtureRepo) -> None:
        r.append("docs/notes.txt", "committed\n")
        r.commit("during run")
        r.append("docs/notes.txt", "uncommitted\n")

    report = _run(_repo(tmp_path), mutate)
    assert report.head_moved
    assert [ln.text for ln in report.by_path()["docs/notes.txt"].added] == [
        "committed",
        "uncommitted",
    ]


def test_linked_worktree_is_isolated_from_main(tmp_path: Path) -> None:
    repo = _repo(tmp_path, FixtureState.LINKED_WORKTREE)
    assert repo.main_root is not None
    main_before = snapshot_tree(repo.main_root, env=repo.env)

    def mutate(r: FixtureRepo) -> None:
        r.append("README.md", "linked edit\n")
        r.commit("linked commit")

    report = _run(repo, mutate)
    assert report.added_lines() == {"README.md": frozenset({4})}
    assert report.head_moved
    main_report = compare(main_before, snapshot_tree(repo.main_root, env=repo.env))
    assert main_report.files == () and not main_report.head_moved


def test_skips_binary_large_ignored_and_counts_them(tmp_path: Path) -> None:
    def mutate(r: FixtureRepo) -> None:
        r.write_bytes("assets/blob.bin", b"\x00\x01\x02")
        r.write_bytes("assets/latin1.txt", "caf\xe9".encode("latin-1"))
        r.write("big.txt", "x\n" * (MAX_FILE_BYTES // 2 + 1))
        r.write("debug.log", "ignored\n")
        r.write("build/out.txt", "ignored\n")
        r.append("docs/notes.txt", "tracked\n")

    report = _run(_repo(tmp_path), mutate)
    assert report.skipped == {
        "assets/blob.bin": SkipReason.BINARY,
        "assets/latin1.txt": SkipReason.BINARY,
        "big.txt": SkipReason.TOO_LARGE,
        "build/out.txt": SkipReason.IGNORED,
        "debug.log": SkipReason.IGNORED,
    }
    assert report.skip_counts == {
        SkipReason.BINARY: 2,
        SkipReason.TOO_LARGE: 1,
        SkipReason.IGNORED: 2,
    }
    assert set(report.by_path()) == {"docs/notes.txt"}


def test_file_exactly_at_limit_is_compared(tmp_path: Path) -> None:
    report = _run(_repo(tmp_path), lambda r: r.write("edge.txt", "x" * (MAX_FILE_BYTES - 1) + "\n"))
    assert "edge.txt" in report.by_path() and report.skipped == {}


def test_file_growing_past_limit_is_skipped_not_deleted(tmp_path: Path) -> None:
    report = _run(_repo(tmp_path), lambda r: r.append("docs/notes.txt", "y" * MAX_FILE_BYTES))
    assert report.files == ()
    assert report.skipped == {"docs/notes.txt": SkipReason.TOO_LARGE}


@NOT_WINDOWS
def test_symlink_is_skipped(tmp_path: Path) -> None:
    def mutate(r: FixtureRepo) -> None:
        os.symlink("notes.txt", r.path("docs/link.txt"))
        os.symlink(str(tmp_path), r.path("outside"))

    report = _run(_repo(tmp_path / "s"), mutate)
    assert report.files == ()
    assert report.skip_counts == {SkipReason.SYMLINK: 2}


def test_missed_lines_against_observed(tmp_path: Path) -> None:
    def mutate(r: FixtureRepo) -> None:
        r.write("docs/notes.txt", "alpha\nBETA\ngamma\ndelta\n")
        r.write("src/added.py", "A = 1\nB = 2\n")

    report = _run(_repo(tmp_path), mutate)
    observed = {"docs/notes.txt": [2, 4], "src/added.py": [1]}
    assert report.missed_lines(observed) == {"src/added.py": (2,)}
    assert report.missed_count(observed) == 1
    assert report.missed_count({}) == report.added_line_count == 4


def test_snapshot_requires_worktree_root(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    with pytest.raises(ValueError, match="not a worktree root"):
        snapshot_tree(repo.root / "src", env=repo.env)


def _hostile_user_config(home: Path) -> dict[str, str]:
    """User-level git files that would change results if git read them."""
    xdg = home / "xdg"
    for cfg in (xdg / "git", home / ".config" / "git"):
        cfg.mkdir(parents=True)
        (cfg / "ignore").write_text("src/new_module.py\nscratch.txt\n", encoding="utf-8")
        (cfg / "attributes").write_text("* text eol=crlf\n", encoding="utf-8")
    (home / ".gitconfig").write_text("[core]\n\texcludesFile = ~/.config/git/ignore\n")
    template = home / "template"
    (template / "info").mkdir(parents=True)
    (template / "info" / "exclude").write_text("scratch.txt\n", encoding="utf-8")
    return {
        "HOME": str(home),
        "USERPROFILE": str(home),
        "XDG_CONFIG_HOME": str(xdg),
        "GIT_TEMPLATE_DIR": str(template),
    }


def _observe(base: Path) -> tuple[str, object, object]:
    repo = create_fixture_repo(base, FixtureState.LINKED_WORKTREE)
    repo.write("src/new_module.py", "VALUE = 1\n")
    before = snapshot_tree(repo.root, env=repo.env)
    repo.write("scratch.txt", "note\n")
    with_env = compare(before, snapshot_tree(repo.root, env=repo.env))
    default_env = compare(snapshot_tree(repo.root), snapshot_tree(repo.root))
    raw = repo.path("README.md").read_bytes()
    return repo.head() or "", (with_env.files, with_env.skipped, raw), default_env.skipped


def test_user_ignore_attributes_and_templates_do_not_leak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reference = _observe(tmp_path / "ref")
    for key, value in _hostile_user_config(tmp_path / "home").items():
        monkeypatch.setenv(key, value)
    hostile = _observe(tmp_path / "hostile")
    assert hostile == reference
    files, skipped, raw = reference[1]
    assert {c.path for c in files} == {"scratch.txt"}
    assert skipped == {} and b"\r\n" not in raw
