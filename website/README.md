# ContextPlate website

The one-page site published at https://lostfloppy-org.github.io/contextplate/.

- Plain HTML, CSS and a few lines of JS. No build step, no dependencies.
- Not part of the Python package: `pyproject.toml` builds only `src/contextplate` into the wheel, and the sdist include list leaves this folder out.
- `.github/workflows/pages.yml` deploys this folder on every push to `master` that touches it.

Preview locally:

```bash
python3 -m http.server -d website 8000
```
