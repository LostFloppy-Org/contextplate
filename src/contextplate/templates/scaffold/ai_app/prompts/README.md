# prompts/

Versioned prompts for the LLM features this project ships.

- One prompt per file: `prompts/<feature>/<name>.md`
- Frontmatter on every file:

```yaml
---
id: summarize-ticket
version: 3
model: <model id>
owner: <name>
---
```

- A wording change means a version bump and an eval run (see `evals/`).
