"""Test the `ontokit docs` sub-command."""

from argparse import Namespace
import tempfile
from pathlib import Path

import pytest


def test_run() -> None:
    """Check that running `ontokit docs` with arguments works."""
    from ontopy.ontokit import docs as docs_module
    from ontopy.testutils import get_tool_module

    captured = {}

    def fake_docs_subcommand(args):
        captured["root"] = args.root
        captured["recursive"] = args.recursive
        captured["iri_regex"] = args.iri_regex
        captured["outfile"] = args.outfile
        captured["ontology_file"] = args.ontology_file
        captured["docs_dir"] = args.docs_dir
        return 0

    monkeypatch = pytest.MonkeyPatch()
    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            monkeypatch.setattr(
                docs_module,
                "docs_subcommand",
                fake_docs_subcommand,
            )

            ontokit = get_tool_module("ontokit")
            status = ontokit.main(
                [
                    "docs",
                    str(tmpdir),
                    "--recursive",
                    "--iri-regex",
                    "https://example.org/demo/.*",
                    "--outfile",
                    "docs/custom.rst",
                    "--ontology-file",
                    "build/custom.ttl",
                ]
            )

            assert status == 0
            assert captured["root"] == str(tmpdir)
            assert captured["recursive"] is True
            assert captured["iri_regex"] == "https://example.org/demo/.*"
            assert captured["outfile"] == "docs/custom.rst"
            assert captured["ontology_file"] == "build/custom.ttl"
    finally:
        monkeypatch.undo()


