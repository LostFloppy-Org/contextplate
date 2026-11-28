# data/

- `raw/`: source data. Gitignored, read-only, and blocked from agent reads (large files flood context).
- `processed/`: derived data. Gitignored. Regenerate it with a script in `scripts/`.
- When an agent needs to see the shape of the data, give it a small sample (for example `data/sample.jsonl`, under 50 rows).
