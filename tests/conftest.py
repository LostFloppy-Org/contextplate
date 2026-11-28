from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

from contextplate.cli import main


def run(*argv: str) -> int:
    return main(list(argv))


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    assert (
        run(
            "init",
            str(root),
            "--harness",
            "all",
            "--preset",
            "python",
            "--no-git",
            "--description",
            "Test project",
        )
        == 0
    )
    return root


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def read_json(p: Path) -> dict:
    return json.loads(read(p))


def read_toml(p: Path) -> dict:
    return tomllib.loads(read(p))


def set_config(root: Path, old: str, new: str) -> None:
    cfg = root / ".agents" / "contextplate.toml"
    text = read(cfg)
    assert old in text, f"{old!r} not in config"
    cfg.write_text(text.replace(old, new, 1), encoding="utf-8")
