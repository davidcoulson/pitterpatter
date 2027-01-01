# Website

A landing page (`index.html`) plus the repository's `docs/`, rendered under `/docs/` with MkDocs Material.
The docs are not copied into this folder: edit them in `docs/` as usual.

Build (needs [uv](https://docs.astral.sh/uv/)):

```bash
uv run website/build.py
```

Look at it on <http://localhost:8000> after:

```bash
python3 -m http.server -d website/_build/out
```

- The build fails on a broken link or heading anchor in the docs, or a landing-page link with nothing behind it.
- Screenshots in `img/screenshots` and PNGs in `docs/` are not published (they show a real floor plan); they are left
  out. Drawn SVG diagrams are published. Pictures for the site go in `assets/` and must show an invented house.
- Three pages are made by the build, with no second copy in `docs/`: the docs front page is `home.md`, each extra's
  page is `addons/pitterpatter_*/README.md`, and a `| Symptom |` table becomes one fold-out per row.
- `docs/contributing/`, `docs/superpowers/` and `docs/development.md` stay on GitHub.
- The sidebar order is `NAV` in `build.py`, by page name, so it survives pages moving between folders.

The site is <https://davidcoulson.github.io/pitterpatter/>. Publishing is `.github/workflows/pages.yaml`, run by hand
from `main`: a change to the docs shows there only after the next run.

Material for MkDocs reaches end of life on 5 May 2027. The versions are pinned in `build.py`, so the build keeps
working; its successor, Zensical, reads `mkdocs.yml` and can be tried once it is past 0.x.

The four illustrations (`assets/*.webp`) show an invented house; they are generated (OpenAI image generation,
through Codex, 2026-12-31) and cropped to the rooms. The heading font is Fredoka, served from `assets/` under the
SIL Open Font License, so the site asks nothing of other servers.
