"""Test the `emmocheck` tool."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType
    from typing import Callable


# if True:
def test_run() -> None:
    """Check that running `emmocheck` works."""
    from ontopy.testutils import ontodir, get_tool_module

    test_file = ontodir / "models.ttl"
    emmocheck = get_tool_module("emmocheck")

    # The main() method will raise an exception on error, so it is
    # sufficient to just call it here

    status = emmocheck.main(["--skip=test_description", str(test_file)])
    assert status == 0

    # This will fail because the ontology does not contain
    # the emmo.properties elucidation, description
    # or conceptualisation.
    status = emmocheck.main([str(test_file)])
    assert status == 1


def test_number_of_rdfslabels(tmp_path) -> None:
    """Check that `test_number_of_rdfslabels` only runs when enabled."""
    from ontopy.testutils import get_tool_module

    emmocheck = get_tool_module("emmocheck")

    ontofile = tmp_path / "rdfslabels.ttl"
    ontofile.write_text(
        """@prefix : <http://example.org/test#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

<http://example.org/test> a owl:Ontology .

:BadClass a owl:Class ;
  rdfs:label "Bad class"@en ;
  rdfs:label "Another label"@en .
""",
        encoding="utf-8",
    )

    configfile = tmp_path / "emmocheck.yml"
    configfile.write_text("skip:\n  - test_*\n", encoding="utf-8")

    status = emmocheck.main(
        [
            "--configfile",
            str(configfile),
            str(ontofile),
        ]
    )
    assert status == 0

    status = emmocheck.main(
        [
            "--configfile",
            str(configfile),
            "--enable=test_number_of_rdfslabels",
            str(ontofile),
        ]
    )
    assert status == 1


def test_preflabel_checks(tmp_path) -> None:
    """Check prefLabel checks run by default and label checks are opt-in."""
    from ontopy.testutils import get_tool_module

    emmocheck = get_tool_module("emmocheck")

    ok_ontofile = tmp_path / "preflabel_ok.ttl"
    ok_ontofile.write_text(
        """@prefix : <http://example.org/test#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

<http://example.org/test> a owl:Ontology .

:prefLabel a owl:AnnotationProperty .

:MyClass a owl:Class ;
  rdfs:label "not CamelCase"@en ;
    :prefLabel "MyClass"@en .

:hasPart a owl:ObjectProperty ;
  rdfs:label "NotLowerCamel"@en ;
    :prefLabel "hasPart"@en .
""",
        encoding="utf-8",
    )

    bad_ontofile = tmp_path / "preflabel_bad.ttl"
    bad_ontofile.write_text(
        """@prefix : <http://example.org/test#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

<http://example.org/test> a owl:Ontology .

:prefLabel a owl:AnnotationProperty .

:MyClass a owl:Class ;
  rdfs:label "MyClass"@en ;
    :prefLabel "notCamelCase"@en .

:hasPart a owl:ObjectProperty ;
  rdfs:label "hasPart"@en ;
    :prefLabel "NotLowerCamel"@en .
""",
        encoding="utf-8",
    )

    label_ok_ontofile = tmp_path / "label_ok.ttl"
    label_ok_ontofile.write_text(
        """@prefix : <http://example.org/test#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

<http://example.org/test> a owl:Ontology .

:prefLabel a owl:AnnotationProperty .

:MyClass a owl:Class ;
    rdfs:label "not CamelCase"@en ;
        :prefLabel "MyClass"@en .

:hasPart a owl:ObjectProperty ;
  rdfs:label "hasPart"@en ;
    :prefLabel "hasPart"@en .

:isGoodAnnotation a owl:AnnotationProperty ;
    rdfs:label "isGoodAnnotation"@en ;
        :prefLabel "isGoodAnnotation"@en .

""",
        encoding="utf-8",
    )

    non_object_bad_ontofile = tmp_path / "property_preflabel_non_object.ttl"
    non_object_bad_ontofile.write_text(
        """@prefix : <http://example.org/test#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

