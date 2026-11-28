# Contributing

Thanks for helping. Small, focused pull requests are easiest to review.

## Setup

```bash
git clone https://github.com/deepskpathak/contextplate && cd ContextPlate
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[dev]" pyyaml
./scripts/check.sh                               # ruff + pytest (Git Bash or WSL on Windows)
```

## Principles

1. **Never clobber user work.** Every write goes through `writer.sync`, which respects the lock file, managed blocks, and JSON merges. New output types need tests proving a user edit survives.
2. **No runtime dependencies.** The CLI and the hook scripts use only the standard library. Hooks run on users' machines on every edit: keep them small, readable, offline, and fail-open (except the guard, which blocks deliberately).
3. **Verify formats against vendor docs.** Link the official page in your PR for any new or changed harness format. Do not guess field names.
4. **Respect the context budget.** Anything rendered into always-loaded files must justify its tokens. `doctor` should stay green on a fresh `init`.

## Adding a harness

1. Create `src/contextplate/adapters/<name>.py` with `outputs(ctx) -> list[Output]`. Use `strategy="owned"` for whole files, `"block"` for files users also edit, and `"json"` for JSON configs users also edit.
2. Register it in `adapters/__init__.py` (`ADAPTERS`) and `config.HARNESSES`.
3. Add detection signals to `adopt.HARNESS_SIGNALS` (and importers in `adopt.py` if the tool has its own rule or agent formats).
4. Add tests: init renders valid files (parse them), sync is idempotent, disabling the harness removes only unmodified outputs.
5. Document it in `docs/harnesses.md` with source links, and add a row to the README table.

## Adding a preset

Add an entry to `presets.PRESETS` with `detect`, `commands`, `format`, `source_paths`, and `test_paths`. Keep commands conventional for the ecosystem and leave anything uncertain empty.

## Releasing (maintainers)

1. Update `CHANGELOG.md` and the version in `pyproject.toml` and `src/contextplate/__init__.py`.
2. Tag `vX.Y.Z` and push. The release workflow builds and publishes to PyPI through trusted publishing.
