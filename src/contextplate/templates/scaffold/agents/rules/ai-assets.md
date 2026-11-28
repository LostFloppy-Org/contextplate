---
description: Prompts, evals, and datasets for LLM features
paths: ["prompts/**", "evals/**", "data/**"]
---

# Prompt and eval rules

- One prompt per file, with frontmatter: `id`, `version`, `model`, `owner`.
- Changing a prompt's wording bumps `version`. Never edit a released version in place.
- Every prompt change needs an eval run compared against the last baseline.
- Eval datasets are append-only. Add cases; do not rewrite existing ones.
- Read eval summaries, not raw result dumps. Never read `data/raw/`; use a small sample file instead.
