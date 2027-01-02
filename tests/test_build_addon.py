"""The add-on's install tree (tools/build_addon.sh), and publishing it (tools/publish_addon.sh and the workflows)."""
import json
import os
import re
import shutil
import subprocess
import sys
import textwrap
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
ADDON = "pitterpatter_pets_toybox"
SOURCE = REPO / "addons" / ADDON
ADDONS = (ADDON, "pitterpatter_calibration", "pitterpatter_vacuums", "pitterpatter_lab", "pitterpatter_radar", "pitterpatter_wifi", "pitterpatter_people", "pitterpatter_people_apple",
          "pitterpatter_pets")


def min_pitterpatter(addon):
    return re.search(r'^MIN_PITTERPATTER = "(.+)"$', (REPO / "addons" / addon / "custom_components" / addon / "const.py").read_text(), re.M)[1]


MIN_PITTERPATTER = min_pitterpatter(ADDON)
# Never below an add-on's own minimum, which the build refuses.
VERSION = max("2026.12.27.1", *map(min_pitterpatter, ADDONS), key=lambda v: [int(n) for n in v.split(".")])
RELEASE = REPO / ".github/workflows/release.yaml"
PUBLISH, VALIDATE = (SOURCE / ".github/workflows" / name for name in ("publish.yaml", "validate.yaml"))   # the install repository's


def build(domain, version, out):
    return subprocess.run(["tools/build_addon.sh", domain, version, str(out)], cwd=REPO, capture_output=True, text=True)


@pytest.mark.parametrize(("addon", "name"), [(ADDON, "PitterPatter: Pets Toybox"), ("pitterpatter_calibration", "PitterPatter: Calibration"),
                                              ("pitterpatter_vacuums", "PitterPatter: Vacuums"), ("pitterpatter_lab", "PitterPatter: Lab"),
                                              ("pitterpatter_radar", "PitterPatter: Radar"), ("pitterpatter_wifi", "PitterPatter: Wi-Fi"),
                                              ("pitterpatter_people", "PitterPatter: People"), ("pitterpatter_people_apple", "PitterPatter: Apple Devices"),
                                              ("pitterpatter_pets", "PitterPatter: Pets")])
def test_the_built_tree_is_what_the_marketplace_needs(tmp_path, addon, name):
    minimum = min_pitterpatter(addon)
    done = build(addon, VERSION, tmp_path / "tree")
    assert done.returncode == 0, done.stderr
    tree = tmp_path / "tree"
    manifest = json.loads((tree / "custom_components" / addon / "manifest.json").read_text())
    # Stamped: browsers keep the add-on's module for a month under a path that changes only with this version.
    assert manifest["version"] == VERSION
    assert {p.name for p in tree.iterdir()} == {"custom_components", "hacs.json", "README.md", "LICENSE"}   # no tests, no .github
    assert [p.name for p in (tree / "custom_components").iterdir()] == [addon]
    assert not list(tree.rglob("__pycache__"))
    with zipfile.ZipFile(tmp_path / f"{addon}.zip") as made:
        names = [n for n in made.namelist() if not n.endswith("/")]
        assert json.loads(made.read("manifest.json"))["version"] == VERSION
    package = tree / "custom_components" / addon
    assert sorted(names) == sorted(str(p.relative_to(package)) for p in package.rglob("*") if p.is_file())
    assert "brand/icon.png" in names   # the Marketplace's check wants it
    assert json.loads((tree / "hacs.json").read_text()) == {
        "name": name, "zip_release": True, "filename": f"{addon}.zip", "homeassistant": "2026.10.0"}
    readme = (tree / "README.md").read_text()
    assert f"PitterPatter {minimum} or later" in readme and "@MIN_PITTERPATTER@" not in readme


@pytest.mark.parametrize(("domain", "version"), [
    ("../pitterpatter", VERSION), ("a;b", VERSION), ("", VERSION), ("no_such_addon", VERSION), (f"{ADDON}\nx", VERSION),
    (ADDON, "1.0$(id)"), (ADDON, "1"), (ADDON, f"v{VERSION}"), (ADDON, f"{VERSION}\nx"), (ADDON, ""),
])
def test_a_domain_or_version_that_is_not_one_is_refused(tmp_path, domain, version):
    assert build(domain, version, tmp_path / "tree").returncode != 0
    assert not list(tmp_path.iterdir())


def test_a_minimum_from_the_future_is_refused(tmp_path):
    done = build(ADDON, "2026.9.30.12", tmp_path / "tree")   # lower by number, higher as text
    assert done.returncode != 0
    assert "2026.9.30.12" in done.stderr and MIN_PITTERPATTER in done.stderr
    assert not list(tmp_path.iterdir())


def test_an_existing_folder_is_refused(tmp_path):
    (tmp_path / "tree").mkdir()
    assert build(ADDON, VERSION, tmp_path / "tree").returncode != 0


def run_blocks(text):
    """The scripts in a workflow. The test requirements have no YAML parser, so these tests read workflows as text."""
    found = []
    for match in re.finditer(r"^( *)(- )?run: *(.*)\n", text, re.M):
        depth = len(match[1]) + len(match[2] or "")
        block = re.match(rf"(?: {{{depth + 1},}}.*\n|\s*\n)*", text[match.end():])[0]
        found.append(textwrap.dedent(block) if match[3][:1] in ("|", ">", "") else match[3])
    return found


@pytest.mark.parametrize("marker", ["|", "|-", ">", "|  # note", ""])
def test_a_script_is_read_whatever_marks_its_start(marker):
    assert run_blocks(f"      - run: {marker}\n          echo ${{{{ inputs.ref }}}}\n      - uses: x\n") == ["echo ${{ inputs.ref }}\n"]


@pytest.mark.parametrize("path", [PUBLISH, VALIDATE, RELEASE], ids=lambda p: p.name)
def test_the_workflows_are_hardened(path):
    text = path.read_text()
    assert "pull_request_target" not in text and "environment:" not in text
    assert "secrets" not in text   # the built-in token is github.token
    assert "\npermissions:\n  contents: read\n" in text
    # Writing is for one job each: the one that attaches pitterpatter.zip, and the one that publishes.
    assert re.findall(r"^ +([\w-]+: write)\b", text, re.M) == ([] if path == VALIDATE else ["contents: write"])
    assert len(run_blocks(text)) == len(re.findall(r"[^\w-]run:", text))
    for script in run_blocks(text):
        assert script.strip() and "${{" not in script, script
    for used in re.findall(r"uses: *(\S+)", text):
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}|\./\.github/workflows/validate\.yaml", used), used


