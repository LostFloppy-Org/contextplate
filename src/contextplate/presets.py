"""Stack presets: starting commands, rule scopes, and formatters.

Presets only seed .agents/contextplate.toml and the starter rules at init/adopt
time. After that the config file is the source of truth.
"""

from __future__ import annotations

from pathlib import Path

PRESETS: dict[str, dict] = {
    "generic": {
        "title": "Any stack (fill in commands yourself)",
        "detect": [],
        "commands": {
            "install": "",
            "dev": "",
            "lint": "",
            "typecheck": "",
            "test": "",
            "format": "",
        },
        "format": {},
        "source_paths": ["src/**", "lib/**", "app/**"],
        "test_paths": ["tests/**", "test/**", "**/*.test.*", "**/*.spec.*"],
        "source_rules": [],
        "test_rules": [],
    },
    "python": {
        "title": "Python (uv, ruff, pytest)",
        "detect": ["pyproject.toml", "setup.py", "setup.cfg", "requirements.txt"],
        "commands": {
            "install": "uv sync",
            "dev": "",
            "lint": "ruff check .",
            "typecheck": "",
            "test": "pytest -q",
            "format": "ruff format .",
        },
        "format": {"*.py": "ruff format -q {file}"},
        "source_paths": ["**/*.py"],
        "test_paths": ["tests/**/*.py", "**/test_*.py", "**/*_test.py"],
        "source_rules": [
            "Type hints on public functions. Prefer `pathlib` over `os.path`.",
        ],
        "test_rules": ["Use pytest fixtures and `tmp_path`; no `unittest.TestCase` in new tests."],
    },
    "node": {
        "title": "Node / TypeScript (npm scripts, prettier)",
        "detect": ["package.json"],
        "commands": {
            "install": "npm ci",
            "dev": "npm run dev",
            "lint": "npm run lint",
            "typecheck": "npm run typecheck",
            "test": "npm test",
            "format": "npx --no-install prettier --write .",
        },
        "format": {
            "*.{ts,tsx,js,jsx,mjs,cjs,json,css,scss,html,yaml,yml}": "npx --no-install prettier --write --log-level silent {file}"
        },
        "source_paths": [
            "src/**/*.{ts,tsx,js,jsx}",
            "app/**/*.{ts,tsx,js,jsx}",
            "lib/**/*.{ts,tsx,js,jsx}",
        ],
        "test_paths": ["**/*.test.*", "**/*.spec.*", "tests/**", "__tests__/**"],
        "source_rules": ["TypeScript strict mode. Avoid `any`; prefer `unknown` plus narrowing."],
        "test_rules": [],
    },
    "go": {
        "title": "Go (go vet, go test, gofmt)",
        "detect": ["go.mod"],
        "commands": {
            "install": "go mod download",
            "dev": "",
            "lint": "go vet ./...",
            "typecheck": "",
            "test": "go test ./...",
            "format": "gofmt -w .",
        },
        "format": {"*.go": "gofmt -w {file}"},
        "source_paths": ["**/*.go"],
        "test_paths": ["**/*_test.go"],
        "source_rules": ['Return errors, do not panic. Wrap with `fmt.Errorf("...: %w", err)`.'],
        "test_rules": ["Table-driven tests with `t.Run` subtests."],
    },
    "rust": {
        "title": "Rust (cargo clippy, cargo test, rustfmt)",
        "detect": ["Cargo.toml"],
        "commands": {
            "install": "cargo fetch",
            "dev": "",
            "lint": "cargo clippy --all-targets -- -D warnings",
            "typecheck": "",
            "test": "cargo test",
            "format": "cargo fmt",
        },
        "format": {"*.rs": "rustfmt {file}"},
        "source_paths": ["src/**/*.rs"],
        "test_paths": ["tests/**/*.rs"],
        "source_rules": ["No `unwrap()` outside tests. Propagate errors with `?`."],
        "test_rules": [],
    },
    "jvm": {
        "title": "Java / Kotlin (Gradle; Maven detected on adopt)",
        "detect": ["build.gradle", "build.gradle.kts", "pom.xml", "settings.gradle.kts"],
        "commands": {
            "install": "",
            "dev": "",
            "lint": "",
            "typecheck": "",
            "test": "./gradlew test",
            "format": "",
        },
        "format": {},
        "source_paths": ["src/main/**"],
        "test_paths": ["src/test/**"],
        "source_rules": [],
        "test_rules": [],
    },
}


def detect(root: Path) -> str:
    for name, preset in PRESETS.items():
        if any((root / f).exists() for f in preset["detect"]):
            return name
    return "generic"


def commands_for(name: str, root: Path | None = None) -> dict[str, str]:
    cmds = dict(PRESETS[name]["commands"])
    if root is None:
        return cmds
    if name == "jvm" and (root / "pom.xml").exists() and not (root / "gradlew").exists():
        cmds["test"] = "mvn -q test"
    if (
        name == "python"
        and not (root / "uv.lock").exists()
        and (root / "requirements.txt").exists()
    ):
        cmds["install"] = "pip install -r requirements.txt"
    if name == "node":
        if (root / "pnpm-lock.yaml").exists():
            cmds = {
                k: v.replace("npm run", "pnpm")
                .replace("npm ci", "pnpm install --frozen-lockfile")
                .replace("npm test", "pnpm test")
                for k, v in cmds.items()
            }
        pkg = root / "package.json"
        if pkg.exists():
            import json

            try:
                scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts", {})
            except (ValueError, OSError):
                scripts = {}
            for key in ("lint", "typecheck", "dev"):
                if key not in scripts:
                    cmds[key] = ""
            if "test" not in scripts:
                cmds["test"] = ""
    return cmds