<http://example.org/test> a owl:Ontology .

:prefLabel a owl:AnnotationProperty .

:hasBadDatatype a owl:DatatypeProperty ;
    :prefLabel "NotLowerCamel"@en .

:hasGoodObject a owl:ObjectProperty ;
    :prefLabel "hasGoodObject"@en .
""",
        encoding="utf-8",
    )

    configfile = tmp_path / "emmocheck.yml"
    configfile.write_text("skip:\n  - test_*\n", encoding="utf-8")

    status = emmocheck.main(
        [
            "--configfile",
            str(configfile),
            str(ok_ontofile),
        ]
    )
    assert status == 0

    status = emmocheck.main(
        [
            "--configfile",
            str(configfile),
            str(label_ok_ontofile),
        ]
    )
    assert status == 0

    status = emmocheck.main(
        [
            "--configfile",
            str(configfile),
            "--enable=test_class_label",
            "--enable=test_object_property_label",
            str(bad_ontofile),
        ]
    )
    assert status == 1

    status = emmocheck.main(
        [
            "--configfile",
            str(configfile),
            "--enable=test_class_label",
            "--enable=test_object_property_label",
            str(label_ok_ontofile),
        ]
    )
    assert status == 1

    status = emmocheck.main(
        [
            "--configfile",
            str(configfile),
            "--enable=test_property_preflabel",
            str(non_object_bad_ontofile),
        ]
    )
    assert status == 1


def test_ignore_namespace_applies_to_all_tests(tmp_path) -> None:
    """Check that --ignore-namespace skips matching entities for enabled tests."""
    from emmopy import emmocheck as emmocheck_module
    from ontopy.testutils import get_tool_module

    emmocheck = get_tool_module("emmocheck")

    def run_emmocheck(args):
        emmocheck_module.TestEMMOConventions.config = {}
        return emmocheck.main(args)

    ontofile = tmp_path / "ignore_namespace.ttl"
    ontofile.write_text(
        """@prefix : <http://example.org/test#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

<http://example.org/test> a owl:Ontology .

:badclass a owl:Class ;
    rdfs:label "bad class"@en .

<http://example.org/test/child#badchild> a owl:Class ;
    rdfs:label "bad child"@en .
""",
        encoding="utf-8",
    )

    status = run_emmocheck(["--enable=test_class_label", str(ontofile)])
    assert status == 1

    status = run_emmocheck(
        [
            "--enable=test_class_label",
            "--ignore-namespace",
            "http://example.org/test",
            str(ontofile),
        ]
    )
    assert status == 1

    status = run_emmocheck(
        [
            "--enable=test_class_label",
            "--ignore-namespace",
            "http://example.org/test/child",
            str(ontofile),
        ]
    )
    assert status == 1


def test_enable_disable_tests_still_work(tmp_path) -> None:
    """Check that enable/skip configuration still works across invocations."""
    from ontopy.testutils import get_tool_module

    emmocheck = get_tool_module("emmocheck")
    from emmopy import emmocheck as emmocheck_module

    def run_emmocheck(args):
        emmocheck_module.TestEMMOConventions.config = {}
        return emmocheck.main(args)

    ontofile = tmp_path / "enable_disable.ttl"
    ontofile.write_text(
        """@prefix : <http://example.org/test#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

<http://example.org/test> a owl:Ontology .

:badclass a owl:Class ;
    rdfs:label "bad class"@en .
