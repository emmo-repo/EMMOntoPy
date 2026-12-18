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
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix dcterms: <http://purl.org/dc/terms/> .
@prefix foaf: <http://xmlns.com/foaf/0.1/> .
@prefix ex: <http://example.com/meta#> .

<http://example.com/aboutonto> rdf:type owl:Ontology ;
    owl:versionIRI <http://example.com/aboutonto/1.2.0> ;
    owl:versionInfo "1.2.0" ;
    owl:imports <http://example.com/imported/0.1> ;
    dcterms:title "About Test Ontology"@en ;
    dcterms:abstract "An *important* ontology_ for testing."@en ,
        "En ontologi for testing."@nb ;
    dcterms:creator [ foaf:name "Ada Lovelace" ;
                      foaf:mbox <mailto:ada@example.com> ] ;
    dcterms:contributor ( "Alan Turing" "Grace Hopper" ) ;
    dcterms:license <https://creativecommons.org/licenses/by/4.0/> ;
    foaf:logo <https://example.com/logo.png> ;
    ex:fundingProgramme "Horizon Europe" .

ex:fundingProgramme rdf:type owl:AnnotationProperty .
"""

IMPORTED_TTL = """\
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix dcterms: <http://purl.org/dc/terms/> .

<http://example.com/imported> rdf:type owl:Ontology ;
    owl:versionIRI <http://example.com/imported/0.1> ;
    owl:versionInfo "0.1" ;
    dcterms:title "Imported Ontology"@en .
"""

CATALOG_XML = """\
<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<catalog prefer="public" xmlns="urn:oasis:names:tc:entity:xmlns:xml:catalog">
    <uri name="http://example.com/imported/0.1" uri="imported.ttl"/>
