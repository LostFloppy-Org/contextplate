"""Gitignore-style glob matching with brace expansion.

Rules:
- A pattern without "/" (ignoring a trailing one) matches the file name at any depth.
- A pattern with "/" is anchored at the project root.
- ``**`` matches across directories, ``*`` and ``?`` within one segment.
- A leading ``!`` negates; the last matching pattern wins.

The same logic is mirrored in templates/hooks/guard.py, which must stay
dependency-free. tests/test_globs.py runs one table against both.
"""

from __future__ import annotations

import re
from functools import lru_cache


def expand_braces(pattern: str) -> list[str]:
    m = re.search(r"\{([^{}]*)\}", pattern)
    if not m:
        return [pattern]
    head, tail = pattern[: m.start()], pattern[m.end() :]
    out: list[str] = []
    for option in m.group(1).split(","):
        out.extend(expand_braces(head + option + tail))
    return out


@lru_cache(maxsize=512)
def _compile(pattern: str) -> re.Pattern:
    i, n, out = 0, len(pattern), []
    while i < n:
        c = pattern[i]
        if c == "*":
            if pattern[i : i + 3] == "**/":
                out.append("(?:.*/)?")
                i += 3
                continue
            if pattern[i : i + 2] == "**":
                out.append(".*")
                i += 2
                continue
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            j = pattern.find("]", i + 1)
            if j == -1:
                out.append(re.escape(c))
            else:
                out.append("[" + pattern[i + 1 : j].replace("!", "^", 1) + "]")
                i = j
        else:
            out.append(re.escape(c))
        i += 1
    return re.compile("".join(out) + r"\Z")


def match(relpath: str, pattern: str) -> bool:
    relpath = relpath.replace("\\", "/")
    while relpath.startswith("./"):
        relpath = relpath[2:]
    for p in expand_braces(pattern):
        anchored = "/" in p.rstrip("/")
        p = p.lstrip("/")
        if p.endswith("/"):
            p += "**"
        target = relpath if anchored else relpath.rsplit("/", 1)[-1]
        if _compile(p).match(target):
            return True
        if not anchored and _compile(p).match(relpath):
            return True
    return False


def matches_any(relpath: str, patterns: list[str]) -> bool:
    """Gitignore semantics: later patterns override earlier ones; '!' re-includes."""
    result = False
    for p in patterns:
        neg = p.startswith("!")
        if match(relpath, p[1:] if neg else p):
            result = not neg
    return result
