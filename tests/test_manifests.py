"""What the Marketplace and Home Assistant ask of a package, for Sextant and every add-on kept here."""
import ast
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
PACKAGES = [ROOT / "custom_components" / "sextant", *sorted(ROOT.glob("addons/*/custom_components/*/"))]
PLATFORMS = ("binary_sensor", "button", "device_tracker", "sensor", "switch")
FILES = [p / f"{name}.py" for p in PACKAGES for name in PLATFORMS if (p / f"{name}.py").exists()]
# Not pinned: Home Assistant fixes numpy at its own version in every install, and refuses another.
HOME_ASSISTANT_PINS = {"numpy"}
LIBRARIES = {"numpy", "shapely"}


def manifest(package):
    return json.loads((package / "manifest.json").read_text())


def test_every_package_is_looked_at():
    assert len(PACKAGES) == 10 and len(FILES) == 10


@pytest.mark.parametrize("package", PACKAGES, ids=lambda p: p.name)
def test_the_manifest(package):
    data = manifest(package)
    assert list(data) == ["domain", "name", *sorted(set(data) - {"domain", "name"})]
    assert data["single_config_entry"] is True
    categories = data["categories"]
    assert 1 <= len(categories) <= 3 and len(set(categories)) == len(categories)
    assert all(re.fullmatch(r"[a-z_]+(\.[a-z_]+)?", c) for c in categories)
    for requirement in data.get("requirements", []):
        name = re.match(r"[a-z0-9_]+", requirement)[0]
        assert ("==" in requirement) == (name not in HOME_ASSISTANT_PINS), requirement


@pytest.mark.parametrize("package", PACKAGES, ids=lambda p: p.name)
def test_every_library_imported_is_listed(package):
    """Home Assistant does not always have them, not even numpy: a plain install has neither."""
    imported = set()
    for path in package.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                imported |= {a.name.partition(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and not node.level:
                imported.add(node.module.partition(".")[0])
    known = set(sys.stdlib_module_names) | {"homeassistant", "voluptuous", "aiohttp", "custom_components"}
    listed = {re.match(r"[a-z0-9_]+", r)[0] for r in manifest(package).get("requirements", [])}
    assert imported - known == listed <= LIBRARIES


def test_the_packages_and_the_tests_use_one_version_of_a_library():
    # Two pins of one library would undo each other's install at every start.
    pins = {r for p in PACKAGES for r in manifest(p).get("requirements", [])}
    assert len({re.match(r"[a-z0-9_]+", r)[0] for r in pins}) == len(pins)
    assert pins <= set((ROOT / "requirements_test.txt").read_text().split())


@pytest.mark.parametrize("path", FILES, ids=lambda p: f"{p.parent.name}/{p.stem}")
def test_a_platform_does_not_limit_parallel_updates(path):
    values = [node.value.value for node in ast.parse(path.read_text()).body
              if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "PARALLEL_UPDATES"]
    assert values == [0]