</catalog>
"""


def _about_onto(tmp_path):
    """Return a loaded ontology with a rich ontology header."""
    from ontopy import World

    path = tmp_path / "aboutonto.ttl"
    path.write_text(ABOUT_TTL, encoding="utf8")
    (tmp_path / "imported.ttl").write_text(IMPORTED_TTL, encoding="utf8")
    (tmp_path / "catalog-v001.xml").write_text(CATALOG_XML, encoding="utf8")
    return World().get_ontology(str(path)).load()


def test_about_metadata(tmp_path):
    """All ontology-level metadata should be documented, in the
    preferred order, with unknown properties last."""
    from ontopy.ontodoc_rst import OntologyMetadataDocumentation

    onto = _about_onto(tmp_path)
    md = OntologyMetadataDocumentation(onto)

    assert md.get_title() == "About Test Ontology"
    preds = [pred for pred, _, _ in md.get_metadata()]
    dct = "http://purl.org/dc/terms/"
    assert preds.index(dct + "abstract") < preds.index(dct + "creator")
    assert preds.index(dct + "creator") < preds.index(
        "http://www.w3.org/2002/07/owl#imports"
    )
    # Unknown properties are not dropped, and come after the ordered ones
    assert preds[-1] == "http://example.com/meta#fundingProgramme"
    # The title is used as heading, not repeated as a field
    assert dct + "title" not in preds

    doc = md.get_doc()
    assert "About Test Ontology\n===" in doc
    # Preferred language is selected and RST special chars are escaped
    assert "An \\*important\\* ontology\\_ for testing." in doc
    assert "En ontologi" not in doc
    # Blank-node creator rendered by name, RDF list expanded
    assert "Ada Lovelace (Mbox: `mailto:ada@example.com" not in doc
    assert "Ada Lovelace" in doc
    assert "- Alan Turing" in doc and "- Grace Hopper" in doc
    # Imported ontology is named by its title and version
    assert "Imported Ontology (version 0.1)" in doc
    # Logo rendered as an image
    assert ".. |image-" in doc and "image:: https://example.com/logo.png" in doc
    assert ":Logo: |image-" in doc
    # Derived facts and unknown properties
    assert ":Namespace: http://example.com/aboutonto" in doc
    assert ":Funding Programme: Horizon Europe" in doc

    summary = md.get_summary()
    assert ":Version: 1.2.0" in summary
    assert "important" in summary


def _ns_onto(tmp_path, name, header):
    """Load a minimal Turtle ontology with the given prefixes and header."""
    from ontopy import World

    path = tmp_path / f"{name}.ttl"
    path.write_text(
        "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n"
        "@prefix vann: <http://purl.org/vocab/vann/> .\n"
        f"{header}\n",
        encoding="utf8",
    )
    return World().get_ontology(str(path)).load()


def test_about_namespace(tmp_path):
    """The namespace is taken from vann:preferredNamespaceUri, then from
    the @prefix declaration, and finally from base_iri.  A mismatch between
    vann:preferredNamespaceUri and @prefix gives a warning."""
    import warnings

    from ontopy.ontodoc_rst import OntologyMetadataDocumentation

    def namespace(onto):
        with warnings.catch_warnings(record=True) as recorded:
            warnings.simplefilter("always")
            md = OntologyMetadataDocumentation(onto)
            ns = md.get_namespace()
            doc = md.get_doc()
        assert f":Namespace: {ns}" in doc
        assert "Preferred namespace uri" not in doc
        return ns, [str(w.message) for w in recorded]

    # 3) Neither vann nor @prefix: fall back to base_iri
    onto = _about_onto(tmp_path)
    assert namespace(onto) == (onto.base_iri, [])

    # 1) vann:preferredNamespaceUri, consistent with @prefix
    onto = _ns_onto(
        tmp_path,
        "vann",
        "@prefix ex: <http://example.com/ns/> .\n"
        "<http://example.com/ns/onto> a owl:Ontology ;\n"
        '    vann:preferredNamespacePrefix "ex" ;\n'
        '    vann:preferredNamespaceUri "http://example.com/ns/" .',
    )
    assert onto.base_iri == "http://example.com/ns/onto#"
    assert namespace(onto) == ("http://example.com/ns/", [])

    # 2) Only @prefix (default prefix)
    onto = _ns_onto(
        tmp_path,
        "prefix",
        "@prefix : <http://example.com/ns/> .\n"
        "<http://example.com/ns/onto> a owl:Ontology .",
    )
    assert namespace(onto) == ("http://example.com/ns/", [])

    # Mismatch: vann wins, with a warning
    onto = _ns_onto(
        tmp_path,
        "mismatch",
        "@prefix ex: <http://example.com/ns/> .\n"
        "<http://example.com/ns/onto> a owl:Ontology ;\n"
        '    vann:preferredNamespacePrefix "ex" ;\n'
        '    vann:preferredNamespaceUri "http://example.com/ns" .',
    )
    ns, messages = namespace(onto)
    assert ns == "http://example.com/ns"
    assert any("does not match" in m for m in messages)
    doc = OntologyMetadataDocumentation(onto).get_doc()
    assert ".. warning:: **Namespace mismatch**" in doc
    assert "``http://example.com/ns/``" in doc
    assert "``ex:``" in doc
    assert doc.index(".. warning::") < doc.index(":Ontology IRI:")

    # No warning box when consistent
    onto = _ns_onto(
        tmp_path,
        "consistent",
        "@prefix ex: <http://example.com/ns/> .\n"
        "<http://example.com/ns/onto> a owl:Ontology ;\n"
        '    vann:preferredNamespacePrefix "ex" ;\n'
        '    vann:preferredNamespaceUri "http://example.com/ns/" .',
    )
    assert ".. warning::" not in OntologyMetadataDocumentation(onto).get_doc()


def test_about_order_and_exclude(tmp_path):
    """ABOUT order and exclude accept CURIEs."""
    from ontopy.ontodoc_rst import OntologyMetadataDocumentation

    onto = _about_onto(tmp_path)
    md = OntologyMetadataDocumentation(
        onto,
        order=["owl:imports", "dcterms:creator"],
        exclude=["dcterms:abstract"],
    )
    preds = [pred for pred, _, _ in md.get_metadata()]
    assert preds[:2] == [
        "http://www.w3.org/2002/07/owl#imports",
        "http://purl.org/dc/terms/creator",
    ]
    assert "http://purl.org/dc/terms/abstract" not in preds
    assert md.get_names("dcterms:creator") == ["Ada Lovelace"]


def test_about_page_in_ontology_documentation(tmp_path):
    """The About page is written and linked from the index and sidebar."""
    from ontopy import get_ontology
    from ontopy.ontodoc_rst import OntologyDocumentation
    from ontopy.testutils import ontodir

    onto = get_ontology(ontodir / "ani.ttl").load()
    od = OntologyDocumentation(onto, recursive=True)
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

    # Modules get a summary below their header
    refdoc = (tmp_path / "ani.rst").read_text(encoding="utf8")
    assert ":IRI: `https://w3id.org/emmo/domain/mammal" in refdoc

    # Without About page and module summaries
    od = OntologyDocumentation(
        onto, recursive=True, about=False, module_summary=False
    )
    assert od.about_docname is None
    assert ":IRI:" not in od.get_refdoc()
    od.write_index_template(indexfile=tmp_path / "index2.rst")
    assert "about" not in (tmp_path / "index2.rst").read_text(encoding="utf8")


def test_module_links_to_about_page(tmp_path):
    """The module documenting the About ontology links to the About page
    instead of repeating its metadata."""
    import owlready2

    from ontopy.ontodoc_rst import OntologyDocumentation

    onto = _about_onto(tmp_path)
    with onto:

        class Thing1(owlready2.Thing):  # pylint: disable=unused-variable
            """A class to document."""

    od = OntologyDocumentation(onto, imported=False)
    assert "See :doc:`about` for the metadata" in od.get_refdoc()
    assert "Ada Lovelace" in od.get_about_doc()


EXCL_TOP_TTL = """\
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix dcterms: <http://purl.org/dc/terms/> .
@prefix ex: <http://example.com/excl/> .

