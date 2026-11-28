# Security policy

## Reporting a vulnerability

Please report security issues privately through GitHub's **Report a vulnerability** button on the repository's Security tab. Do not open a public issue. You should get a response within 7 days.

## Scope

ContextPlate writes configuration that coding agents act on, and it installs hook scripts that run on developers' machines. Reports are especially welcome for:

- Generated permissions or guard rules that fail to block what `[protect]` declares.
- Hook scripts that could execute unintended commands (for example through crafted file names or config values).
- `adopt` or `sync` writing, moving, or deleting files outside the documented behavior.

## Design commitments

- Hooks use the Python standard library only, make no network calls, and collect no telemetry.
- The format hook runs only commands from your own `[format]` config, and only on files inside the project.
- ContextPlate never deletes a file it did not create or that you modified.
