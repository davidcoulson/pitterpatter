"""website/build.py: what must never be published, and the text it rewrites."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
spec = importlib.util.spec_from_file_location("website_build", ROOT / "website/build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


def test_screenshots_are_dropped_and_badges_become_links():
    text = "![a](shot.png) ![b](https://x.test/p.JPG?raw=1) [![c](s.png)](https://x.test)"
    assert build.rewrite(text, "a.md", set(), ROOT).strip() == ""
    badge = "[![Open it](https://my.home-assistant.io/badges/b.svg)](https://my.home-assistant.io/redirect/x)"
    assert build.rewrite(badge, "a.md", set(), ROOT) == "[Open it](https://my.home-assistant.io/redirect/x)"


@pytest.mark.parametrize("tag", [
    '<img alt="a" src="https://github.com/user-attachments/assets/1234">',
    "<img src='//x.test/shot'>",
    '<video poster="https://x.test/p">',
])
def test_a_picture_from_elsewhere_stops_the_build(tmp_path, tag):
    (tmp_path / "index.html").write_text(tag, encoding="utf-8")
    with pytest.raises(SystemExit):
        build.check(tmp_path)


def test_symptom_row_without_a_closing_pipe_keeps_its_text():
    assert "answer\n" in build.tap_to_open("| Symptom | Look |\n|---|---|\n| what | answer\n")


def test_only_settings_tables_are_marked_to_stack():
    table = "| Setting | Default | What it does |\n|---|---|---|\n| `a` | 1 | b |\n"
    assert build.stack_settings(table).startswith('<div class="pp-settings" markdown="1">')
    assert build.stack_settings("| Extra | What |\n|---|---|\n| a | b |\n").startswith("| Extra")


def test_extras_link_to_their_own_repository_where_the_versions_are_filled_in():
    text = f"[a]({build.GITHUB}/blob/main/addons/pitterpatter_people_apple/README.md#settings)"
    assert build.rewrite(text, "a.md", set(), ROOT) == f"[a]({build.GITHUB}-people-apple#settings)"
    assert build.landing("{extra:people-apple}", set()) == f"{build.GITHUB}-people-apple#readme"
    assert build.landing("{extra:people-apple}", {"extras/people-apple.md"}) == "docs/extras/people-apple/"
