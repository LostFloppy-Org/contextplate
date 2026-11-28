# 0001. Record architecture decisions

- Status: Accepted
- Date: {{date}}

## Context

Agents and new teammates repeatedly ask why things are built a certain way, and re-open settled choices.

## Decision

Record each non-obvious technical decision as a short record in `docs/decisions/` (the `adr` skill does this).

## Alternatives considered

- Put decisions in AGENTS.md: rejected, it would bloat context that loads in every session.
- Rely on commit messages: rejected, hard to find and not curated.

## Consequences

- Agents look up the "why" on demand instead of carrying it in every session.
- Someone must write the record when a decision is made.
