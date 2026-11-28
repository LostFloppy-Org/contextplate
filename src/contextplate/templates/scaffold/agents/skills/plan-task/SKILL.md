---
name: plan-task
description: Write a step-by-step plan in work/plans/ before starting multi-step work. Use for any task likely to take more than about 30 minutes.
metadata:
  invocation: manual
  argument-hint: "<what to build or fix>"
---

# Plan a task

1. Explore only what the plan needs. Delegate broad searches to the `researcher` role and keep only its summary.
2. Create `work/plans/<YYYY-MM-DD>-<kebab-slug>.md` from [template.md](template.md). Set `status: active`.
3. Keep it under 60 lines. Every step must be independently checkable.
4. Show the plan and stop. Do not implement until the user approves it.
5. When the work is finished, set `status: done` and fill in the Outcome section.
