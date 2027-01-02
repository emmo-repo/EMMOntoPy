"""Tests for the `ontokit setup` sub-command."""

from types import SimpleNamespace
from argparse import Namespace
from ontopy.ontokit import setup as ontokit_setup


def test_run_setup_passes_ci_provider(tmp_path, monkeypatch):
    """Check that CLI parsing forwards --ci-provider to setup handler."""
    from ontopy.testutils import get_tool_module

    captured = {}

    def fake_setup_subcommand(args):
        captured["root"] = args.root
        captured["ci_provider"] = args.ci_provider
        return 0

    monkeypatch.setattr(
        ontokit_setup, "setup_subcommand", fake_setup_subcommand
    )

    ontokit = get_tool_module("ontokit")
    status = ontokit.main(["setup", str(tmp_path), "--ci-provider", "gitlab"])

    assert status == 0
    assert captured["root"] == str(tmp_path)
    assert captured["ci_provider"] == "gitlab"


def test_setup_subcommand_writes_gitlab_files(tmp_path, monkeypatch):
    """GitLab provider should scaffold .gitlab-ci.yml and .gitlab support files."""
    monkeypatch.setattr(
        ontokit_setup,
        "_infer_repository",
        lambda *_args, **_kwargs: "placeholder",
    )

    args = Namespace(
        root=str(tmp_path),
        ci_provider="gitlab",
        ontology_name="demo",
        ontology_prefix="demo",
        ontology_iri="https://example.org/demo",
        github_pages_branch="gh-pages",
        remote="origin",
        github_repository=None,
        git_base_url="example.org",
        no_init=True,
        debug=False,
    )

    ontokit_setup.setup_subcommand(args)

    assert (tmp_path / ".gitlab-ci.yml").exists()
    assert (tmp_path / ".gitlab" / "emmocheck_conf.yml").exists()
    assert not (tmp_path / ".gitlab" / "scripts" / "init_ghpages.sh").exists()
    assert not (tmp_path / ".github" / "workflows").exists()
    gitlab_ci = (tmp_path / ".gitlab-ci.yml").read_text(encoding="utf8")
    assert "public/context/context.json" in gitlab_ci
    assert "--include-imported" in gitlab_ci
    assert '--include-namespace "${ONTOLOGY_IRI}#"' in gitlab_ci


def test_setup_subcommand_writes_context_step_in_github_workflow(
    tmp_path, monkeypatch
):
    """GitHub workflow should publish a namespace-filtered JSON-LD context."""
    monkeypatch.setattr(
        ontokit_setup,
        "_infer_repository",
        lambda *_args, **_kwargs: "placeholder/demo",
    )

    args = Namespace(
        root=str(tmp_path),
        ci_provider="github",
        ontology_name="demo",
        ontology_prefix="demo",
        ontology_iri="https://example.org/demo",
        github_pages_branch="gh-pages",
        remote="origin",
        github_repository=None,
        git_base_url="example.org",
        no_init=True,
        debug=False,
    )

    ontokit_setup.setup_subcommand(args)

    ghpages_workflow = (
        tmp_path / ".github" / "workflows" / "cd_ghpages.yml"
    ).read_text(encoding="utf8")
    assert "public/context/context.json" in ghpages_workflow
    assert "--include-imported" in ghpages_workflow
    assert '--include-namespace "${ONTOLOGY_IRI}#"' in ghpages_workflow


def test_setup_subcommand_does_not_init_ghpages_for_gitlab(
    tmp_path, monkeypatch
):
    """GitLab provider should not execute GitHub Pages init logic."""
    monkeypatch.setattr(
        ontokit_setup,
        "_infer_repository",
        lambda *_args, **_kwargs: "placeholder",
    )

    args = Namespace(
        root=str(tmp_path),
        ci_provider="gitlab",
        ontology_name="demo",
        ontology_prefix="demo",
        ontology_iri="https://example.org/demo",
        github_pages_branch="gh-pages",
        remote="origin",
        github_repository=None,
        git_base_url="example.org",
        no_init=False,
        debug=False,
    )

    called = {}

    def fake_call(*_args, **_kwargs):
        called["value"] = True
        return 0

    monkeypatch.setattr(ontokit_setup.subprocess, "call", fake_call)
    ontokit_setup.setup_subcommand(args)

    assert not called


def test_infer_git_base_url_from_company_remote(monkeypatch, tmp_path):
    """Base host should be inferred from enterprise/self-hosted remotes."""

    def fake_run(*_args, **_kwargs):
        return SimpleNamespace(
            returncode=0,
            stdout="git@git.company.example:group/subgroup/myrepo.git\n",
        )

    monkeypatch.setattr(ontokit_setup.subprocess, "run", fake_run)
    inferred = ontokit_setup._infer_git_base_url(tmp_path, "origin")
    assert inferred == "git.company.example"


def test_default_ontology_name():
    """Leading `application-` or `domain-` should be removed."""
    name = ontokit_setup._default_ontology_name
    assert name("domain-battery") == "battery"
    assert name("application-demo") == "demo"
    assert name("myonto") == "myonto"
    assert name("my-domain-onto") == "my-domain-onto"


