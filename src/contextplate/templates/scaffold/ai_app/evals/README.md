# evals/

How we know a prompt or model change made things better, not just different.

- `datasets/`: input cases (JSONL). Append-only.
- `graders/`: scoring code or rubric prompts.
- `results/`: run outputs (gitignored, unreadable by agents). Each run writes a short `summary.md`; commit only the baselines you want to keep.
