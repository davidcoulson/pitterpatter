#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["mkdocs==1.6.1", "mkdocs-material==9.8.3"]
# ///
"""Build the website into website/_build/out:  uv run website/build.py

The landing page is website/index.html; everything under /docs/ is rendered from the repository's docs/, with these
changes made here: the front page is website/home.md, each extra's page is its add-on README, the symptom table opens
row by row and settings tables are marked to stack on phones.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GITHUB = "https://github.com/davidcoulson/pitterpatter"
# Sidebar order, by page name, so it holds whichever folder a page is in. Unlisted pages go under "More".
NAV = {
    "Start": "install getting-started hardware compared from-sextant",
    "Use": "live edit things proxies bermuda voice",
    "Automate": "recipes occupancy automation",
    "Fix": "something-is-wrong",
    "Expert": "tuning positioning",
    "Extras": "calibration lab people people-apple pets pets-toybox radar vacuums wifi",
}
# Notes for people working on the code stay on GitHub, not on the public site.
PRIVATE = ("contributing/", "superpowers/", "development.md")
# docs/**/*.png and img/screenshots show a real floor plan: only drawn diagrams are published.
PUBLISHED = {".md", ".svg", ".yaml"}
LINK = re.compile(r"(!?)\[((?:[^\[\]]|\[[^\]]*\])*)\]\(([^)\s]+)\)")
RASTER = re.compile(r"\.(png|jpe?g|gif|webp)$", re.I)
LINKED_IMAGE = re.compile(r"\[!\[([^\]]*)\]\(([^)\s]+)\)\]\(([^)\s]+)\)")
REMOTE_MEDIA = re.compile(r"""<(?:img|source|video)\b[^>]*?(?:src|srcset|poster)=["']((?:https?:)?//[^"']*)""", re.I)


def pages(docs: Path) -> list[str]:
    """Paths under docs/ that the site publishes."""
    found = (p.relative_to(docs).as_posix() for p in docs.rglob("*") if p.suffix in PUBLISHED)
    return sorted(p for p in found if not p.startswith(PRIVATE))


def rewrite(text: str, page: str, published: set[str], root: Path) -> str:
    """Point links that leave the site at GitHub, and drop screenshots (they show a real floor plan)."""
    here = root / "docs" / page

    def link(m: re.Match) -> str:
        bang, label, url = m.groups()
        path, _, anchor = url.partition("#")
        if bang and RASTER.search(path.partition("?")[0]):
            return ""
        if re.match(r"[a-z]+:|#", url):
            return m.group(0)
        target = Path(os.path.normpath(here.parent / path))
        docs = root / "docs"
        if target.is_relative_to(docs) and target.relative_to(docs).as_posix() in published:
            return m.group(0)
        # A link to nothing is left as written, so the strict build fails on it.
        if not target.is_relative_to(root) or not target.exists():
            return m.group(0)
        kind = "tree" if target.is_dir() else "blob"
        anchor = f"#{anchor}" if anchor else ""
        return f"{bang}[{label}]({GITHUB}/{kind}/main/{target.relative_to(root).as_posix()}{anchor})"

    def linked(m: re.Match) -> str:
        label, src, url = m.groups()
        if RASTER.search(src.partition("?")[0]):
            return ""
        # A badge from elsewhere (my.home-assistant.io) becomes a plain link: the site fetches nothing.
        return f"[{label}]({url})" if re.match(r"https?:", src) else m[0]

    text = LINKED_IMAGE.sub(linked, text)
    # An add-on's own repository has its README with the version numbers filled in; here they are @NAME@ placeholders.
    text = re.sub(
        rf"{GITHUB}/blob/main/addons/pitterpatter_(\w+)/README\.md", lambda m: f"{GITHUB}-{m[1].replace('_', '-')}", text
    )
    # The "PitterPatter › Docs › Page" line is navigation for GitHub; the site has its own.
    text = re.sub(r"\A\[PitterPatter\]\([^)]*\) ›.*\n+", "", text)
    return LINK.sub(link, text)


def extra_page(root: Path, page: str, published: set[str]) -> str | None:
    """An extra's docs page is its add-on's README, so the install steps and settings are on the site."""
    m = re.fullmatch(r"extras/([\w-]+)\.md", page)
    if not m or m[1] == "README":
        return None
    name = m[1]
    addon = root / "addons" / f"pitterpatter_{name.replace('-', '_')}"
    if not (addon / "README.md").is_file():
        return None
    text = (addon / "README.md").read_text(encoding="utf-8")
    const = (addon / "custom_components" / addon.name / "const.py").read_text(encoding="utf-8")
    # The add-on repositories' @NAME@ version placeholders; one with no value stops the build.
    def version(v: re.Match) -> str:
        found = re.search(rf'^{v[1]} = "([^"]+)"', const, re.M)
        return found[1] if found else sys.exit(f"{addon.name}/README.md: {v[0]} is not in its const.py")

    text = re.sub(r"@([A-Z_]+)@", version, text)
    title = re.match(r"# (?:PitterPatter: )?(.+)\n", text) or sys.exit(f"{addon.name}/README.md has no '# ' title line")
    text = re.sub(r"\n## Problems and source\n.*?(?=\n## |\Z)", "", text[title.end():], flags=re.S).rstrip()

    def local(link: re.Match) -> str:
        if link[1] not in published:
            return link[0]
        return f"]({os.path.relpath(link[1], 'extras')}{link[2] or ''})"

    text = re.sub(rf"\]\({GITHUB}/blob/main/docs/([^)#\s]+)(#[^)\s]*)?\)", local, text)
    return (
        f"---\ntitle: {title[1]}\n---\n# ![](../site-assets/extra-{name}.svg){{ .pp-icon }} {title[1]}\n{text}\n\n"
        f"## Source and problems\n\n[Source]({GITHUB}-{name}) · [Report a problem]({GITHUB}/issues)\n"
    )


def tap_to_open(text: str) -> str:
    """The symptom table is unreadable as two squeezed columns on a phone: one fold-out per symptom."""

    def fold(m: re.Match) -> str:
        rows = [re.split(r"(?<!\\)\|", line.strip().removeprefix("|").removesuffix("|")) for line in m[1].strip().splitlines()]
        if any(len(r) != 2 for r in rows):
            return m[0]
        return "".join(
            f'<details class="pp-symptom" markdown="1">\n<summary>{what.strip()}</summary>\n\n{look.strip()}\n\n</details>\n'
            for what, look in rows
        )

    text = text.replace("Find your symptom in the table. Each row says where to look.", "Open your symptom to see where to look.")
    return re.sub(r"^\| Symptom \|.*\n\|[-| :]+\n((?:\|.*\n)+)", fold, text, flags=re.M)


def stack_settings(text: str) -> str:
    """Mark the settings tables: docs.css stacks each row on a phone."""
    return re.sub(
        r"^\| (?:Setting|Key) \| Default \|.*\n\|[-| :]+\n(?:\|.*(?:\n|\Z))+",
        lambda m: f'<div class="pp-settings" markdown="1">\n\n{m[0].rstrip()}\n\n</div>\n',
        text,
        flags=re.M,
    )


def nav_of(published: set[str]) -> list:
    by_name = {Path(p).stem: p for p in published if p.endswith(".md") and Path(p).name != "README.md"}
    home = [p for p in published if p == "README.md"]
    nav: list = [{"Overview": p} for p in home]
    for section, names in NAV.items():
        inside = [by_name.pop(n) for n in names.split() if n in by_name]
        if section == "Extras" and "extras/README.md" in published:
            inside.insert(0, "extras/README.md")
        if inside:
            nav.append({section: inside})
    if by_name:
        nav.append({"More": sorted(by_name.values())})
    return nav


def url_of(name: str, published: set[str], fallback: str) -> str:
    """The landing page's address for a docs page, or its GitHub address where this checkout has none."""
    for page in published:
        if page.endswith(".md") and page[:-3] == name or Path(page).name == f"{name}.md":
            return f"docs/{page[:-3].removesuffix('README')}".rstrip("/") + "/"
    return fallback


def landing(html: str, published: set[str]) -> str:
    # Where docs/ is still flat, the symptom table is a section of Getting started.
    table = url_of("getting-started", published, f"{GITHUB}#readme") + "#when-something-is-off"
    html = html.replace("{doc:something-is-wrong}", url_of("something-is-wrong", published, table))
    # The docs front page, never extras/README.md; flat docs may have none.
    html = html.replace("{doc:README}", "docs/" if "README.md" in published else url_of("getting-started", published, GITHUB))
    html = re.sub(r"\{doc:([\w-]+)\}", lambda m: url_of(m[1], published, f"{GITHUB}#readme"), html)
    return re.sub(
        r"\{extra:([\w-]+)\}",
        lambda m: url_of(f"extras/{m[1]}", published, f"{GITHUB}-{m[1]}#readme"),
        html,
    )


def build(root: Path) -> Path:
    work = HERE / "_build"
    shutil.rmtree(work, ignore_errors=True)
    stage, out = work / "stage", work / "out"
    docs = root / "docs"
    published = set(pages(docs))
    for page in published:
        target = stage / page
        target.parent.mkdir(parents=True, exist_ok=True)
        if page.endswith(".md"):
            if page == "README.md" and "start/getting-started.md" in published:
                text = (HERE / "home.md").read_text(encoding="utf-8")
            else:
                text = extra_page(root, page, published) or (docs / page).read_text(encoding="utf-8")
            text = stack_settings(tap_to_open(rewrite(text, page, published, root)))
            target.write_text(text, encoding="utf-8")
        else:
            shutil.copyfile(docs / page, target)
    shutil.copytree(HERE / "assets", stage / "site-assets")
    nav = nav_of(published)
    config = work / "mkdocs.yml"
    # JSON is valid YAML.
    config.write_text(f"INHERIT: ../mkdocs.yml\ndocs_dir: stage\nsite_dir: out/docs\nnav: {json.dumps(nav)}\n")
    env = os.environ | {"NO_MKDOCS_2_WARNING": "1"}
    subprocess.run([sys.executable, "-m", "mkdocs", "build", "--strict", "-f", str(config)], check=True, env=env)
    shutil.copytree(HERE / "assets", out / "assets")
    shutil.copyfile(out / "docs/404.html", out / "404.html")  # GitHub Pages reads only the one at the top
    (out / "index.html").write_text(landing((HERE / "index.html").read_text(encoding="utf-8"), published), encoding="utf-8")
    check(out)
    return out


def check(out: Path) -> None:
    """Every local address on the landing page exists, and no screenshot slipped in."""
    for url in re.findall(r'(?:href|src)="([^"#]+)', (out / "index.html").read_text(encoding="utf-8")):
        if re.match(r"[a-z]+:", url):
            continue
        target = out / url
        if not (target / "index.html" if url.endswith("/") else target).is_file():
            sys.exit(f"landing page links to {url}, which was not built")
    stray = [p for p in out.rglob("*") if RASTER.search(p.name) and "assets" not in p.parts and "site-assets" not in p.parts]
    if stray:
        sys.exit(f"pictures outside website/assets: {stray}")
    for page in out.rglob("*.html"):
        # Any picture from elsewhere, extension or not: a screenshot pasted into GitHub has none.
        remote = REMOTE_MEDIA.search(page.read_text(encoding="utf-8"))
        if remote:
            sys.exit(f"{page.relative_to(out)} shows a picture from elsewhere: {remote[1]}")


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--root", type=Path, default=HERE.parent, help="checkout whose docs/ to render")
    print(f"built {build(args.parse_args().root.resolve())}")