""",
        encoding="utf-8",
    )

    configfile = tmp_path / "emmocheck.yml"
    configfile.write_text("skip:\n  - test_*\n", encoding="utf-8")

    status = run_emmocheck(
        [
            "--configfile",
            str(configfile),
            str(ontofile),
        ]
    )
    assert status == 0

    status = run_emmocheck(
        [
            "--configfile",
            str(configfile),
            "--enable=test_class_label",
            str(ontofile),
        ]
    )
    assert status == 1


def test_ignore_namespace_from_config(tmp_path) -> None:
    """Check that ignore_namespace can be configured from YAML."""
    from ontopy.testutils import get_tool_module

    emmocheck = get_tool_module("emmocheck")
    from emmopy import emmocheck as emmocheck_module

    def run_emmocheck(args):
        emmocheck_module.TestEMMOConventions.config = {}
        return emmocheck.main(args)

    ontofile = tmp_path / "ignore_namespace_config.ttl"
    ontofile.write_text(
        """@prefix : <http://example.org/test#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

<http://example.org/test> a owl:Ontology .

:badclass a owl:Class ;
    rdfs:label "bad class"@en .
""",
        encoding="utf-8",
    )

    configfile = tmp_path / "emmocheck.yml"
    configfile.write_text(
        "ignore_namespace:\n  - http://example.org/test\n",
        encoding="utf-8",
    )

    status = run_emmocheck(
        [
            "--configfile",
            str(configfile),
            "--enable=test_class_label",
            "--skip=test_*",
            str(ontofile),
        ]
    )
    assert status == 0


def test_unique_labels(tmp_path) -> None:
    """Check unique-label behavior using ontology fixtures from testonto."""
    from pathlib import Path

    from emmopy import emmocheck as emmocheck_module
    from ontopy.testutils import get_tool_module, ontodir

    emmocheck = get_tool_module("emmocheck")

    def run_emmocheck(args):
        emmocheck_module.TestEMMOConventions.config = {}
        return emmocheck.main(args)

    def run_case(
        ontofile,
        expected_status,
        labels=None,
        skipmodules=None,
    ):
        configfile = tmp_path / f"{Path(ontofile).stem}_emmocheck.yml"
        lines = ["skip:", "  - test_*"]
        test_unique_labels_config = {}
        if labels:
            test_unique_labels_config["labels"] = list(labels)
        if skipmodules:
            test_unique_labels_config["skipmodules"] = list(skipmodules)
        if test_unique_labels_config:
            lines.append("test_unique_labels:")
            for key, values in test_unique_labels_config.items():
                lines.append(f"  {key}:")
                for v in values:
                    lines.append(f"    - {v}")
        configfile.write_text("\n".join(lines) + "\n", encoding="utf-8")

        args = [
            "--configfile",
            str(configfile),
            "--enable=test_unique_labels",
            str(ontodir / ontofile),
        ]
        status = run_emmocheck(args)
        assert status == expected_status

    run_case("animal.ttl", 0)
    # minischema does not have prefLabels, but labels
    run_case("minischema.ttl", 1)
    run_case("minischema.ttl", 0, labels=("label",))
    run_case("minischema.ttl", 1, labels=("label", "prefLabel"))
    run_case(
        "minischema.ttl",
        0,
        labels=("label",),
        skipmodules=("schema.org",),
    )


def test_skip_foreign_namespaces(tmp_path) -> None:
    """Check that entities from foreign namespaces are skipped by default."""
    from emmopy import emmocheck as emmocheck_module
    from ontopy.testutils import get_tool_module

    emmocheck = get_tool_module("emmocheck")

    def run_emmocheck(args):
        emmocheck_module.TestEMMOConventions.config = {}
        return emmocheck.main(args)

    ontofile = tmp_path / "foreign_namespace.ttl"
    ontofile.write_text(
        """@prefix : <http://example.org/test#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

<http://example.org/test> a owl:Ontology .

:GoodClass a owl:Class ;
    rdfs:label "GoodClass"@en .

<http://example.org/test/child#GoodChild> a owl:Class ;
    rdfs:label "GoodChild"@en .

<http://example.org/foreign#badclass> a owl:Class ;
    rdfs:label "bad class"@en .