def test_infer_ontology_iri_and_prefix(tmp_path):
    """Ontology IRI and prefix should be inferred from the turtle file."""
    ttlfile = tmp_path / "demo.ttl"
    ttlfile.write_text(
        """@prefix : <https://example.org/demo#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix vann: <http://purl.org/vocab/vann/> .

<https://example.org/demo> a owl:Ontology ;
    vann:preferredNamespacePrefix "dmo" .
""",
        encoding="utf8",
    )
    infer = ontokit_setup._infer_ontology_iri_and_prefix
    assert infer(ttlfile) == ("https://example.org/demo", "dmo")
    assert infer(tmp_path / "missing.ttl") == (None, None)

    # No vann:preferredNamespacePrefix; prefix bindings are not used
    ttlfile.write_text(
        """@prefix demo: <https://example.org/demo/> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .

<https://example.org/demo/> a owl:Ontology .
""",
        encoding="utf8",
    )
    assert infer(ttlfile) == ("https://example.org/demo/", None)

    # Unparsable file
    ttlfile.write_text("not turtle", encoding="utf8")
    assert infer(ttlfile) == (None, None)

    # No owl:Ontology
    ttlfile.write_text("", encoding="utf8")
    assert infer(ttlfile) == (None, None)


def test_setup_subcommand_infers_iri_and_prefix(tmp_path, monkeypatch):
    """Setup should infer IRI/prefix from `{ONTOLOGY_NAME}.ttl` and copy the
    workflow templates."""
    monkeypatch.setattr(
        ontokit_setup,
        "_infer_repository",
        lambda *_args, **_kwargs: "placeholder/domain-demo",
    )
    (tmp_path / "demo.ttl").write_text(
        """@prefix : <https://example.org/demo#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix vann: <http://purl.org/vocab/vann/> .

<https://example.org/demo> a owl:Ontology ;
    vann:preferredNamespacePrefix "demo" .
""",
        encoding="utf8",
    )
    args = Namespace(
        root=str(tmp_path),
        ci_provider="github",
        ontology_name=None,
        ontology_prefix=None,
        ontology_iri=None,
        github_pages_branch="gh-pages",
        remote="origin",
        github_repository=None,
        git_base_url="example.org",
        no_init=True,
        debug=False,
    )
    ontokit_setup.setup_subcommand(args)

    config = (tmp_path / ".ontokit_conf.yml").read_text(encoding="utf8")
    assert "ONTOLOGY_NAME: demo\n" in config
    assert "ONTOLOGY_PREFIX: demo\n" in config
    assert "ONTOLOGY_IRI: https://example.org/demo\n" in config

    workflows = tmp_path / ".github" / "workflows"
    assert sorted(p.name for p in workflows.iterdir()) == [
        "cd_ghpages.yml",
        "cd_release.yml",
        "ci_tests.yml",
    ]
    scripts = tmp_path / ".github" / "scripts"
    assert sorted(p.name for p in scripts.iterdir()) == ["init_ghpages.sh"]


def test_setup_subcommand_missing_iri_creates_no_dirs(tmp_path, monkeypatch):
    """A failing setup should not leave an empty .github/workflows behind."""
    import pytest

    monkeypatch.setattr(
        ontokit_setup,
        "_infer_repository",
        lambda *_args, **_kwargs: "placeholder/demo",
    )
    args = Namespace(
        root=str(tmp_path),
        ci_provider="github",
        ontology_name="demo",
        ontology_prefix=None,
        ontology_iri=None,
        github_pages_branch="gh-pages",
        remote="origin",
        github_repository=None,
        git_base_url="example.org",
        no_init=True,
        debug=False,
    )
    with pytest.raises(ValueError, match="--ontology-prefix"):
        ontokit_setup.setup_subcommand(args)
    assert not (tmp_path / ".github").exists()


def test_setup_subcommand_calls_init_ghpages(tmp_path, monkeypatch):
    """init_ghpages.sh should be called with options it understands."""
    import pytest

    monkeypatch.setattr(
        ontokit_setup,
        "_infer_repository",
        lambda *_args, **_kwargs: "placeholder/demo",
    )
    args = Namespace(
        root=str(tmp_path),
        ci_provider="github",
        ontology_name="demo",
        ontology_prefix="dmo",
        ontology_iri="https://example.org/demo",
        github_pages_branch="pages",
        remote="upstream",
        github_repository=None,
        git_base_url="example.org",
        no_init=False,
        debug=False,
    )
    calls = []

    def fake_call(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return 0

    monkeypatch.setattr(ontokit_setup.subprocess, "call", fake_call)
    ontokit_setup.setup_subcommand(args)

    cmd, kwargs = calls[0]
    assert cmd == [
        "bash",
        str(tmp_path / ".github" / "scripts" / "init_ghpages.sh"),
        "--ghpages=pages",
        "--ontology-name=demo",
        "--ontology-prefix=dmo",
        "--ontology-iri=https://example.org/demo",
        "--remote=upstream",
    ]
    assert kwargs == {"cwd": tmp_path}

    monkeypatch.setattr(ontokit_setup.subprocess, "call", lambda *_a, **_kw: 1)
    with pytest.raises(RuntimeError, match="--no-init"):
        ontokit_setup.setup_subcommand(args)
