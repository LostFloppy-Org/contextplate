# How agent context is organized

Rule of thumb: **every line that loads in every session must earn its place.** Everything else loads on demand.

## Four tiers

| Tier             | What                                             | Loads                                                                       | Cost                          |
| ---------------- | ------------------------------------------------ | --------------------------------------------------------------------------- | ----------------------------- |
| 1. Always on     | `AGENTS.md` (plus `CLAUDE.md`, which imports it) | Every session                                                               | Every token, every turn       |
| 2. On demand     | Scoped rules, skills, `docs/`                    | When a matching file is touched, a skill fits, or the agent decides to read | Only when relevant            |
| 3. Session state | `work/handoff.md`, git snapshot, active plans    | Start of session and after compaction (hook where supported)                | About 40 lines                |
| 4. Isolated      | Roles in `.agents/agents/` run as subagents      | Their own context; only a summary comes back                                | Near zero in the main session |

Enforcement is separate from context. Permissions and hooks block things; instructions only ask.

## Where does new information go?

| If it is...                              | Put it in                                                       |
| ---------------------------------------- | --------------------------------------------------------------- |
| True for every task in this repo         | `AGENTS.md` (stay under the budget in `.agents/contextplate.toml`) |
| True only for some folders or file types | `.agents/rules/<topic>.md` with `paths:`                        |
| A repeatable multi-step procedure        | `.agents/skills/<name>/SKILL.md`                                |
| A specialist with its own instructions   | `.agents/agents/<name>.md`                                      |
| Background someone reads occasionally    | `docs/`                                                         |
| Why we chose X over Y                    | `docs/decisions/`                                               |
| Where we are right now                   | `work/handoff.md`                                               |
| A task's step-by-step plan               | `work/plans/`                                                   |
| Something that must never happen         | `[protect]` in `.agents/contextplate.toml`                         |

After editing anything in `.agents/`, run `ctxplate sync` to regenerate each tool's native files.

## Efficiency habits

- **Point, do not import.** Imports load every session. Prefer "read `docs/x.md` when doing Y".
- **Delegate noisy output.** Test runs, log reading, and broad searches go to roles with their own context.
- **Clear between unrelated tasks.** The handoff note and session snapshot restore what matters.

## Monthly maintenance (10 minutes)

1. Run `ctxplate doctor` to check the context budget, unfilled placeholders, and drift.
2. Prune AGENTS.md: delete anything agents already do without being told.
3. Promote corrections you keep repeating into AGENTS.md or a rule. Demote rarely used lines into `docs/`.
