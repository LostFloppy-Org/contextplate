"""Aider: load AGENTS.md as read-only context via .aider.conf.yml."""

from __future__ import annotations

import re

from ..writer import Output, read_text, strip_blocks
from .base import Context


def outputs(ctx: Context) -> list[Output]:
    path = ctx.root / ".aider.conf.yml"
    if path.exists() and re.search(
        r"(?m)^read\s*:", strip_blocks(read_text(path), ".aider.conf.yml")
    ):
        ctx.warnings.append(
            ".aider.conf.yml already has a `read:` key; add AGENTS.md to it yourself"
        )
        return []
    return [
        Output(
            ".aider.conf.yml",
            strategy="block",
            block_id="aider",
            content="read:\n  - AGENTS.md",
            owner="aider",
        )
    ]
