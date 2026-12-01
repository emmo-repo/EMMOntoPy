"""Test ontodoc"""

import os

import pytest


# if True:
def test_ontodoc():
    """Test ontodoc."""
    from ontopy import get_ontology
    from ontopy.ontodoc_rst import (
        OntologyDocumentation,
        ReferenceDocumentation,
    )
    from ontopy.testutils import ontodir
    import owlready2

    # onto = get_ontology("https://w3id.org/emmo/1.0.0-rc1").load()
    onto = get_ontology(ontodir / "mammal.ttl").load()
    # onto.sync_reasoner(include_imported=True)

    od = OntologyDocumentation(
        onto, recursive=True, iri_regex="https://w3id.org/emmo"
    )
    ref = ReferenceDocumentation(
        onto,
        recursive=True,
        iri_regex="https://w3id.org/emmo",
        title="Mammal Reference",
    )

    od.add_reference(
        onto,
        recursive=True,
        iri_regex="https://w3id.org/emmo",
        title="Second Mammal Reference",
        docfile="mammal-second.rst",
        subsections="classes",
    )

    assert "Mammal Reference" in ref.get_refdoc()
    combined = od.get_combined_refdoc()
    assert "Reference Index" in combined
    assert "Second Mammal Reference" in combined
    assert od.get_refdoc(reference_index=1) == od.get_refdoc(
        reference_index=1,
        subsections="classes",
    )
    print(od.get_refdoc())


def test_ontodoc_slash_namespace_internal_links():
    """Internal links should stay distinct for same labels across ontologies."""
    import owlready2

    from ontopy import get_ontology
    from ontopy.ontodoc_rst import ReferenceDocumentation

    onto = get_ontology("http://example.com/onto/")
    onto2 = get_ontology("http://example.com/anotheronto/")
    onto.imported_ontologies.append(onto2)

    with onto2:

        class Animal(owlready2.Thing):
            pass

    with onto:

        class Animal(owlready2.Thing):
            pass

        class Dog(Animal, onto2.Animal):
            pass

    doc = ReferenceDocumentation(onto, imported=False).get_refdoc(
        subsections="classes"
    )

    assert '<div id="Animal"></div>' in doc
    assert "href='#http://example.com/onto/Animal'" not in doc
    assert "href='#http://example.com/anotheronto/Animal'" not in doc
    assert (
        "<a href='#Animal' onclick=\"if(!document.getElementById('Animal'))"
        "{window.location.href='http://example.com/onto/Animal'; "
        'return false;}">Animal</a>'
    ) in doc
    assert ("<a href='http://example.com/anotheronto/Animal'>Animal</a>") in doc
    assert (
        "<a href='#Animal' onclick=\"if(!document.getElementById('Animal'))"
        "{window.location.href='http://example.com/anotheronto/Animal'; "
        'return false;}">Animal</a>'
    ) not in doc


ABOUT_TTL = """\
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix dcterms: <http://purl.org/dc/terms/> .
@prefix foaf: <http://xmlns.com/foaf/0.1/> .
@prefix ex: <http://example.com/meta#> .

<http://example.com/aboutonto> rdf:type owl:Ontology ;
    owl:versionInfo "1.2.0" ;
    dcterms:title "About Test Ontology"@en ;
    dcterms:abstract "An *important* ontology_ for testing."@en ,
        "En ontologi for testing."@nb ;
    dcterms:creator [ foaf:name "Ada Lovelace" ] ;
    dcterms:contributor "Alan Turing", "Grace Hopper" ;
    dcterms:license <https://creativecommons.org/licenses/by/4.0/> ;
    ex:fundingProgramme "Horizon Europe" .
"""


def test_about_metadata(tmp_path):
    """All ontology metadata is documented, in the preferred order, with
    unknown properties last."""
    from ontopy import World
    from ontopy.ontodoc_rst import OntologyMetadataDocumentation

    path = tmp_path / "aboutonto.ttl"
    path.write_text(ABOUT_TTL, encoding="utf8")
    onto = World().get_ontology(str(path)).load()
    md = OntologyMetadataDocumentation(onto)

    assert md.get_title() == "About Test Ontology"
    preds = [pred for pred, _, _ in md.get_metadata()]
    dct = "http://purl.org/dc/terms/"
    assert preds.index(dct + "abstract") < preds.index(dct + "creator")
    assert preds[-1] == "http://example.com/meta#fundingProgramme"
    assert dct + "title" not in preds

    doc = md.get_doc()
    assert "About Test Ontology\n===" in doc
    assert ":Ontology IRI: `http://example.com/aboutonto" in doc
    # Preferred language is selected and RST special chars are escaped
    assert "An \\*important\\* ontology\\_ for testing." in doc
    assert "En ontologi" not in doc
    # Blank-node creator rendered by name, several values as a list
    assert ":Creator: Ada Lovelace" in doc
    assert "   - Alan Turing" in doc and "   - Grace Hopper" in doc
    assert ":FundingProgramme: Horizon Europe" in doc


def test_about_page_in_ontology_documentation(tmp_path):
    """The About page is written and linked from the index and sidebar."""
    from ontopy import get_ontology
    from ontopy.ontodoc_rst import OntologyDocumentation
    from ontopy.testutils import ontodir

    onto = get_ontology(ontodir / "ani.ttl").load()
    od = OntologyDocumentation(onto, recursive=True, about=True)
    od.write_reference_docs(outdir=tmp_path, overwrite=True)
    od.write_index_template(indexfile=tmp_path / "index.rst", overwrite=True)
    od.write_reference_indices_template(
        templatefile=tmp_path / "_templates" / "reference-indices.html",
        overwrite=True,
    )

    assert (tmp_path / "about.rst").exists()
    index = (tmp_path / "index.rst").read_text(encoding="utf8")
    assert index.index("About <about.rst>") < index.index("<ani.rst>")
    sidebar = (tmp_path / "_templates" / "reference-indices.html").read_text(
        encoding="utf8"
    )
    assert "pathto('about')" in sidebar

    # No About page by default
    od = OntologyDocumentation(onto, recursive=True)
    od.write_index_template(indexfile=tmp_path / "index2.rst")
    assert "about" not in (tmp_path / "index2.rst").read_text(encoding="utf8")
