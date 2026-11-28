# {{name}}

{{description}}

<!-- ctxplate:begin commands -->
<!-- ctxplate:end commands -->

## Layout
{{layout}}

## Conventions

- Follow the pattern in neighboring files before introducing a new one.
- Small, focused changes. One concern per commit.
- New behavior needs a test. Bug fixes start with a failing test.
- Secrets live in `.env` (never committed). Read them from environment variables.
- <Add the 3 to 7 conventions an agent cannot infer from the code. Delete this line when done.>

## Workflow
{{workflow}}

## Boundaries

- Never edit protected files (secrets, lockfiles, raw data); see `[protect]` in `.agents/contextplate.toml`.
- Never commit, push, or delete branches unless asked.
- Ask before adding a dependency or changing a public interface.

<!-- ctxplate:begin index -->
<!-- ctxplate:end index -->