<http://example.com/excl/top> rdf:type owl:Ontology ;
    owl:imports <http://example.com/excl/0.1/contributors> ;
    dcterms:title "Exclude Test Ontology"@en ;
    dcterms:creator ex:Ada .

ex:KeptClass rdf:type owl:Class ;
    skos:prefLabel "KeptClass"@en .

ex:HiddenClass rdf:type owl:Class ;
    skos:prefLabel "HiddenClass"@en .
"""

EXCL_CONTRIB_TTL = """\
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .
@prefix foaf: <http://xmlns.com/foaf/0.1/> .
@prefix ex: <http://example.com/excl/> .

<http://example.com/excl/contributors> rdf:type owl:Ontology ;
    owl:versionIRI <http://example.com/excl/0.1/contributors> .

ex:Ada rdf:type owl:NamedIndividual , foaf:Person ;
    foaf:name "Ada Lovelace" .
"""

EXCL_CATALOG_XML = """\
<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<catalog prefer="public" xmlns="urn:oasis:names:tc:entity:xmlns:xml:catalog">
    <uri name="http://example.com/excl/0.1/contributors"
         uri="contributors.ttl"/>
</catalog>
"""


def _excl_onto(tmp_path):
    """Return a loaded ontology importing a contributors module."""
    from ontopy import World

    (tmp_path / "top.ttl").write_text(EXCL_TOP_TTL, encoding="utf8")
    (tmp_path / "contributors.ttl").write_text(
        EXCL_CONTRIB_TTL, encoding="utf8"
    )
    (tmp_path / "catalog-v001.xml").write_text(
        EXCL_CATALOG_XML, encoding="utf8"
    )
    return World().get_ontology(str(tmp_path / "top.ttl")).load()


def test_reference_exclude(tmp_path):
    """Excluded entities and modules are left out of the reference index,
    but are still used on the About page."""
    from ontopy.ontodoc_rst import OntologyDocumentation

    onto = _excl_onto(tmp_path)

    # Without exclusion, everything is documented
    od = OntologyDocumentation(onto, imported=True)
    refdoc = od.get_refdoc()
    assert "http://example.com/excl/Ada" in refdoc
    assert "HiddenClass" in refdoc

    # Modules can be given by IRI, version IRI or name. Entities by
    # IRI or CURIE.
    for module in (
        "http://example.com/excl/contributors",
        "http://example.com/excl/0.1/contributors",
        "contributors",
    ):
        od = OntologyDocumentation(
            onto,
            imported=True,
            exclude=["ex:HiddenClass"],
            exclude_modules=[module],
        )
        refdoc = od.get_refdoc()
        assert "KeptClass" in refdoc
        assert "HiddenClass" not in refdoc, module
        assert "http://example.com/excl/Ada" not in refdoc, module
        refdocs = od.reference_documentations[0]
        assert [o.name for o in refdocs.excluded_modules] == ["contributors"]

        # The About page still uses the excluded contributor
        about = od.get_about_doc()
        assert "Ada Lovelace" in about

    # Excluding the top module keeps it as top ontology for the About page
    od = OntologyDocumentation(
        onto, imported=True, exclude_modules=["http://example.com/excl/top"]
    )
    assert od.top_ontology() is onto
    assert "KeptClass" not in od.get_refdoc()
    assert "Exclude Test Ontology" in od.get_about_doc()


def test_reference_module_order(tmp_path):
    """The order of the modules in the reference index can be set."""
    from ontopy.ontodoc_rst import OntologyDocumentation

    onto = _excl_onto(tmp_path)

    def module_names(od):
        return [
            md.ontology.name
            for md in od.reference_documentations[0].module_documentations
        ]

    # Default order: top ontology first
    od = OntologyDocumentation(onto, imported=True)
    assert module_names(od) == ["top", "contributors"]
    refdoc = od.get_refdoc()
    assert refdoc.index("KeptClass") < refdoc.index("excl/Ada")

    # Modules can be given by IRI, version IRI or name
    for module in (
        "http://example.com/excl/contributors",
        "http://example.com/excl/0.1/contributors",
        "contributors",
    ):
        od = OntologyDocumentation(onto, imported=True, module_order=[module])
        assert module_names(od) == ["contributors", "top"], module
        refdoc = od.get_refdoc()
        assert refdoc.index("excl/Ada") < refdoc.index("KeptClass")

    # Ordering combined with exclusion
    od = OntologyDocumentation(
        onto,
        imported=True,
        module_order=["contributors", "top"],
        exclude_modules=["contributors"],
    )
    assert module_names(od) == ["top"]

    # Unknown modules are ignored
    od = OntologyDocumentation(
        onto, imported=True, module_order=["nonexisting", "contributors"]
    )
    assert module_names(od) == ["contributors", "top"]


def test_individuals_grouped_by_class():
    """Individuals are documented under each their class."""
    import owlready2

    from ontopy import World
    from ontopy.ontodoc_rst import ModuleDocumentation

    onto = World().get_ontology("http://example.com/indiv#")
    with onto:

        class Bird(owlready2.Thing):  # pylint: disable=unused-variable
            pass

        class Animal(owlready2.Thing):  # pylint: disable=unused-variable
            pass

        Animal("dog")
        Bird("tweety")
        Animal("eagle")
        onto.eagle.is_a.append(Bird)
        Animal("dodo").deprecated = [True]

    md = ModuleDocumentation(onto)
    groups = [
        (cls.name, [i.name for i in inds], [i.name for i in also])
        for cls, inds, also in md.individuals_by_class()
    ]
    assert groups == [
        ("Animal", ["dog", "eagle"], []),
        ("Bird", ["tweety"], ["eagle"]),
    ]

    refdoc = md.get_refdoc(subsections="individuals")
    lines = refdoc.splitlines()
    headings = [
        (lines[i - 1], line[0])
        for i, line in enumerate(lines)
        if i and line and set(line) <= {"^", '"', "-"} and len(line) > 2
    ]
    # Classes not documented on the page link to the full IRI
    animal = "`Animal <http://example.com/indiv#Animal>`__"
    bird = "`Bird <http://example.com/indiv#Bird>`__"
    assert headings == [
        ("Individuals", "-"),
        (f"Individuals of class {animal}", "^"),
        ("dog", '"'),
        ("eagle", '"'),
        (f"Individuals of class {bird}", "^"),
        ("tweety", '"'),
    ]
    assert "dodo" not in refdoc
    assert "Also: <a href='#eagle'" in refdoc
    # ...while classes documented on the same page link within the page
    assert "Individuals of class `Bird <#Bird>`__" in md.get_refdoc()

    # Entities are marked with their type, for colour coding
    assert refdoc.count('<span class="entity-badge entity-individual">') == 3
    assert '<table class="element-table entity-individual">' in refdoc
    fulldoc = md.get_refdoc()
    assert fulldoc.count('<span class="entity-badge entity-class">') == 2


def test_individual_property_values():
    """Object and data property values of individuals are documented
    after the class membership, while annotations are documented once,
    under the annotations."""
    import owlready2

    from ontopy import World
    from ontopy.ontodoc_rst import ModuleDocumentation

    onto = World().get_ontology("http://example.com/propval#")
    with onto:

        class Animal(owlready2.Thing):  # pylint: disable=unused-variable
            pass

        class hasFriend(  # pylint: disable=invalid-name,unused-variable
            owlready2.ObjectProperty
        ):
            pass

        class hasAge(  # pylint: disable=invalid-name,unused-variable
            owlready2.DataProperty
        ):
            pass

        class nickname(  # pylint: disable=invalid-name,unused-variable
            owlready2.AnnotationProperty
        ):
            pass

        dog = Animal("dog")
        cat = Animal("cat")
        dog.hasFriend = [cat]
        dog.hasAge = [7]
        dog.nickname = ["Fido"]

    refdoc = ModuleDocumentation(onto).get_refdoc()

    def entry(name):
        """Return the table documenting entity `name`."""
        return refdoc.split(f'<div id="{name}">', 1)[1].split("</table>", 1)[0]

    dog_entry = entry("dog")
    annotations, formal = dog_entry.split("Formal description", 1)
    # The annotation is documented once, under the annotations
    assert '<span class="element-table-key">nickname</span>' in annotations
    assert "Fido" in annotations
    assert dog_entry.count("nickname") == 1
    assert dog_entry.count("Fido") == 1
    # Object and data property values follow the class membership
    instance_of = formal.index("Instance of")
    assert formal.index("<a href='#hasFriend'") > instance_of
    assert formal.index("<a href='#cat'") > instance_of
    assert formal.index("<a href='#hasAge'") > instance_of
    assert '<td class="element-table-value">7</td>' in formal
    assert "hasFriend" not in annotations
    assert "hasAge" not in annotations

    # An individual without property values gets no such rows
    cat_entry = entry("cat")
    for name in ("hasFriend", "hasAge", "nickname"):
        assert name not in cat_entry


def test_undeclared_properties_not_documented():
    """Properties that are not declared in the ontology or its imports,
    like Owlready2's built-in rdfs:comment, are not documented, but a
    warning is issued.  Once declared, they are documented."""
    import owlready2
    import pytest

    from ontopy import World
    from ontopy.ontodoc_rst import ModuleDocumentation

    onto = World().get_ontology("http://example.com/undeclared#")
    with onto:

        class Animal(owlready2.Thing):  # pylint: disable=unused-variable
            pass

        Animal.comment = ["A living being."]
        dog = Animal("dog")
        dog.comment = ["A good boy."]

    with pytest.warns(UserWarning, match="rdf-schema#comment") as record:
        refdoc = ModuleDocumentation(onto).get_refdoc()
    # Only one warning per property
    assert sum("rdf-schema#comment" in str(w.message) for w in record) == 1
    assert ".. note::" not in refdoc
    assert "A living being." not in refdoc
    assert "A good boy." not in refdoc

    # Declare rdfs:comment as an annotation property in the ontology
    # pylint: disable=protected-access
    onto._add_obj_triple_spo(
        owlready2.comment.storid,
        owlready2.rdf_type,
        owlready2.owl_annotation_property,
    )
    refdoc = ModuleDocumentation(onto).get_refdoc()
    assert refdoc.count(".. note::") == 2
    assert "A living being." in refdoc
    assert "A good boy." in refdoc
