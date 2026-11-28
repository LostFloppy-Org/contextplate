"""Minimal, dependency-free YAML frontmatter reader and writer.

Supports the subset used by agent instruction files: scalars, quoted strings,
flow lists ``[a, b]``, block lists, one level of nested maps, flow maps
``{a: b}``, and block scalars (``|`` / ``>``). Anything fancier raises
FrontmatterError so callers can fall back gracefully.
"""

from __future__ import annotations

import json
import re

_FM_RE = re.compile(r"\A﻿?---[ \t]*\r?\n(.*?)(?:\r?\n)?---[ \t]*(?:\r?\n|\Z)", re.S)
_PLAIN_SAFE = re.compile(r"^[A-Za-z0-9_./(][^\n#]*$")
_RESERVED = {"true", "false", "yes", "no", "on", "off", "null", "~", ""}


class FrontmatterError(ValueError):
    pass


def split(text: str) -> tuple[dict | None, str]:
    """Return (metadata, body). metadata is None when there is no frontmatter."""
    m = _FM_RE.match(text)
    if not m:
        return None, text
    return parse(m.group(1)), text[m.end() :]


def parse(src: str) -> dict:
    data: dict = {}
    lines = src.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        if line[0] in " \t":
            raise FrontmatterError(f"unexpected indentation: {line!r}")
        key, sep, rest = line.partition(":")
        if not sep:
            raise FrontmatterError(f"expected 'key: value', got {line!r}")
        key = _unquote_key(key.strip())
        rest = rest.strip()
        if rest and not rest.startswith(("|", ">")):
            data[key] = _value(rest)
            i += 1
            continue
        block: list[str] = []
        j = i + 1
        while j < len(lines) and (not lines[j].strip() or lines[j][0] in " \t"):
            block.append(lines[j])
            j += 1
        i = j
        items = [b for b in block if b.strip() and not b.strip().startswith("#")]
        if rest.startswith(("|", ">")):
            data[key] = _block_scalar(
                block, folded=rest.startswith(">"), keep=not rest.endswith("-")
            )
        elif not items:
            data[key] = None
        elif items[0].strip().startswith("-"):
            out = []
            for b in items:
                s = b.strip()
                if not s.startswith("-"):
                    raise FrontmatterError(f"mixed list/map under {key!r}")
                out.append(_value(s[1:].strip()))
            data[key] = out
        else:
            sub = {}
            for b in items:
                k2, s2, r2 = b.strip().partition(":")
                if not s2:
                    raise FrontmatterError(f"expected 'key: value' under {key!r}, got {b!r}")
                sub[_unquote_key(k2.strip())] = _value(r2.strip()) if r2.strip() else None
            data[key] = sub
    return data


def _unquote_key(k: str) -> str:
    if len(k) >= 2 and k[0] == k[-1] and k[0] in "\"'":
        return k[1:-1]
    return k


def _block_scalar(block: list[str], folded: bool, keep: bool) -> str:
    content = [b for b in block if b.strip()]
    if not content:
        return ""
    indent = min(len(b) - len(b.lstrip()) for b in content)
    lines = [b[indent:] if b.strip() else "" for b in block]
    while lines and not lines[-1]:
        lines.pop()
    text = " ".join(lines) if folded else "\n".join(lines)
    return text + ("\n" if keep else "")


def _split_top(s: str, sep: str = ",") -> list[str]:
    parts, buf, depth, quote = [], [], 0, None
    for ch in s:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == sep and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
            continue
        buf.append(ch)
    if "".join(buf).strip():
        parts.append("".join(buf).strip())
    return parts


def _value(s: str):
    s = s.strip()
    if s.startswith("[") and s.endswith("]"):
        return [_value(p) for p in _split_top(s[1:-1])]
    if s.startswith("{") and s.endswith("}"):
        out = {}
        for p in _split_top(s[1:-1]):
            k, _, v = p.partition(":")
            out[_unquote_key(k.strip())] = _value(v.strip())
        return out
    return _scalar(s)


def _scalar(s: str):
    if not s:
        return None
    if s[0] == '"':
        end = _closing_quote(s, '"')
        return json.loads(s[: end + 1])
    if s[0] == "'":
        end = _closing_quote(s, "'")
        return s[1:end].replace("''", "'")
    if " #" in s:
        s = s.split(" #", 1)[0].rstrip()
    low = s.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "~"):
        return None
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    return s


def _closing_quote(s: str, q: str) -> int:
    i = 1
    while i < len(s):
        if q == '"' and s[i] == "\\":
            i += 2
            continue
        if s[i] == q:
            if q == "'" and i + 1 < len(s) and s[i + 1] == "'":
                i += 2
                continue
            return i
        i += 1
    raise FrontmatterError(f"unterminated string: {s!r}")


# ---------------------------------------------------------------- writing


def fmt_scalar(v) -> str:
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, int):
        return str(v)
    s = str(v)
    if (
        _PLAIN_SAFE.match(s)
        and s.lower() not in _RESERVED
        and ": " not in s
        and not s.endswith((":", " "))
        and not re.fullmatch(r"-?\d+(\.\d+)?", s)
    ):
        return s
    return json.dumps(s, ensure_ascii=False)


def dump(meta: dict) -> str:
    """Render a frontmatter block (including the --- fences)."""
    lines = []
    for k, v in meta.items():
        if v is None:
            continue
        if isinstance(v, dict):
            if not v:
                continue
            lines.append(f"{k}:")
            for k2, v2 in v.items():
                if v2 is None:
                    continue
                if isinstance(v2, list):
                    lines.append(f"  {k2}: [{', '.join(fmt_scalar(x) for x in v2)}]")
                else:
                    lines.append(f"  {k2}: {fmt_scalar(v2)}")
        elif isinstance(v, list):
            lines.append(f"{k}:")
            lines.extend(f"  - {json.dumps(str(x), ensure_ascii=False)}" for x in v)
        else:
            lines.append(f"{k}: {fmt_scalar(v)}")
    return "---\n" + "\n".join(lines) + "\n---\n"


def compose(meta: dict, body: str) -> str:
    body = body.lstrip("\n")
    return dump(meta) + ("\n" if body else "") + body
