# Contributing

Thanks for helping. Small, focused pull requests are easiest to review. The default branch is `master`.

## Setup

```bash
git clone https://github.com/LostFloppy-Org/contextplate && cd contextplate
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[dev]" pyyaml
pre-commit install                               # optional: ruff + sync check before each commit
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

The version lives in one place: `__version__` in `src/contextplate/__init__.py`. Publishing uses PyPI trusted publishing from `.github/workflows/release.yml` (environment `pypi`), so no API token is stored anywhere.

1. Make sure CI is green on `master`.
2. Bump `__version__` (SemVer: patch for fixes, minor for new harnesses or features, major for breaking changes to the config, lock file, or block markers).
3. In `CHANGELOG.md`, move items from `[Unreleased]` into a new `## [X.Y.Z] - YYYY-MM-DD` section and update the compare links at the bottom.
4. Optional dry run: Actions > release > Run workflow. It builds, tests, and checks the package without publishing.
5. Commit, then tag and push:
   ```bash
   git commit -am "Release vX.Y.Z"
   git tag -a vX.Y.Z -m "vX.Y.Z"
   git push origin master vX.Y.Z
   ```
6. Approve the `pypi` deployment when GitHub asks (Actions > the release run > Review deployments).
7. The workflow publishes to PyPI with signed attestations, then creates the GitHub release with notes copied from the changelog.

If a release fails after the PyPI upload, do not reuse the version number. PyPI never accepts the same version twice; bump to the next patch version.
