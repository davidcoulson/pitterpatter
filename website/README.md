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
- Screenshots in `img/screenshots` and PNGs in `docs/` are not published (they show a real floor plan); the page says
  "Screenshot to come". Drawn SVG diagrams are published. Pictures for the site go in `assets/` and must show an
  invented house.
- `docs/contributing/`, `docs/superpowers/` and `docs/development.md` stay on GitHub.
- The sidebar order is `NAV` in `build.py`, by page name, so it survives pages moving between folders.

Publishing is `.github/workflows/pages.yaml`, run by hand only. Nothing is public until GitHub Pages is enabled for
the repository and that workflow is run.

Material for MkDocs reaches end of life on 5 May 2027. The versions are pinned in `build.py`, so the build keeps
working; its successor, Zensical, reads `mkdocs.yml` and can be tried once it is past 0.x.

The four pictures under "What it does" (`assets/*.webp`, 800x533) are generated illustrations of an invented
house (OpenAI image generation, through Codex, 2026-12-31).