""",
        encoding="utf-8",
    )
    skipall = tmp_path / "skipall.yml"
    skipall.write_text("skip:\n  - test_*\n", encoding="utf-8")
    args = ["--enable=test_class_label", str(ontofile)]

    assert run_emmocheck(["-c", str(skipall), *args]) == 0
    assert (
        run_emmocheck(
            ["-c", str(skipall), "--no-skip-foreign-namespaces"] + args
        )
        == 1
    )

    configfile = tmp_path / "emmocheck.yml"
    configfile.write_text(
        "skip:\n  - test_*\nskip_foreign_namespaces: false\n",
        encoding="utf-8",
    )
    assert run_emmocheck(["-c", str(configfile), *args]) == 1
    assert (
        run_emmocheck(
            ["-c", str(configfile), "--skip-foreign-namespaces"] + args
        )
        == 0
    )


def test_skip_foreign_namespaces_check_imported(tmp_path) -> None:
    """Check that namespaces of imported ontologies are not considered
    foreign with --check-imported."""
    from emmopy import emmocheck as emmocheck_module
    from ontopy.testutils import get_tool_module

    emmocheck = get_tool_module("emmocheck")

    def run_emmocheck(args):
        emmocheck_module.TestEMMOConventions.config = {}
        return emmocheck.main(args)

    (tmp_path / "main.ttl").write_text(
        """@prefix : <http://example.org/main#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

<http://example.org/main> a owl:Ontology ;
    owl:imports <http://example.org/sub> .

:GoodClass a owl:Class ;
    rdfs:label "GoodClass"@en .

<http://example.org/foreign#badclass> a owl:Class ;
    rdfs:label "bad class"@en .
""",
        encoding="utf-8",
    )
    (tmp_path / "sub.ttl").write_text(
        """@prefix : <http://example.org/sub#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

<http://example.org/sub> a owl:Ontology .

:SubClass a owl:Class ;
    rdfs:label "SubClass"@en .
""",
        encoding="utf-8",
    )
    (tmp_path / "catalog-v001.xml").write_text(
        """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<catalog prefer="public" xmlns="urn:oasis:names:tc:entity:xmlns:xml:catalog">
  <uri name="http://example.org/sub" uri="sub.ttl"/>
</catalog>
""",
        encoding="utf-8",
    )
    configfile = tmp_path / "emmocheck.yml"
    configfile.write_text("skip:\n  - test_*\n", encoding="utf-8")
    args = [
        "-c",
        str(configfile),
        "--local",
        "--check-imported",
        "--enable=test_class_label",
        str(tmp_path / "main.ttl"),
    ]

    # The foreign class is skipped, while the imported class is checked
    assert run_emmocheck(args) == 0
    assert emmocheck_module.TestEMMOConventions.own_namespaces == (
        "http://example.org/main",
        "http://example.org/sub",
    )
    assert run_emmocheck(["--no-skip-foreign-namespaces", *args]) == 1


def test_is_foreign_entity() -> None:
    """Check corner cases of TestEMMOConventions.is_foreign_entity()."""
    from types import SimpleNamespace

    from emmopy.emmocheck import TestEMMOConventions

    class Checker(TestEMMOConventions):
        """Test case with custom namespaces."""

        def runTest(self):  # pylint: disable=invalid-name
            """Dummy test."""

    checker = Checker()
    entity = SimpleNamespace(iri="http://example.org/other#A")

    checker.own_namespaces = ()
    assert not checker.is_foreign_entity(entity)

    checker.own_namespaces = ("http://example.org/test",)
    assert not checker.is_foreign_entity(SimpleNamespace())  # no iri
    assert checker.is_foreign_entity(entity)
    assert checker.is_foreign_entity(
        SimpleNamespace(iri="http://example.org/testing#A")
    )
    assert not checker.is_foreign_entity(
        SimpleNamespace(iri="http://example.org/test#A")
    )
    assert not checker.is_foreign_entity(
        SimpleNamespace(iri="http://example.org/test/child#A")
    )
    # The ontology itself
    assert not checker.is_foreign_entity(
        SimpleNamespace(iri="http://example.org/test")
    )


def test_invalid_ignore_namespace_config(tmp_path) -> None:
    """Check that an invalid `ignore_namespace` config value is ignored."""
    from emmopy import emmocheck as emmocheck_module
    from ontopy.testutils import get_tool_module

    emmocheck = get_tool_module("emmocheck")
    emmocheck_module.TestEMMOConventions.config = {}

    ontofile = tmp_path / "onto.ttl"
    ontofile.write_text(
        """@prefix : <http://example.org/test#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