def jobs(path):
    parts = re.split(r"^  ([\w-]+):\n", path.read_text().split("\njobs:\n")[1], flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


def test_pitterpatters_release_publishes_only_its_own_zip():
    assert list(jobs(RELEASE)) == ["release-zip"]
    assert not (REPO / ".github/workflows/publish-addon.yaml").exists()


def test_only_the_publish_from_a_release_tag_can_write():
    """A dry run runs the scripts of whatever ref it was given, so nothing in its job may have a token that writes."""
    found = jobs(PUBLISH)
    assert list(found) == ["choose", "dry-run", "publish", "validate"]
    assert [name for name, job in found.items() if "contents: write" in job] == ["publish"]
    assert "if: ${{ inputs.dry_run }}\n" in found["dry-run"] and "if: ${{ !inputs.dry_run && needs.choose.outputs.ref }}\n" in found["publish"]
    assert "GH_TOKEN" not in found["dry-run"] and '"$REF" install --dry-run\n' in found["dry-run"]
    # The commit that was approved, not a name that can move between the two jobs.
    assert "ref: ${{ needs.choose.outputs.commit }} " in found["publish"] and "ref: ${{ needs.choose.outputs.ref }}" not in found["publish"]
    assert "COMMIT: ${{ needs.choose.outputs.commit }}\n" in found["publish"] and '"$REF" install "$COMMIT"\n' in found["publish"]
    checkouts = PUBLISH.read_text().count("uses: actions/checkout@")
    assert checkouts == PUBLISH.read_text().count("persist-credentials: false\n") == 4


def test_what_was_published_is_validated():
    """A push made with the built-in token starts no workflow, and a called one checks out the commit before the push."""
    job = jobs(PUBLISH)["validate"]
    assert "uses: ./.github/workflows/validate.yaml\n" in job and "ref: ${{ needs.publish.outputs.commit }}\n" in job
    assert VALIDATE.read_text().count("ref: ${{ inputs.ref }}") == VALIDATE.read_text().count("uses: actions/checkout@") == 2


def test_a_publish_waits_for_the_one_before_it():
    # A dry run has a group of its own: as the newest in line it could take a waiting publish's place.
    assert ("\nconcurrency:\n  group: ${{ inputs.dry_run && github.run_id || 'publish' }}"
            "\n  cancel-in-progress: false\n") in PUBLISH.read_text()


def test_every_addon_publishes_itself():
    for addon in (p for p in (REPO / "addons").iterdir() if p.is_dir()):
        text = (addon / ".github/workflows/publish.yaml").read_text()
        assert re.findall(r"tools/publish_addon\.sh (\w+)", text) == [addon.name] * 2


@pytest.mark.parametrize("addon", ADDONS)
def test_the_brand_images_are_the_cores(addon):
    mine, cores = ({p.name: p.read_bytes() for p in (package / "brand").glob("*")}
                   for package in (REPO / "addons" / addon / "custom_components" / addon, REPO / "custom_components/pitterpatter"))
    assert "icon.png" in mine and mine == cores


def test_only_what_git_tracks_is_built(tmp_path):
    """Built by hand, whatever lies in the add-on's folder would be published with it."""
    repo = tmp_path / "repo"
    ignored = shutil.ignore_patterns("__pycache__", ".pytest_cache")
    for part in ("addons", "tools"):
        shutil.copytree(REPO / part, repo / part, ignore=ignored)
    shutil.copy(REPO / "LICENSE", repo)
    for args in (["init", "-q"], ["add", "-A"]):
        subprocess.run(["git", *args], cwd=repo, check=True)
    package = repo / "addons" / ADDON / "custom_components" / ADDON
    (package / ".env").write_text("SECRET=1")
    (package / "notes.txt").write_text("mine")
    (package / "frontend/scratch.js").write_text("mine")
    (package / "__pycache__").mkdir()
    (package / "__pycache__/x.pyc").write_text("")
    (repo / "addons" / ADDON / ".env").write_text("SECRET=1")
    done = subprocess.run(["tools/build_addon.sh", ADDON, VERSION, str(tmp_path / "tree")], cwd=repo, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    built = {str(p.relative_to(tmp_path / "tree")) for p in (tmp_path / "tree").rglob("*") if p.is_file()}
    tracked = subprocess.run(["git", "ls-files", "custom_components"], cwd=repo / "addons" / ADDON, check=True, capture_output=True, text=True)
    assert built == {*tracked.stdout.split(), "hacs.json", "LICENSE", "README.md"}
    with zipfile.ZipFile(tmp_path / f"{ADDON}.zip") as made:
        assert not {".env", "notes.txt", "frontend/scratch.js"} & set(made.namelist())


# GitHub's releases, as the scripts see them through gh. `stop` names the step after which everything breaks off.
GH = r'''
import json, pathlib, shutil, subprocess, sys
root, args = pathlib.Path(ROOT), sys.argv[1:]
with (root / "gh.log").open("a") as log:
    print(*args, file=log)
stop = (root / "stop").read_text() if (root / "stop").exists() else ""
mine = json.loads((root / "releases.json").read_text())
option = lambda name: args[args.index(name) + 1] if name in args else None
git = lambda *a: subprocess.run(["git", f"--git-dir={root}/pitterpatter-pets-toybox.git", *a], check=True)

def answer(data):   # through the caller's own --jq
    sys.exit(subprocess.run(["jq", "-r", option("--jq")], input=json.dumps(data), text=True).returncode)

def save(step):
    (root / "releases.json").write_text(json.dumps(mine))
    if stop == step:
        sys.exit(1)

def upload(release, path):
    release["assets"] = [{"name": pathlib.Path(path).name, "state": "starter"}]
    save("half an upload")
    shutil.copy(path, root / "asset.zip")
    release["assets"][0]["state"] = "uploaded"
    save("upload")

def mark():   # left alone when the caller does not say
    for value in ("true", "false"):
        if f"--prerelease={value}" in args:
            release["prerelease"] = value == "true"
    if "--latest" in args:   # GitHub leaves it on the older full one when a pre-release is made full without this
        release["latest"] = True

def publish(release, target):
    release["draft"] = False
    if not (root / "pitterpatter-pets-toybox.git/refs/tags" / release["tag_name"]).exists():
        git("tag", release["tag_name"], target)
    save("publish")

if args[:2] == ["release", "create"]:
    if stop == "push":
        sys.exit(1)
    release = {"tag_name": args[2], "draft": True, "prerelease": False, "assets": []}
    mark()
    mine.append(release)
    save("draft")
    upload(release, args[3])
    publish(release, option("--target"))
elif args[:2] in (["release", "upload"], ["release", "edit"]):
    release = next(r for r in mine if r["tag_name"] == args[2])
    if args[1] == "upload":
        assert "--clobber" in args or not release["assets"]
        upload(release, args[3])
    else:
        mark()
        publish(release, option("--target")) if "--draft=false" in args else save("mark")
elif args[:2] == ["release", "view"]:
    answer(json.loads((root / "release.json").read_text()))
elif args[0] == "api":
    path = next(a for a in args[1:] if a.startswith("repos/"))
    if path == "repos/davidcoulson/pitterpatter/releases/latest":
        answer(json.loads((root / "latest.json").read_text()))
    elif path.startswith("repos/davidcoulson/pitterpatter/commits/tags/"):
        tag = path.removeprefix("repos/davidcoulson/pitterpatter/commits/")
        found = subprocess.run(["git", "-C", root / "pitterpatter", "rev-parse", f"refs/{tag}^{{commit}}"], capture_output=True, text=True)
        answer({"sha": found.stdout.strip()})
    elif path.startswith("repos/davidcoulson/pitterpatter/contents/"):
        folder, _, ref = path.removeprefix("repos/davidcoulson/pitterpatter/contents/").partition("?ref=")
        found = subprocess.run(["git", "-C", root / "pitterpatter", "cat-file", "-e", f"{ref}:{folder}"], capture_output=True)
        sys.exit("gh: Not Found (HTTP 404)" if found.returncode else 0)
    elif path.startswith("repos/davidcoulson/pitterpatter-pets-toybox/releases"):
        page = path.partition("per_page=")[2]
        answer(mine[::-1][:int(page)] if page else mine)
    else:
        sys.exit(1)
'''


class _Publisher:
    """The real scripts, with a local install repository, a local PitterPatter and a stand-in for gh."""

    def __init__(self, tmp_path):
        self.root, self.remote, self.work = tmp_path, tmp_path / "pitterpatter-pets-toybox.git", tmp_path / "work"
        (tmp_path / "bin").mkdir()
        (tmp_path / "bin/gh").write_text(f"#!{sys.executable}\nROOT = {str(tmp_path)!r}\n{GH}")
        self.releases([])
        (tmp_path / "bin/gh").chmod(0o755)
        (tmp_path / "gh.log").write_text("")
        self.pitterpatter_release()
        self.env = {**os.environ, "PATH": f"{tmp_path}/bin:{os.environ['PATH']}", "HOME": str(tmp_path),
                    "GIT_CONFIG_GLOBAL": str(tmp_path / "gitconfig"), "GH_TOKEN": TOKEN}
        self.env.pop("GITHUB_OUTPUT", None)
        for name, value in (("init.defaultBranch", "main"), ("user.name", "t"), ("user.email", "t@example.com"),
                            (f"url.file://{tmp_path}/.insteadOf", "https://github.com/davidcoulson/")):
            self.git("config", "--global", name, value)
        self.pitterpatter = tmp_path / "pitterpatter"
        shutil.copytree(SOURCE, self.pitterpatter / "addons" / ADDON, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        (self.pitterpatter / "tools").mkdir()
        for path in ("LICENSE", "tools/build_addon.sh", "tools/publish_addon.sh"):
            shutil.copy(REPO / path, self.pitterpatter / path)
        assert shutil.which("gh", path=self.env["PATH"]) == str(tmp_path / "bin/gh")   # never the real one
        # Old, so that these tests can use any version whatever the add-on needs today.
        const = self.pitterpatter / CODE / "const.py"
        const.write_text(const.read_text().replace(f'"{MIN_PITTERPATTER}"', '"2026.1.1.1"'))
        self.git("init", "-q", cwd=self.pitterpatter)
        self.change("README.md")

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.root, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def pitterpatter_release(self, draft=False, pre=False):
        (self.root / "release.json").write_text(json.dumps({"isDraft": draft, "isPrerelease": pre}))

    def releases(self, releases=None):
        """The install repository's releases: set them, or read them."""
        if releases is not None:
            (self.root / "releases.json").write_text(json.dumps(releases))
        return json.loads((self.root / "releases.json").read_text())

    def stop(self, step=""):
        (self.root / "stop").write_text(step)

    def change(self, *paths):
        """A commit in PitterPatter that changes these files. A comment, as one of them is the build script."""
        for path in paths:
            with (self.pitterpatter / path).open("a") as file:
                file.write("\n# changed\n")
        self.git("add", "-A", cwd=self.pitterpatter)
        self.git("commit", "-qm", "change", cwd=self.pitterpatter)

    def make_install_repository(self, *tags, manifest=None, message="seed"):
        self.git("init", "-q", "--bare", str(self.remote))
        self.git("clone", "-q", str(self.remote), "seed")
        seed = self.root / "seed"
        (seed / ".github/workflows").mkdir(parents=True)
        (seed / ".github/workflows/kept.yaml").write_text("theirs")
        if tags or manifest:
            (seed / "stale").write_text("old")
        if manifest:
            path = seed / "custom_components" / ADDON / "manifest.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"version": manifest}))
        self.git("add", "-A", cwd=seed)
        self.git("commit", "-qm", message, cwd=seed)
        for tag in tags:
            self.git("tag", tag, cwd=seed)
        self.git("push", "-q", "--tags", "origin", "HEAD", cwd=seed)
        self.seeded = self.state()

    def state(self):
        """The install repository's branches and tags."""
        return self.git("for-each-ref", "--format=%(refname) %(objectname)", cwd=self.remote)

    def script(self, ref, *args, **env):
        """The script as the workflow runs it: in an empty folder, on a fresh clone of the install repository."""
        shutil.rmtree(self.work, ignore_errors=True)
        self.work.mkdir()
        self.git("clone", "-q", "https://github.com/davidcoulson/pitterpatter-pets-toybox.git", "install", cwd=self.work)
        args = args or [self.git("rev-parse", "HEAD", cwd=self.pitterpatter)]   # a real publish names the approved commit
        done = subprocess.run([str(self.pitterpatter / "tools/publish_addon.sh"), ADDON, ref, "install", *args], cwd=self.work,
                              env={**self.env, **env}, capture_output=True, text=True)
        assert TOKEN not in done.stdout + done.stderr + (self.root / "gh.log").read_text()
        return done

    def commit_workflow(self):
        """The owner copies a workflow file by hand."""
        self.git("clone", "-q", str(self.remote), "by-hand")
        (self.root / "by-hand/.github/workflows/new.yaml").write_text("new")
        self.git("add", "-A", cwd=self.root / "by-hand")
        self.git("commit", "-qm", "workflow", cwd=self.root / "by-hand")
        self.git("push", "-q", cwd=self.root / "by-hand")

    def publish(self, version, **env):
        """A PitterPatter release of this version, and then the real publish of it."""
        if version not in self.git("tag", cwd=self.pitterpatter).split():
            self.git("tag", version, cwd=self.pitterpatter)
        self.git("checkout", "-q", version, cwd=self.pitterpatter)
        done = self.script(version, **env)
        self.git("checkout", "-q", "-", cwd=self.pitterpatter)
        return done

    def choose(self, ref, dry_run="false"):
        """The workflow's own first step, and what it hands on."""
        output = self.root / "output"
        output.write_text("")
        done = subprocess.run(["bash", "-e", "-c", run_blocks(PUBLISH.read_text())[0]], cwd=self.root, capture_output=True, text=True,
                              env={**self.env, "REF": ref, "DRY_RUN": dry_run, "GITHUB_REPOSITORY": "davidcoulson/pitterpatter-pets-toybox",
                                   "GITHUB_OUTPUT": str(output)})
        return done, output.read_text()

    def pre(self):
        """The versions whose release is marked a pre-release."""
        return [r["tag_name"] for r in self.releases() if r.get("prerelease")]

    def files(self):
        return self.git("ls-tree", "-r", "--name-only", "HEAD", cwd=self.remote).splitlines()

    def released(self):
        """The versions with a published release that has its zip."""
        return [r["tag_name"] for r in self.releases() if not r["draft"] and [a["state"] for a in r["assets"]] == ["uploaded"]]

    def built(self):
        """What a publish must leave in the install repository."""
        code = self.git("ls-files", "custom_components", cwd=self.pitterpatter / "addons" / ADDON).splitlines()
        return sorted([".github/workflows/kept.yaml", "LICENSE", "README.md", "hacs.json", *code])


TOKEN = "the-built-in-token"
CODE = f"addons/{ADDON}/custom_components/{ADDON}"


@pytest.fixture
def publisher(tmp_path):
    return _Publisher(tmp_path)


@pytest.mark.parametrize(("version", "tags", "newest"), [
    ("2026.12.10.1", [], None),   # the first publish: there is only .github/workflows
    ("2026.12.10.1", ["2026.12.9.1", "nightly"], None),
    ("2026.12.9.1", ["2026.12.10.1", "2026.12.8.1"], "2026.12.10.1"),   # lower by number, higher as text
    ("2026.12.10.1", ["2026.12.10.1"], "2026.12.10.1"),
])
def test_only_a_newer_version_is_pushed(publisher, version, tags, newest):
    publisher.make_install_repository(*tags)
    github = publisher.git("rev-parse", "HEAD:.github", cwd=publisher.remote)
    done = publisher.publish(version)
    if newest is None:
        assert done.returncode == 0, done.stderr
        assert publisher.files() == publisher.built() and publisher.released() == [version]
        manifest = publisher.git("show", f"{version}:custom_components/{ADDON}/manifest.json", cwd=publisher.remote)
        assert json.loads(manifest)["version"] == version
    else:
        assert done.returncode != 0
        assert f"{version} is not newer than {newest}" in done.stderr
        assert publisher.state() == publisher.seeded and publisher.released() == []
    assert publisher.git("rev-parse", "HEAD:.github", cwd=publisher.remote) == github


def test_a_manifest_without_a_version_stops_nothing(publisher):
    publisher.make_install_repository(manifest="none")
    assert publisher.publish("2026.12.10.1").returncode == 0


def test_a_publish_names_the_commit_it_was_built_from(publisher):
    publisher.make_install_repository()
    output = publisher.root / "output"
    publisher.git("tag", "2026.12.10.1", cwd=publisher.pitterpatter)
    assert publisher.script("2026.12.10.1", GITHUB_OUTPUT=str(output)).returncode == 0
    made = publisher.git("log", "-1", "--format=%s|%(trailers:key=Source-Commit,valueonly,separator=)|%an <%ae>", cwd=publisher.remote)
    assert made == (f"PitterPatter 2026.12.10.1|{publisher.git('rev-parse', 'HEAD', cwd=publisher.pitterpatter)}"
                    "|github-actions[bot] <41898282+github-actions[bot]@users.noreply.github.com>")
    # The workflow validates this commit.
    assert output.read_text() == f"commit={publisher.git('rev-parse', 'HEAD', cwd=publisher.remote)}\n"


STEPS = ["push", "tag", "draft", "half an upload", "upload", "publish"]


def interrupted(publisher, version, step):
    """A publish that breaks off after this step."""
    publisher.stop("push" if step == "tag" else step)
    assert publisher.publish(version).returncode != 0
    publisher.stop()
    if step == "tag":
        publisher.git("tag", version, "main", cwd=publisher.remote)


def complete(publisher, version, commit):
    assert publisher.released()[-1] == version and len(publisher.releases()) == len(publisher.released())
    assert publisher.git("rev-parse", version, cwd=publisher.remote) == commit
    with zipfile.ZipFile(publisher.root / "asset.zip") as made:
        assert json.loads(made.read("manifest.json"))["version"] == version
        code = f"custom_components/{ADDON}/"
        assert {n for n in made.namelist() if not n.endswith("/")} == {
            f.removeprefix(code) for f in publisher.files() if f.startswith(code)}


@pytest.mark.parametrize("later", [False, True], ids=["the same release", "a later release"])
@pytest.mark.parametrize("step", STEPS)
def test_an_interrupted_publish_is_finished(publisher, step, later):
    publisher.make_install_repository()
    interrupted(publisher, "2026.12.10.1", step)
    made = publisher.git("rev-parse", "main", cwd=publisher.remote)
    if later:   # which changed nothing in the add-on
        publisher.change("README.md")
    # A workflow file copied in between must not become the released commit.
    publisher.commit_workflow()
    head = publisher.git("rev-parse", "main", cwd=publisher.remote)
    output = publisher.root / "output"
    done = publisher.publish("2026.12.11.1" if later else "2026.12.10.1", GITHUB_OUTPUT=str(output))
    assert done.returncode == 0, done.stderr
    complete(publisher, "2026.12.10.1", made)
    assert publisher.git("rev-parse", "main", cwd=publisher.remote) == head, "nothing to push again"
    assert output.read_text() == f"commit={made}\n"


@pytest.mark.parametrize("assets", [[], [{"name": f"{ADDON}.zip", "state": "starter"}]], ids=["none", "half an upload"])
def test_a_published_release_without_its_zip_is_repaired(publisher, assets):
    publisher.make_install_repository()
    assert publisher.publish("2026.12.10.1").returncode == 0
    made = publisher.git("rev-parse", "main", cwd=publisher.remote)
    publisher.releases([{"tag_name": "2026.12.10.1", "draft": False, "assets": assets}])
    (publisher.root / "asset.zip").unlink()
    assert publisher.publish("2026.12.10.1").returncode == 0
    complete(publisher, "2026.12.10.1", made)


def test_what_is_published_already_is_validated_again(publisher):
    publisher.make_install_repository()
    output = publisher.root / "output"
    assert publisher.publish("2026.12.10.1").returncode == 0
    assert publisher.publish("2026.12.10.1", GITHUB_OUTPUT=str(output)).returncode == 0
    assert output.read_text() == f"commit={publisher.git('rev-parse', 'main', cwd=publisher.remote)}\n"


@pytest.mark.parametrize("step", STEPS)
def test_a_change_reverted_after_an_interrupted_publish_does_not_stay(publisher, step):
    """The add-on equals its last release again, but main holds what was pushed between."""
    publisher.make_install_repository()
    assert publisher.publish("2026.12.1.1").returncode == 0
    code = publisher.pitterpatter / CODE / "const.py"
    before = code.read_text()
    publisher.change(f"{CODE}/const.py")
    interrupted(publisher, "2026.12.2.1", step)
    code.write_text(before)
    publisher.change("README.md")
    assert publisher.publish("2026.12.3.1").returncode == 0
    assert publisher.released()[-1] == "2026.12.3.1"
    assert publisher.git("show", f"main:custom_components/{ADDON}/const.py", cwd=publisher.remote) == before.strip()


def test_an_interrupted_publish_is_not_overtaken_by_an_older_one(publisher):
    publisher.make_install_repository("2026.12.8.1")
    publisher.git("tag", "2026.12.9.1", cwd=publisher.pitterpatter)
    publisher.change(f"{CODE}/const.py")
    interrupted(publisher, "2026.12.10.1", "push")
    before = publisher.state()
    done = publisher.publish("2026.12.9.1")   # newer than every tag, older than what was pushed
    assert done.returncode != 0 and "2026.12.9.1 is older than 2026.12.10.1" in done.stderr
    assert publisher.released() == [] and publisher.state() == before


def test_a_tag_on_another_commit_is_not_released(publisher):
    publisher.make_install_repository()
    seed = publisher.git("rev-parse", "main", cwd=publisher.remote)
    interrupted(publisher, "2026.12.10.1", "push")
    publisher.git("tag", "2026.12.10.1", seed, cwd=publisher.remote)
    done = publisher.publish("2026.12.10.1")
    assert done.returncode != 0 and "is not at the commit" in done.stderr
    assert publisher.releases() == []


def test_an_edit_by_hand_does_not_pass_for_the_published_add_on(publisher):
    """Its files are no longer the ones of the commit an earlier message names."""
    publisher.make_install_repository()
    assert publisher.publish("2026.12.1.1").returncode == 0
    publisher.git("clone", "-q", str(publisher.remote), "edit")
    (publisher.root / "edit/README.md").write_text("mine")
    publisher.git("commit", "-qam", "edit", cwd=publisher.root / "edit")
    publisher.git("push", "-q", cwd=publisher.root / "edit")
    assert publisher.publish("2026.12.2.1").returncode == 0
    assert publisher.released()[-1] == "2026.12.2.1" and publisher.files() == publisher.built()


def test_only_a_changed_add_on_is_published(publisher):
    publisher.make_install_repository()
    assert publisher.publish("2026.12.2.1").returncode == 0
    before = publisher.state()
    publisher.change("README.md")
    for version in ("2026.12.2.1", "2026.12.3.1"):   # the daily run without a new release, and with one
        done = publisher.publish(version)
        assert done.returncode == 0 and "has not changed since 2026.12.2.1" in done.stdout, done.stderr
        assert publisher.state() == before and publisher.released() == ["2026.12.2.1"]
    for number, path in enumerate((f"{CODE}/const.py", "LICENSE", "tools/build_addon.sh"), 4):
        publisher.change(path)
        publisher.change("README.md")   # and still when the release after it is the first to be published
        assert publisher.publish(f"2026.12.{number}.1").returncode == 0
        assert publisher.released()[-1] == f"2026.12.{number}.1", path


def test_an_add_on_published_from_elsewhere_is_published_again(publisher):
    """Its recorded commit is not one the release was made from: no comparison says what is in it."""
    publisher.make_install_repository()
    publisher.git("switch", "-qc", "side", cwd=publisher.pitterpatter)
    publisher.change("README.md")
    assert publisher.publish("2026.12.1.1").returncode == 0
    publisher.git("switch", "-q", "main", cwd=publisher.pitterpatter)
    assert publisher.publish("2026.12.2.1").returncode == 0
    assert publisher.released() == ["2026.12.1.1", "2026.12.2.1"]


def refused(publisher, done, reason):
    assert done.returncode != 0 and reason in done.stderr, done.stderr
    assert publisher.state() == publisher.seeded and publisher.released() == []


def test_only_a_published_release_is_published(publisher):
    publisher.make_install_repository()
    commit = publisher.git("rev-parse", "HEAD", cwd=publisher.pitterpatter)
    for ref in ("main", commit, "v2026.12.1.1", "2026.12.1", "3.4.1", "2026.012.1.1", "2026.12.01.1", "2026.12.1.01"):
        refused(publisher, publisher.script(ref), "Only a PitterPatter release tag")
    publisher.git("branch", "2026.12.1.1", cwd=publisher.pitterpatter)   # it looks like a tag
    refused(publisher, publisher.script("2026.12.1.1"), "is not at the tag 2026.12.1.1")
    publisher.git("tag", "2026.12.2.1", cwd=publisher.pitterpatter)
    for pre in (False, True):
        publisher.pitterpatter_release(draft=True, pre=pre)
        refused(publisher, publisher.script("2026.12.2.1"), "not a published PitterPatter release")
    (publisher.root / "release.json").unlink()   # a tag that was never released
    refused(publisher, publisher.script("2026.12.2.1"), "not a published PitterPatter release")
    publisher.pitterpatter_release()
    with (publisher.pitterpatter / "LICENSE").open("a") as file:
        file.write("edited")
    refused(publisher, publisher.script("2026.12.2.1"), "uncommitted changes")
    publisher.git("checkout", "-q", "--", ".", cwd=publisher.pitterpatter)
    publisher.change("README.md")   # the checkout has moved on from the tag
    refused(publisher, publisher.script("2026.12.2.1"), "is not at the tag 2026.12.2.1")


def after_a_full_release(publisher):
    """An install repository with a full release, and a change in the add-on that is in none yet."""
    publisher.make_install_repository()
    assert publisher.publish("2026.12.1.1").returncode == 0
    publisher.change(f"{CODE}/const.py")


def test_a_pre_release_is_published_as_one(publisher):
    after_a_full_release(publisher)
    publisher.pitterpatter_release(pre=True)
    done = publisher.publish("2026.12.2.1")
    assert done.returncode == 0, done.stderr
    assert publisher.released() == ["2026.12.1.1", "2026.12.2.1"] and publisher.pre() == ["2026.12.2.1"]
    complete(publisher, "2026.12.2.1", publisher.git("rev-parse", "main", cwd=publisher.remote))


def test_a_pre_release_leaves_what_a_full_one_published(publisher):
    publisher.make_install_repository()
    assert publisher.publish("2026.12.1.1").returncode == 0
    publisher.change("README.md")
    publisher.pitterpatter_release(pre=True)
    assert publisher.publish("2026.12.2.1").returncode == 0
    assert publisher.released() == ["2026.12.1.1"] and publisher.pre() == []


@pytest.mark.parametrize("before", [[], [("2026.12.1.1", True)], [("2026.11.1.1", False)] + [(f"2026.12.1.{n}", True) for n in range(29)]],
                         ids=["no release", "only a pre-release", "a full one too far back"])
def test_a_pre_release_needs_a_full_one_the_marketplace_sees(publisher, before):
    """Without one among the newest 30 releases the Marketplace gives everybody the main branch."""
    publisher.make_install_repository()
    publisher.releases([{"tag_name": tag, "draft": False, "prerelease": pre, "assets": []} for tag, pre in before])
    publisher.pitterpatter_release(pre=True)
    refused(publisher, publisher.publish("2026.12.2.1"), "has no full release")
    publisher.pitterpatter_release()   # a full one goes there as ever
    assert publisher.publish("2026.12.2.1").returncode == 0
    assert publisher.released() == ["2026.12.2.1"] and "2026.12.2.1" not in publisher.pre()


def with_the_full_one_at(publisher, place):
    """An install repository whose only full release is this far back, behind pre-releases."""
    publisher.make_install_repository()
    zipped = [{"name": f"{ADDON}.zip", "state": "uploaded"}]
    publisher.releases([{"tag_name": f"2026.12.1.{n}", "draft": False, "prerelease": n > 1, "assets": zipped} for n in range(1, place + 1)])
    publisher.pitterpatter_release(pre=True)


@pytest.mark.parametrize("later", [False, True], ids=["the same release", "a later release"])
@pytest.mark.parametrize("step", ["draft", "half an upload", "upload", "publish"])
def test_a_pre_release_that_has_its_place_already_needs_no_other(publisher, step, later):
    with_the_full_one_at(publisher, 29)
    interrupted(publisher, "2026.12.2.1", step)   # the full one is now the 30th
    if later:
        publisher.change("README.md")
    done = publisher.publish("2026.12.3.1" if later else "2026.12.2.1")
    assert done.returncode == 0, done.stderr
    complete(publisher, "2026.12.2.1", publisher.git("rev-parse", "main", cwd=publisher.remote))


@pytest.mark.parametrize("new", [False, True], ids=["finished", "new"])
def test_a_pre_release_never_takes_the_full_ones_place(publisher, new):
    with_the_full_one_at(publisher, 29)
    interrupted(publisher, "2026.12.2.1", "draft" if new else "push")
    if new:   # the draft's place is not one for another version
        publisher.change(f"{CODE}/const.py")
    else:   # pushed, but without a release yet, and one more came
        publisher.releases([*publisher.releases(), {"tag_name": "2026.12.1.30", "draft": False, "prerelease": True, "assets": []}])
    before = publisher.state(), publisher.releases()
    done = publisher.publish("2026.12.3.1" if new else "2026.12.2.1")
    assert done.returncode != 0 and "has no full release" in done.stderr, done.stderr
    assert (publisher.state(), publisher.releases()) == before


@pytest.mark.parametrize("version", ["2026.12.2.1", "2026.12.3.1"], ids=["made full", "a later one"])
def test_a_full_release_makes_the_pre_release_with_the_same_add_on_full(publisher, version):
    """Else people on full releases would never be offered it: there is nothing new to publish."""
    after_a_full_release(publisher)
    publisher.pitterpatter_release(pre=True)
    assert publisher.publish("2026.12.2.1").returncode == 0
    before = publisher.state()
    if version != "2026.12.2.1":
        publisher.change("README.md")
    publisher.pitterpatter_release()
    done = publisher.publish(version)
    assert done.returncode == 0, done.stderr
    assert publisher.released() == ["2026.12.1.1", "2026.12.2.1"] and publisher.pre() == []
    assert [r["tag_name"] for r in publisher.releases() if r.get("latest")] == ["2026.12.2.1"]
    assert publisher.state() == before


@pytest.mark.parametrize("full", [False, True], ids=["by the pre-release", "by a full release"])
@pytest.mark.parametrize("step", STEPS)
def test_an_interrupted_pre_release_is_finished(publisher, step, full):
    after_a_full_release(publisher)
    publisher.pitterpatter_release(pre=True)
    interrupted(publisher, "2026.12.2.1", step)
    publisher.pitterpatter_release(pre=not full)
    done = publisher.publish("2026.12.2.1")
    assert done.returncode == 0, done.stderr
    complete(publisher, "2026.12.2.1", publisher.git("rev-parse", "main", cwd=publisher.remote))
    assert publisher.pre() == ([] if full else ["2026.12.2.1"])


def test_only_the_approved_commit_is_published(publisher):
    """The workflow approves in one job and publishes in another."""
    publisher.make_install_repository()
    publisher.git("tag", "2026.12.2.1", cwd=publisher.pitterpatter)
    approved = publisher.git("rev-parse", "HEAD", cwd=publisher.pitterpatter)
    publisher.change("README.md")
    publisher.git("tag", "-f", "2026.12.2.1", cwd=publisher.pitterpatter)   # moved, and checked out at its new place
    refused(publisher, publisher.script("2026.12.2.1", approved), "not at the approved commit")
    publisher.git("checkout", "-q", approved, cwd=publisher.pitterpatter)   # moved, and checked out where it was
    refused(publisher, publisher.script("2026.12.2.1", approved), "is not at the tag 2026.12.2.1")
    for wrong in ("", "HEAD", "2026.12.2.1", approved[:12]):
        refused(publisher, publisher.script("2026.12.2.1", wrong), "usage")


def test_a_release_without_the_script_is_named(publisher):
    """Older than this way of publishing."""
    (publisher.root / "pitterpatter/tools/publish_addon.sh").unlink()
    for script in run_blocks(PUBLISH.read_text())[1:]:
        done = subprocess.run(["bash", "-e", "-c", script], cwd=publisher.root, env={**publisher.env, "REF": "2026.12.2.1", "COMMIT": "x"},
                              capture_output=True, text=True)
        assert done.returncode == 1
        assert done.stdout == "::error::PitterPatter 2026.12.2.1 predates add-on publishing: it has no tools/publish_addon.sh\n"


def test_an_install_checkout_with_leftovers_is_refused(publisher):
    publisher.make_install_repository()
    publisher.git("tag", "2026.12.2.1", cwd=publisher.pitterpatter)
    approved = publisher.git("rev-parse", "HEAD", cwd=publisher.pitterpatter)
    publisher.script("2026.12.2.1", "--dry-run")
    install = publisher.work / "install"
    shutil.rmtree(publisher.work / "build")
    (install / ".git/info/exclude").write_text("hidden\n")
    for path in ("new", "hidden", ".github/workflows/kept.yaml"):
        (install / path).write_text("edited")
        for last in (approved, "--dry-run"):
            done = subprocess.run([str(publisher.pitterpatter / "tools/publish_addon.sh"), ADDON, "2026.12.2.1", "install", last],
                                  cwd=publisher.work, env=publisher.env, capture_output=True, text=True)
            refused(publisher, done, "The install checkout has files of its own")
        publisher.git("checkout", "-q", "--", ".", cwd=install)
        publisher.git("clean", "-fdqx", cwd=install)


def test_a_workflow_file_that_differs_is_named(publisher):
    publisher.make_install_repository()
    seed = publisher.root / "seed"
    for name in ("publish.yaml", "validate.yaml"):
        shutil.copy(SOURCE / ".github/workflows" / name, seed / ".github/workflows")
    publisher.git("add", "-A", cwd=seed)
    publisher.git("commit", "-qm", "workflows", cwd=seed)
    publisher.git("push", "-q", cwd=seed)
    assert "::warning::" not in publisher.script("main", "--dry-run").stdout
    publisher.change(f"addons/{ADDON}/.github/workflows/validate.yaml")
    done = publisher.publish("2026.12.2.1")
    assert done.returncode == 0, done.stderr
    warned = [line for line in done.stdout.splitlines() if line.startswith("::warning::")]
    assert len(warned) == 1 and f"addons/{ADDON}/.github/workflows/validate.yaml" in warned[0]


def test_a_publish_needs_its_token(publisher):
    publisher.make_install_repository()
    publisher.git("tag", "2026.12.2.1", cwd=publisher.pitterpatter)
    refused(publisher, publisher.script("2026.12.2.1", GH_TOKEN=""), "GH_TOKEN")


def test_a_dry_run_only_builds(publisher):
    publisher.make_install_repository()
    commit = publisher.git("rev-parse", "HEAD", cwd=publisher.pitterpatter)
    publisher.git("tag", "2026.12.2.1", cwd=publisher.pitterpatter)
    for ref in ("main", "feature/some-branch", commit, "2026.12.2.1"):
        done = publisher.script(ref, "--dry-run", GH_TOKEN="")
        assert done.returncode == 0, done.stderr
        assert "would be published" in done.stdout and commit in done.stdout
        tree = publisher.work / "build/tree"   # what the workflow uploads
        assert sorted(str(p.relative_to(tree)) for p in tree.rglob("*") if p.is_file()) == publisher.built()[1:]
        assert (publisher.work / f"build/{ADDON}.zip").is_file()
        assert publisher.git("status", "--porcelain", cwd=publisher.work / "install") == ""
    assert publisher.state() == publisher.seeded
    assert (publisher.root / "gh.log").read_text() == ""   # it asks GitHub nothing, so it needs no token
    assert publisher.publish("2026.12.2.1").returncode == 0
    done = publisher.script("main", "--dry-run")
    assert done.returncode == 0 and "has not changed since 2026.12.2.1" in done.stdout
    assert (publisher.work / "build/tree/hacs.json").is_file()


HOSTILE = ["; touch pwned", "$(touch pwned)", "`touch pwned`", "main\ntouch pwned", "2026.12.1.1\ntouch pwned",
           "2026.12.1.1\n::set-env name=x::y", "-q", "--dry-run", "--upload-pack=touch pwned", "main --dry-run"]


@pytest.mark.parametrize("ref", HOSTILE)
def test_a_hostile_ref_is_refused(publisher, ref):
    publisher.make_install_repository()
    for args in ([], ["--dry-run"]):
        done = publisher.script(ref, *args)
        refused(publisher, done, "not a ref")
        assert "\n::" not in done.stdout + done.stderr   # nor shown: a line of it could be a command to the runner
    for dry_run in ("false", "true"):
        done, output = publisher.choose(ref, dry_run)
        assert done.returncode != 0 and output == "" and "::set-env" not in done.stdout + done.stderr
    assert not list(publisher.root.rglob("pwned"))


def test_a_daily_run_waits_while_a_pre_release_is_ahead(publisher):
    """The newest full release would be refused as older, every day until the next one."""
    (publisher.root / "latest.json").write_text('{"tag_name": "2026.12.9.1"}')
    publisher.git("tag", "2026.12.9.1", cwd=publisher.pitterpatter)
    chosen = f"commit={publisher.git('rev-parse', 'HEAD', cwd=publisher.pitterpatter)}\nref=2026.12.9.1\n"
    full = {"tag_name": "2026.12.8.1", "prerelease": False}
    for newest, output in (("2026.12.10.1", ""), ("2026.12.9.1", chosen), ("2026.12.8.2", chosen)):
        publisher.releases([full, {"tag_name": newest, "prerelease": True}])
        done, out = publisher.choose("")
        assert done.returncode == 0 and out == output, newest
        assert publisher.choose("2026.12.9.1")[1] == chosen   # by its name: the script answers
        assert publisher.choose("", "true")[1] == "ref=2026.12.9.1\n"
    publisher.releases([full, {"tag_name": "2026.12.10.1", "prerelease": False}])
    assert publisher.choose("")[1] == chosen


def test_a_daily_run_waits_while_the_newest_release_is_from_before_the_rename(publisher):
    """That release has the add-on under its old name, and its script refuses the renamed install repository, every day."""
    core = publisher.pitterpatter
    publisher.git("tag", "2026.12.9.1", cwd=core)
    for version, change in (("2026.12.3.1", ("mv", f"addons/{ADDON}", "addons/sextant_pets_toybox")),
                            ("2026.12.4.1", ("rm", "-rq", f"addons/{ADDON}"))):          # the second: it is not there at all
        publisher.git(*change, cwd=core)
        publisher.git("commit", "-qm", "another tree", cwd=core)
        publisher.git("tag", version, cwd=core)
        publisher.git("reset", "-q", "--hard", "2026.12.9.1", cwd=core)
    (publisher.root / "latest.json").write_text('{"tag_name": "2026.12.3.1"}')
    done, out = publisher.choose("")
    assert done.returncode == 0 and out == "" and "before it was renamed" in done.stdout
    assert publisher.choose("", "true")[1] == "ref=2026.12.3.1\n"                  # a dry run goes on: the script says why
    assert publisher.choose("2026.12.3.1")[1].endswith("ref=2026.12.3.1\n")      # and so does one asked for by name
    for version in ("2026.12.4.1", "2026.12.9.1"):                              # a release without the add-on is no wait
        (publisher.root / "latest.json").write_text(json.dumps({"tag_name": version}))
        assert publisher.choose("")[1].endswith(f"ref={version}\n")


def test_the_workflow_chooses_the_newest_full_release(publisher):
    (publisher.root / "latest.json").write_text('{"tag_name": "2026.12.5.1"}')
    commits = {}
    for version in ("2026.12.4.1", "2026.12.5.1"):
        publisher.change("README.md")
        publisher.git("tag", "-am", "a tag object", version, cwd=publisher.pitterpatter)
        commits[version] = publisher.git("rev-parse", "HEAD", cwd=publisher.pitterpatter)
    for dry_run in ("", "false"):   # empty on a schedule
        assert publisher.choose("", dry_run)[1] == f"commit={commits['2026.12.5.1']}\nref=2026.12.5.1\n"
    assert publisher.choose("", "true")[1] == "ref=2026.12.5.1\n"
    assert publisher.choose("2026.12.4.1")[1] == f"commit={commits['2026.12.4.1']}\nref=2026.12.4.1\n"
    padded = ("2026.012.4.1", "2026.12.04.1", "2026.12.4.01")   # tags that are there, but not versions as we write them
    for version in padded:
        publisher.git("tag", version, cwd=publisher.pitterpatter)
    for version in ("2026.12.6.1", *padded):   # the first is no tag
        done, output = publisher.choose(version)
        assert done.returncode != 0 and output == "", version
    done, output = publisher.choose("pets-toybox")
    assert done.returncode != 0 and output == ""
    assert publisher.choose("pets-toybox", "true")[1] == "ref=pets-toybox\n"
    publisher.pitterpatter_release(pre=True)   # by its name alone
    assert publisher.choose("2026.12.4.1")[1] == f"commit={commits['2026.12.4.1']}\nref=2026.12.4.1\n"
    publisher.pitterpatter_release(draft=True)   # refused before any of its code runs
    done, output = publisher.choose("2026.12.4.1")
    assert done.returncode != 0 and output == "" and "not a published PitterPatter release" in done.stdout
    assert publisher.choose("2026.12.4.1", "true")[1] == "ref=2026.12.4.1\n"
    (publisher.root / "latest.json").write_text('{"tag_name": "$(touch pwned)"}')
    done, output = publisher.choose("")
    assert done.returncode != 0 and output == "" and not list(publisher.root.rglob("pwned"))


@pytest.mark.parametrize("trailer", ["$(touch pwned)", "`touch pwned`", "--output=pwned", "HEAD", "0" * 40, "abc1234"])
def test_hostile_history_in_the_install_repository_is_only_text(publisher, trailer):
    tag = "v$(touch${IFS}pwned)"
    publisher.make_install_repository("2026.12.1.1", tag, ";id", manifest="2026.12.1.1", message=f"PitterPatter\n\nSource-Commit: {trailer}")
    done = publisher.publish("2026.12.2.1")
    assert done.returncode == 0, done.stderr
    assert publisher.released() == ["2026.12.2.1"]
    assert not list(publisher.root.rglob("pwned"))


def test_a_built_tree_with_workflows_is_refused(publisher):
    publisher.make_install_repository()
    with (publisher.pitterpatter / "tools/build_addon.sh").open("a") as file:
        file.write('\nmkdir -p "$out/.github/workflows"\n')
    publisher.change("README.md")
    refused(publisher, publisher.publish("2026.12.2.1"), "holds .github")


def test_only_the_add_ons_own_repository_is_written(publisher):
    """The publish replaces every file it finds there."""
    publisher.make_install_repository()
    publisher.git("tag", "2026.12.2.1", cwd=publisher.pitterpatter)
    approved = publisher.git("rev-parse", "HEAD", cwd=publisher.pitterpatter)
    publisher.git("remote", "add", "origin", "unset", cwd=publisher.pitterpatter)
    for origin in ("davidcoulson/pitterpatter.git", "someone/pitterpatter-pets-toybox", "davidcoulson/x-pitterpatter-pets-toybox"):
        publisher.git("remote", "set-url", "origin", f"https://github.com/{origin}", cwd=publisher.pitterpatter)
        done = subprocess.run(["tools/publish_addon.sh", ADDON, "2026.12.2.1", ".", approved], cwd=publisher.pitterpatter, env=publisher.env,
                              capture_output=True, text=True)
        refused(publisher, done, "not a checkout of davidcoulson/pitterpatter-pets-toybox")
    assert publisher.git("status", "--porcelain", cwd=publisher.pitterpatter) == ""


def test_the_brand_images_are_the_sizes_home_assistant_wants():
    for path in (REPO / "custom_components/pitterpatter/brand").glob("*.png"):
        head = path.read_bytes()[16:24]
        width, height = int.from_bytes(head[:4], "big"), int.from_bytes(head[4:], "big")
        x = 2 if "@2x" in path.name else 1
        if "icon" in path.name:
            assert width == height == 256 * x, path.name
        else:
            assert 128 * x <= min(width, height) <= 256 * x, path.name
