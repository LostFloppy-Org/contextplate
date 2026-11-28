import importlib.util
from importlib import resources

import pytest

from contextplate import globs
from contextplate.config import DEFAULT_NO_EDIT


def _guard_module():
    path = resources.files("contextplate").joinpath("templates", "hooks", "guard.py")
    spec = importlib.util.spec_from_file_location("guard", str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


GUARD = _guard_module()
PATTERNS = DEFAULT_NO_EDIT + ["data/raw/**"]

CASES = [
    (".env", True),
    ("config/.env", True),
    (".env.local", True),
    (".env.example", False),
    ("uv.lock", True),
    ("frontend/package-lock.json", True),
    (".git/config", True),
    ("src/.git/config", False),  # anchored pattern only matches at the root
    ("data/raw/a/b.csv", True),
    ("data/processed/x.csv", False),
    ("src/app.py", False),
    ("./.env", True),
]


@pytest.mark.parametrize(("path", "expected"), CASES)
def test_protect_patterns(path, expected):
    assert globs.matches_any(path, PATTERNS) is expected
    assert GUARD.matches_any(path, PATTERNS) is expected  # hook copy stays in step


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("src/**/*.{ts,tsx}", "src/a/b.tsx", True),
        ("src/**/*.{ts,tsx}", "src/a.ts", True),
        ("src/**/*.{ts,tsx}", "lib/a.ts", False),
        ("**/*.test.*", "a/b/c.test.js", True),
        ("*.md", "docs/x.md", True),
        ("docs/", "docs/a/b.md", True),
        ("tests/**", "tests/unit/test_a.py", True),
    ],
)
def test_match(pattern, path, expected):
    assert globs.match(path, pattern) is expected
    assert GUARD.match(path, pattern) is expected


def test_expand_braces():
    assert globs.expand_braces("a.{x,y}/{1,2}") == ["a.x/1", "a.x/2", "a.y/1", "a.y/2"]
