"""Tests for the `ontokit bumpversion` sub-command."""

import pytest

from ontopy.testutils import get_tool_module

MAIN_TTL = """\
@prefix owl: <http://www.w3.org/2002/07/owl#> .

<https://w3id.org/emmo/domain/animal> rdf:type owl:Ontology ;
    owl:versionIRI <https://w3id.org/emmo/domain/animal/1.0.1/animal> ;
    owl:imports <https://w3id.org/emmo/domain/animal/1.0.1/vertebrates> ;
    owl:imports <https://w3id.org/emmo/1.0.1> ;
    owl:priorVersion "1.0.0" ;
    owl:versionInfo "1.0.1" .
"""

MODULE_TTL = """\
@prefix owl: <http://www.w3.org/2002/07/owl#> .

<https://w3id.org/emmo/domain/animal/vertebrates> rdf:type owl:Ontology ;
    owl:versionIRI <https://w3id.org/emmo/domain/animal/1.0.1/vertebrates> ;
    owl:priorVersion <https://w3id.org/emmo/domain/animal/1.0.0/vertebrates> ;
    owl:versionInfo "1.0.1" .
"""

# A different ontology that happens to have the same version number
EMMO_TTL = """\
@prefix owl: <http://www.w3.org/2002/07/owl#> .

<https://w3id.org/emmo> rdf:type owl:Ontology ;
    owl:versionIRI <https://w3id.org/emmo/1.0.1> ;
    owl:priorVersion "1.0.0" ;
    owl:versionInfo "1.0.1" .
"""

CATALOG = """\
<catalog prefer="public" xmlns="urn:oasis:names:tc:entity:xmlns:xml:catalog">
  <uri name="https://w3id.org/emmo/domain/animal/1.0.1/vertebrates" \
uri="vertebrates.ttl"/>
  <uri name="https://w3id.org/emmo/1.0.1" uri="emmo.ttl"/>
</catalog>
"""


@pytest.fixture
def repo(tmp_path):
    """A repository with an ontology at version 1.0.1."""
    (tmp_path / "animal.ttl").write_text(MAIN_TTL, encoding="utf-8")
    (tmp_path / "modules").mkdir()
    (tmp_path / "modules" / "vertebrates.ttl").write_text(
        MODULE_TTL, encoding="utf-8"
    )
    (tmp_path / "modules" / "catalog-v001.xml").write_text(
        CATALOG, encoding="utf-8"
    )
    # Files in excluded directories must be left untouched
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "animal.ttl").write_text(MAIN_TTL, encoding="utf-8")
    return tmp_path


def test_bumpversion(repo):
    """Bump the version with inferred old version and base IRI."""
    ontokit = get_tool_module("ontokit")
    ontokit.main(["bumpversion", "1.0.2", "--root", str(repo)])

    main = (repo / "animal.ttl").read_text(encoding="utf-8")
    assert "<https://w3id.org/emmo/domain/animal/1.0.2/animal>" in main
    assert "<https://w3id.org/emmo/domain/animal/1.0.2/vertebrates>" in main
    assert 'owl:versionInfo "1.0.2"' in main
    assert 'owl:priorVersion "1.0.1"' in main
    # Imports of other ontologies are not changed
    assert "<https://w3id.org/emmo/1.0.1>" in main

    module = (repo / "modules" / "vertebrates.ttl").read_text(encoding="utf-8")
    assert (
        "owl:versionIRI <https://w3id.org/emmo/domain/animal/1.0.2/vertebrates>"
        in module
    )
    assert (
        "owl:priorVersion "
        "<https://w3id.org/emmo/domain/animal/1.0.1/vertebrates>" in module
    )
    assert 'owl:versionInfo "1.0.2"' in module

    catalog = (repo / "modules" / "catalog-v001.xml").read_text(
        encoding="utf-8"
    )
    assert "https://w3id.org/emmo/domain/animal/1.0.2/vertebrates" in catalog
    assert "https://w3id.org/emmo/1.0.1" in catalog

    assert (repo / "build" / "animal.ttl").read_text(
        encoding="utf-8"
    ) == MAIN_TTL


def test_bumpversion_dry_run(repo):
    """With --dry-run no files are changed."""
    from ontopy.ontokit.bumpversion import bump_version

    changed = bump_version("1.0.2", root=repo, dry_run=True)
    assert sorted(p.name for p in changed) == [
        "animal.ttl",
        "catalog-v001.xml",
        "vertebrates.ttl",
    ]
    assert (repo / "animal.ttl").read_text(encoding="utf-8") == MAIN_TTL


def test_bumpversion_explicit(repo):
    """Explicitly given old version and base IRI."""
    from ontopy.ontokit.bumpversion import bump_version

    bump_version(
        "2.0.0",
        old_version="1.0.1",
        root=repo,
        base_iris=["https://w3id.org/emmo"],
    )
    main = (repo / "animal.ttl").read_text(encoding="utf-8")
    # The emmo import is now changed, but not the domain ontology, since
    # its IRI does not have the form <https://w3id.org/emmo>/1.0.1.
    # Hence, animal.ttl is not a module of the bumped ontology and its
    # owl:versionInfo is also unchanged.
    assert "<https://w3id.org/emmo/2.0.0>" in main
    assert "<https://w3id.org/emmo/domain/animal/1.0.1/animal>" in main
    assert 'owl:versionInfo "1.0.1"' in main


def test_bumpversion_other_ontology(repo):
    """Files of other ontologies with the same version are not changed.

    Since emmo.ttl has a version IRI with the same version number, the
    base IRIs cannot be inferred and must be given explicitly.
    """
    from ontopy.ontokit.bumpversion import bump_version, get_base_iris

    (repo / "imported").mkdir()
    (repo / "imported" / "emmo.ttl").write_text(EMMO_TTL, encoding="utf-8")
    assert get_base_iris([repo / "imported" / "emmo.ttl"], "1.0.1") == {
        "https://w3id.org/emmo"
    }

    bump_version(
        "1.0.2",
        root=repo,
        base_iris=["https://w3id.org/emmo/domain/animal"],
    )
    assert (repo / "imported" / "emmo.ttl").read_text(
        encoding="utf-8"
    ) == EMMO_TTL
    main = (repo / "animal.ttl").read_text(encoding="utf-8")
    assert "<https://w3id.org/emmo/domain/animal/1.0.2/animal>" in main
    assert "<https://w3id.org/emmo/1.0.1>" in main


def test_bumpversion_inconsistent(repo):
    """Inferring the old version fails if the files disagree."""
    from ontopy.ontokit.bumpversion import bump_version

    path = repo / "modules" / "vertebrates.ttl"
    path.write_text(MODULE_TTL.replace('"1.0.1"', '"1.0.0"'), encoding="utf-8")
    with pytest.raises(ValueError, match="differs between files"):
        bump_version("1.0.2", root=repo)


def test_bump_text_regex_escape():
    """Dots in the version number must not match other characters."""
    from ontopy.ontokit.bumpversion import bump_text

    text = (
        "owl:imports <https://example.com/onto/1x0x1/mod> .\n"
        "owl:imports <https://example.com/onto/1.0.10/mod> .\n"
        "owl:imports <https://example.com/onto/1.0.1/mod> .\n"
    )
    assert bump_text(text, "1.0.2", "1.0.1", ["https://example.com/onto"]) == (
        "owl:imports <https://example.com/onto/1x0x1/mod> .\n"
        "owl:imports <https://example.com/onto/1.0.10/mod> .\n"
        "owl:imports <https://example.com/onto/1.0.2/mod> .\n"
    )
