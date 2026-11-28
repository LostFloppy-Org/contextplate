---
name: handoff
description: Rewrite work/handoff.md so the next session can resume instantly. Use at the end of a session or before clearing context.
metadata:
  invocation: manual
---

# Write the handoff note

1. Run `git status --short` and `git log --oneline -5` to see the current state.
2. Rewrite `work/handoff.md` from scratch (replace it, do not append). It is loaded at the start of every session, so keep it to 25 lines.
3. Use exactly these sections:
   - **Goal**: what we are trying to achieve right now (1 line).
   - **State**: what is done and in progress, with file paths (3 to 6 bullets).
   - **Next**: the next 1 to 3 concrete actions, in order.
   - **Watch out**: gotchas found this session that the code does not make obvious (0 to 3 bullets).
4. If a lesson is permanent (true for every future session), suggest adding it to AGENTS.md or a rule in `.agents/rules/` instead of keeping it here.