def test_docs_subcommand_refreshes_generated_inputs(tmp_path, monkeypatch):
    """Generated build inputs should be refreshed on each docs run."""
    from ontopy.ontokit import docs as docs_module

    root = tmp_path
    build_dir = root / "build"
    docs_dir = root / "docs"
    public_dir = root / "public"

    build_dir.mkdir()
    docs_dir.mkdir()
    (root / ".ontokit_conf.yml").write_text(
        "\n".join(
            [
                "ONTOLOGY_NAME: core",
                "ONTOLOGY_PREFIX: ssbd",
                "ONTOLOGY_IRI: https://w3id.org/ssbd",
                "GIT_REPOSITORY: ssbd-ontology/core",
                "GIT_BASE_URL: gitlab.example.org",
                "BUILD_DIR: build",
                # `ontokit setup` writes booleans as strings
                'REFERENCE_IMPORTED: "false"',
                'REFERENCE_RECURSIVE: "true"',
                "REFERENCE_EXCLUDE_MODULES:",
                "  - https://w3id.org/ssbd/core/contributors",
                "REFERENCE_MODULE_ORDER:",
                "  - https://w3id.org/ssbd/core/units",
                "REFERENCE_INDICES:",
                "  - title: Combined reference",
                "    ontology_files:",
                "      - modules/moduleA.ttl",
                "      - modules/moduleB.ttl",
                "    docfile: combined-reference.rst",
                "    imported: false",
                "    recursive: false",
                "    subsections: all",
                "  - ontology_file: modules/legacy.ttl",
                "    exclude:",
                "      - ssbd:Hidden",
                "    exclude_modules: []",
                "    module_order: [moduleB]",
            ]
        )
        + "\n",
        encoding="utf8",
    )
    (docs_dir / "index.md").write_text(
        "# Updated landing page\n\nJSON-LD Playground\n",
        encoding="utf8",
    )
    custom_css = docs_dir / "custom.css"
    custom_css.write_text(
        ".bd-page-width { max-width: 120rem; }\n", encoding="utf8"
    )
    stale_build_docs = build_dir / "docs"
    stale_build_docs.mkdir()
    (stale_build_docs / "index.md").write_text(
        "# Stale landing page\n\nContext link\n",
        encoding="utf8",
    )
    (build_dir / "index.rst").write_text("stale index\n", encoding="utf8")
    (build_dir / "conf.py").write_text("stale conf\n", encoding="utf8")
    public_dir.mkdir()
    (public_dir / "old.html").write_text("old public\n", encoding="utf8")

    class DummyOntology:
        def load(self):
            return self

    class DummyOD:
        def __init__(self, *_args, **kwargs):
            self.init_kwargs = kwargs
            self.index_calls = []
            self.conf_calls = []
            self.refdoc_calls = []
            self.reference_calls = []

        def add_reference(self, ontologies, **kwargs):
            self.reference_calls.append((ontologies, kwargs))
            return None

        def write_reference_docs(self, outdir, overwrite=False):
            self.refdoc_calls.append((Path(outdir), overwrite))

        def write_index_template(
            self, indexfile, docfile=None, overwrite=False, docs_dir=None
        ):
            self.index_calls.append(
                (Path(indexfile), Path(docfile), overwrite, Path(docs_dir))
            )
            Path(indexfile).write_text("fresh index\n", encoding="utf8")

        def write_conf_template(
            self,
            conffile,
            docfile=None,
            overwrite=False,
            github_repository=None,
            git_base_url=None,
        ):
            self.conf_calls.append(
                (
                    Path(conffile),
                    Path(docfile),
                    overwrite,
                    github_repository,
                    git_base_url,
                )
            )
            Path(conffile).write_text("fresh conf\n", encoding="utf8")

        def copy_css_file(self, source=None):
            self.css_source = source
            return None

        def copy_js_file(self):
            return None

    captured = {}

    loaded_paths = []

    def fake_get_ontology(path):
        loaded_paths.append(Path(path))
        return DummyOntology()

    def fake_od(*args, **kwargs):
        captured["od"] = DummyOD(*args, **kwargs)
        return captured["od"]

    def fake_sphinx_main(_args):
        return 0

    monkeypatch.setattr(docs_module, "get_ontology", fake_get_ontology)
    monkeypatch.setattr(docs_module, "OntologyDocumentation", fake_od)
    monkeypatch.setattr(docs_module, "sphinx_main", fake_sphinx_main)

    with pytest.warns(
        DeprecationWarning, match="'ontology_file' is deprecated"
    ):
        docs_module.docs_subcommand(
            Namespace(
                root=str(root),
                imported=True,
                recursive=False,
                iri_regex="https://w3id.org/ssbd",
                outfile=None,
                ontology_file=None,
                docs_dir=None,
                debug=False,
            )
        )

    od = captured["od"]
    assert od.init_kwargs["imported"] is False
    assert od.init_kwargs["recursive"] is True
    assert od.init_kwargs["about"] is True
    assert od.init_kwargs["module_summary"] is True
    assert od.init_kwargs["exclude"] is None
    assert od.init_kwargs["exclude_modules"] == [
        "https://w3id.org/ssbd/core/contributors"
    ]
    assert od.init_kwargs["module_order"] == [
        "https://w3id.org/ssbd/core/units"
    ]
    assert loaded_paths == [
        root / "build/core.ttl",
        root / "modules/moduleA.ttl",
        root / "modules/moduleB.ttl",
        root / "modules/legacy.ttl",
    ]
    assert len(od.reference_calls) == 2
    assert len(od.reference_calls[0][0]) == 2
    assert od.reference_calls[0][1] == {
        "imported": False,
        "recursive": False,
        "iri_regex": "https://w3id.org/ssbd",
        "title": "Combined reference",
        "docfile": "combined-reference.rst",
        "subsections": "all",
        "module_summary": True,
        "exclude": None,
        "exclude_modules": ["https://w3id.org/ssbd/core/contributors"],
        "module_order": ["https://w3id.org/ssbd/core/units"],
    }
    assert len(od.reference_calls[1][0]) == 1
    assert od.reference_calls[1][1]["exclude"] == ["ssbd:Hidden"]
    assert od.reference_calls[1][1]["exclude_modules"] == []
    assert od.reference_calls[1][1]["module_order"] == ["moduleB"]
    assert od.refdoc_calls == [(build_dir, True)]
    assert od.index_calls == [
        (build_dir / "index.rst", build_dir / "core.rst", True, docs_dir)
    ]
    assert len(od.conf_calls) == 1
    assert od.conf_calls[0][:3] == (
        build_dir / "conf.py",
        build_dir / "core.rst",
        True,
    )
    assert (build_dir / "index.rst").read_text(
        encoding="utf8"
    ) == "fresh index\n"
    assert (build_dir / "conf.py").read_text(encoding="utf8") == "fresh conf\n"
    assert (build_dir / "docs" / "index.md").read_text(encoding="utf8") == (
        (docs_dir / "index.md").read_text(encoding="utf8")
    )
    assert od.css_source == custom_css
    assert not public_dir.exists()


def test_config_value_helpers():
    """Boolean and list config values are validated."""
    from ontopy.ontokit.docs import _as_str_list
    from ontopy.utils import as_bool

    assert as_bool(True, "X") is True
    assert as_bool("false", "X") is False
    assert as_bool("Yes", "X") is True
    with pytest.raises(ValueError, match="ABOUT_PAGE"):
        as_bool("maybe", "ABOUT_PAGE")
    # Missing or empty values give the default
    assert as_bool(None, "X", True) is True
    assert as_bool("", "X", False) is False
    # `ontokit setup` writes booleans as strings; "false" must be False
    assert as_bool("false", "REFERENCE_IMPORTED", True) is False

    assert _as_str_list(None, "X") is None
    assert _as_str_list(["dcterms:abstract"], "X") == ["dcterms:abstract"]
    with pytest.raises(ValueError, match="ABOUT_ORDER"):
        _as_str_list("dcterms:abstract", "ABOUT_ORDER")


def test_imported_argument_defaults_to_false():
    """Imported ontologies are only included when `--imported` is given."""
    import argparse

    from ontopy.ontokit.docs import docs_arguments

    parser = argparse.ArgumentParser()
    docs_arguments(parser.add_subparsers())
    assert parser.parse_args(["docs", "root"]).imported is False
    assert parser.parse_args(["docs", "root", "--imported"]).imported is True
    assert parser.parse_args(["docs", "root", "-i"]).imported is True
