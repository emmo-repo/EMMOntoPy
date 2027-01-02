"""Tests for the `ontokit pages` sub-command.

External tools (ontoconvert, java, keywords) are replaced by fakes, so
these tests neither need Java nor network access.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from ontopy.ontokit import pages

CONFIG = """\
ONTOLOGY_NAME: demo
ONTOLOGY_PREFIX: demo
ONTOLOGY_IRI: https://example.org/demo
GIT_REPOSITORY: owner/demo
GIT_BASE_URL: github.com
BUILD_DIR: build
"""

ONTOLOGY = """\
@prefix : <https://example.org/demo#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .

<https://example.org/demo> a owl:Ontology .

skos:prefLabel a owl:AnnotationProperty .

:MyClass a owl:Class ;
    skos:prefLabel "MyClass"@en .

:hasPart a owl:ObjectProperty ;
    skos:prefLabel "hasPart"@en .
"""


def make_repo(root, dependencies=True):
    """Create a minimal ontology repository in `root`."""
    root.mkdir(parents=True, exist_ok=True)
    (root / ".ontokit_conf.yml").write_text(CONFIG, encoding="utf8")
    (root / "demo.ttl").write_text(ONTOLOGY, encoding="utf8")
    (root / "README.md").write_text("# Demo\n", encoding="utf8")
    if dependencies:
        (root / "demo-dependencies.ttl").write_text(ONTOLOGY, encoding="utf8")


@pytest.fixture(name="commands")
def fixture_commands(monkeypatch):
    """Replace external tools with fakes and return the list of commands
    that are run."""
    commands = []

    def fake_run(cmd, **kwargs):
        cmd = [str(c) for c in cmd]
        cwd = Path(kwargs.get("cwd", "."))
        commands.append(cmd)
        if cmd[0] == "ontoconvert":
            shutil.copy(cwd / cmd[-2], cwd / cmd[-1])
        elif cmd[0] == "java" and "reason" in cmd:
            shutil.copy(
                cwd / cmd[cmd.index("--input") + 1],
                cwd / cmd[cmd.index("--output") + 1],
            )
        elif cmd[0] == "java":
            outdir = cwd / cmd[cmd.index("-outFolder") + 1]
            outdir.mkdir(parents=True)
            (outdir / "index-en.html").write_text("widoco", encoding="utf8")
        elif cmd[0] == "keywords":
            Path(cwd / cmd[cmd.index("--write-kw-md") + 1]).write_text(
                "keywords", encoding="utf8"
            )

    def fake_docs_subcommand(args):
        public = Path("public")
        if public.exists():
            shutil.rmtree(public)
        public.mkdir()
        (public / "index.html").write_text(args.iri_regex, encoding="utf8")

    monkeypatch.setattr(pages, "_run", fake_run)
    monkeypatch.setattr(pages, "_require_executable", lambda *_a: None)
    monkeypatch.setattr(pages, "get_jar", lambda url: url.rsplit("/")[-1])
    monkeypatch.setattr(
        "ontopy.ontokit.docs.docs_subcommand", fake_docs_subcommand
    )
    for var in ("GITHUB_REF_NAME", "GITHUB_REF_TYPE", "CI_COMMIT_TAG"):
        monkeypatch.delenv(var, raising=False)
    return commands


def git(cwd, *args):
    """Run git in `cwd` and return stdout."""
    return subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.name=test"]
        + ["-c", "user.email=test@example.org", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def make_git_repo(tmp_path):
    """Create an ontology repository with a bare remote.

    Returns (repo, remote).
    """
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    repo = tmp_path / "demo"
    make_repo(repo)
    git(repo.parent, "init", "-q", "-b", "master", str(repo))
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "Initial commit")
    git(repo, "remote", "add", "origin", str(remote))
    git(repo, "push", "-q", "origin", "master")
    return repo, remote


def ls_tree(remote, branch="gh-pages"):
    """Return list of files on `branch` in `remote`."""
    return sorted(git(remote, "ls-tree", "-r", "--name-only", branch).split())


def test_build_pages(tmp_path, commands):
    """`ontokit pages` should build the complete site in public/."""
    from ontopy.testutils import get_tool_module

    ontokit = get_tool_module("ontokit")
    make_repo(tmp_path)
    (tmp_path / "LICENSE").write_text("license", encoding="utf8")

    status = ontokit.main(["pages", str(tmp_path), "--ref", "1.2.3"])
    assert status == 0

    public = tmp_path / "public"
    files = {
        str(p.relative_to(public)) for p in public.rglob("*") if p.is_file()
    }
    expected = {
        ".nojekyll",
        ".ontokit_conf.yml",
        "LICENSE",
        "README.md",
        "context/context.json",
        "demo-dependencies.ttl",
        "demo-doc.ttl",
        "demo-inferred.ttl",
        "demo.ttl",
        "index.html",
        "widoco/index-en.html",
    }
    assert files == expected | {f"versions/1.2.3/{f}" for f in expected}
    assert (public / "index.html").read_text() == "https://example.org/demo"
    assert (tmp_path / "build" / "demo_kw.md").exists()

    context = json.loads((public / "context" / "context.json").read_text())
    assert context["@context"]["MyClass"]["@id"] == (
        "https://example.org/demo#MyClass"
    )

    tools = [cmd[0] if cmd[0] != "java" else cmd[2] for cmd in commands]
    assert tools == [
        "ontoconvert",
        "ontoconvert",
        "ontoconvert",
        "robot.jar",
        "ontoconvert",
        "keywords",
        "widoco-1.4.25-jar-with-dependencies_JDK-17.jar",
    ]
    assert "-saw" in commands[0]
    assert "-sawe" in commands[1]
    assert "--namespace=demo:https://example.org/demo#" in commands[1]
    assert "--iri=https://example.org/demo/inferred" in commands[4]


def test_build_pages_skip(tmp_path, commands, monkeypatch):
    """Skipped steps should not be run."""
    make_repo(tmp_path, dependencies=False)
    (tmp_path / "public" / "versions" / "0.1.0").mkdir(parents=True)

    monkeypatch.setenv("GITHUB_REF_NAME", "master")
    steps = pages.SKIPPABLE_STEPS
    args = ["--skip=" + step for step in steps]
    status = pages.pages_subcommand(pages_args(["pages", str(tmp_path), *args]))
    assert status == 0
    assert [cmd[0] for cmd in commands] == ["ontoconvert", "ontoconvert"]

    public = tmp_path / "public"
    assert sorted(p.name for p in public.iterdir()) == [
        ".nojekyll",
        ".ontokit_conf.yml",
        "README.md",
        "demo-doc.ttl",
        "demo.ttl",
        "versions",
    ]
    # Existing versions are kept and no new version is added for master
    assert sorted(p.name for p in (public / "versions").iterdir()) == ["0.1.0"]

    # An existing version is replaced
    (public / "versions" / "0.1.0" / "old.txt").touch()
    config = pages.read_config(tmp_path)
    pages.build_pages(tmp_path, config, skip=steps, ref="0.1.0")
    assert (public / "versions" / "0.1.0" / "demo.ttl").exists()
    assert not (public / "versions" / "0.1.0" / "old.txt").exists()


def test_build_pages_missing_ontology(tmp_path, commands):
    """Missing ontology file should raise an exception."""
    make_repo(tmp_path)
    (tmp_path / "demo.ttl").unlink()
    with pytest.raises(FileNotFoundError, match="demo.ttl"):
        pages.build_pages(tmp_path, pages.read_config(tmp_path))
    assert not commands


def pages_args(argv):
    """Parse `argv` with the ontokit argument parser."""
    import argparse

    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers()
    pages.pages_arguments(subparsers)
    return parser.parse_args(argv)


def test_init_and_release(tmp_path, commands, monkeypatch):
    """--init and --release should update the gh-pages branch on remote
    without touching the current branch."""
    from ontopy.testutils import get_tool_module

    ontokit = get_tool_module("ontokit")
    repo, remote = make_git_repo(tmp_path)

    # Commit as `demo <demo@emmc.eu>` when no git identity is configured
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("GIT_CONFIG_GLOBAL", raising=False)
    for var in ("NAME", "EMAIL"):
        for role in ("AUTHOR", "COMMITTER"):
            monkeypatch.delenv(f"GIT_{role}_{var}", raising=False)

    # Release before the branch is initialised
    with pytest.raises(FileNotFoundError, match="demo.ttl does not exist"):
        pages.release(repo, pages.read_config(repo), version="0.1.0")

    assert ontokit.main(["pages", "--init", str(repo)]) == 0
    assert ls_tree(remote) == ["demo-dependencies.ttl", "demo.ttl"]
    assert git(remote, "log", "-1", "--format=%an <%ae>", "gh-pages") == (
        "demo <demo@emmc.eu>\n"
    )
    nsquash = len(commands)
    assert nsquash == 2

    # Nothing to do the second time
    assert ontokit.main(["pages", "--init", str(repo)]) == 0
    assert len(commands) == nsquash
    assert len(git(remote, "log", "--oneline", "gh-pages").splitlines()) == 2

    # Release with explicit version
    assert (
        ontokit.main(["pages", "--release", "--version", "v0.1.0", str(repo)])
        == 0
    )
    assert ls_tree(remote) == [
        "demo-dependencies.ttl",
        "demo.ttl",
        "versions/0.1.0/demo-dependencies.ttl",
        "versions/0.1.0/demo.ttl",
    ]

    # Release version inferred from tag
    git(repo, "tag", "0.2.0")
    assert ontokit.main(["pages", "--release", str(repo)]) == 0
    assert "versions/0.2.0/demo.ttl" in ls_tree(remote)

    # Release version inferred from GitLab
    monkeypatch.setenv("CI_COMMIT_TAG", "0.3.0")
    assert ontokit.main(["pages", "--release", str(repo)]) == 0
    assert "versions/0.3.0/demo.ttl" in ls_tree(remote)

    # Releasing the same version again gives no new commit
    nlog = len(git(remote, "log", "--oneline", "gh-pages").splitlines())
    assert ontokit.main(["pages", "--release", str(repo)]) == 0
    assert len(git(remote, "log", "--oneline", "gh-pages").splitlines()) == nlog

    # The current branch and working tree are untouched
    assert git(repo, "branch", "--show-current") == "master\n"
    assert git(repo, "status", "--porcelain") == ""
    assert len(git(repo, "worktree", "list").splitlines()) == 1


def test_release_without_version(tmp_path, commands):
    """Release should fail if the version cannot be inferred."""
    repo, _ = make_git_repo(tmp_path)
    with pytest.raises(ValueError, match="--version VERSION"):
        pages.release(repo, pages.read_config(repo))


def test_init_without_dependencies(tmp_path, commands):
    """--init should work without dependencies and fail without ontology."""
    repo, remote = make_git_repo(tmp_path)
    config = pages.read_config(repo)
    (repo / "demo-dependencies.ttl").unlink()
    pages.init_ghpages(repo, config)
    assert ls_tree(remote) == ["demo.ttl"]

    (repo / "demo.ttl").unlink()
    with pytest.raises(FileNotFoundError, match="Missing ontology file"):
        pages.init_ghpages(repo, config)


def test_current_ref(tmp_path, monkeypatch):
    """The branch being built is taken from CI variables or git."""
    monkeypatch.delenv("GITHUB_REF_NAME", raising=False)
    monkeypatch.delenv("CI_COMMIT_BRANCH", raising=False)
    assert pages._current_ref(tmp_path) == ""  # not a git repo

    git(tmp_path, "init", "-q", "-b", "mybranch")
    assert pages._current_ref(tmp_path) == "mybranch"

    monkeypatch.setenv("CI_COMMIT_BRANCH", "1.0.0")
    assert pages._current_ref(tmp_path) == "1.0.0"

    monkeypatch.setenv("GITHUB_REF_NAME", "2.0.0")
    monkeypatch.setenv("GITHUB_REF_TYPE", "tag")
    assert pages._current_ref(tmp_path) == "2.0.0"
    assert pages._current_tag(tmp_path) == "2.0.0"


def test_get_jar(tmp_path, monkeypatch):
    """Jar files should be downloaded once to the cache directory."""
    import requests

    downloads = []

    class FakeResponse:  # pylint: disable=too-few-public-methods
        """Fake response."""

        content = b"jar"

        def raise_for_status(self):
            """No error."""

    def fake_get(url, **_kwargs):
        downloads.append(url)
        return FakeResponse()

    monkeypatch.setattr(requests, "get", fake_get)
    monkeypatch.setenv("ONTOKIT_CACHE_DIR", str(tmp_path / "cache"))
    url = "https://example.org/tool.jar"
    assert pages.get_jar(url) == tmp_path / "cache" / "tool.jar"
    assert pages.get_jar(url).read_bytes() == b"jar"
    assert downloads == [url]

    monkeypatch.delenv("ONTOKIT_CACHE_DIR")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    assert pages._cache_dir() == tmp_path / "xdg" / "ontokit"
    monkeypatch.delenv("XDG_CACHE_HOME")
    assert pages._cache_dir() == Path.home() / ".cache" / "ontokit"


def test_require_executable():
    """Missing executables should give an error with a hint."""
    pages._require_executable("git", "")
    with pytest.raises(RuntimeError, match="Install it"):
        pages._require_executable("no-such-executable-xyz", "Install it")


def test_run(capsys):
    """_run() should print and run the command."""
    proc = pages._run(["git", "--version"], capture_output=True)
    assert proc.stdout.startswith(b"git version")
    assert "+ git --version" in capsys.readouterr().out