<http://example.org/test> a owl:Ontology .

:GoodClass a owl:Class ;
    rdfs:label "GoodClass"@en .
""",
        encoding="utf-8",
    )
    configfile = tmp_path / "emmocheck.yml"
    configfile.write_text(
        "skip:\n  - test_*\nignore_namespace: 42\n", encoding="utf-8"
    )
    status = emmocheck.main(
        ["-c", str(configfile), "--enable=test_class_label", str(ontofile)]
    )
    assert status == 0
    assert emmocheck_module.TestEMMOConventions.ignore_namespace == []


def test_undeclared_properties(tmp_path, capsys) -> None:
    """Check that undeclared properties are reported, and that the other
    checks still work on values of undeclared properties."""
    from ontopy.testutils import get_tool_module

    emmocheck = get_tool_module("emmocheck")

    header = """@prefix : <http://example.org/test#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .

<http://example.org/test> a owl:Ontology .

:MyClass a owl:Class ;
  skos:prefLabel "MyClass"@en .
"""
    undeclared_file = tmp_path / "undeclared.ttl"
    undeclared_file.write_text(header, encoding="utf-8")
    declared_file = tmp_path / "declared.ttl"
    declared_file.write_text(
        header + "\nskos:prefLabel a owl:AnnotationProperty .\n",
        encoding="utf-8",
    )

    configfile = tmp_path / "emmocheck.yml"
    configfile.write_text("skip:\n  - test_*\n", encoding="utf-8")

    def run(ontofile, *args):
        return emmocheck.main(
            ["--configfile", str(configfile), *args, str(ontofile)]
        )

    # The undeclared skos:prefLabel is reported, with the entity using it
    capsys.readouterr()
    assert run(undeclared_file, "--enable=test_undeclared_properties") == 1
    err = capsys.readouterr().err
    assert "http://www.w3.org/2004/02/skos/core#prefLabel" in err
    assert "used as a property, but not declared" in err
    assert "http://example.org/test#MyClass" in err

    # Undeclared properties on the ontology header are also reported
    header_file = tmp_path / "header.ttl"
    header_file.write_text(
        header.replace(
            "<http://example.org/test> a owl:Ontology .",
            "<http://example.org/test> a owl:Ontology ;\n"
            '  <http://purl.org/dc/terms/creator> "Someone" .',
        ),
        encoding="utf-8",
    )
    capsys.readouterr()
    assert run(header_file, "--enable=test_undeclared_properties") == 1
    err = capsys.readouterr().err
    assert "http://purl.org/dc/terms/creator" in err

    # Other checks still see the values of the undeclared skos:prefLabel
    assert run(undeclared_file, "--enable=test_number_of_labels") == 0

    # No failure when skos:prefLabel is declared
    assert run(declared_file, "--enable=test_undeclared_properties") == 0

    # ...or when it is listed as an exception
    configfile.write_text(
        "skip:\n  - test_*\n"
        "test_undeclared_properties:\n  exceptions:\n"
        "    - http://www.w3.org/2004/02/skos/core#prefLabel\n",
        encoding="utf-8",
    )
    assert run(undeclared_file, "--enable=test_undeclared_properties") == 0
