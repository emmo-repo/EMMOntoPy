# -*- coding: utf-8 -*-
# pylint: disable=too-many-lines,invalid-name
"""
A module for testing an ontology against conventions defined for EMMO.

A YAML file can be provided with additional test configurations.

Toplevel keywords in the YAML file:

  - `skip`: List of tests to skip
  - `enable`: List of tests to enable
  - `ignore_namespace`: List of namespaces to ignore for all checks
  - `skip_foreign_namespaces`: Whether to skip entities whose IRI does not
    belong to the namespace of the checked ontology (or, with
    --check-imported, of one of its imported ontologies).  Such entities,
    e.g. `dcmitype:Text`, are typically only mapped to and not described by
    the ontology.  Sub-namespaces (like `<base>/child#`) are considered to
    belong to the namespace.  Default: true.
  - `<test_name>`: A name of a test. Recognised nested keywords are:
    - `exceptions`: List of entities in the ontology to skip. Should be written
      as `<ns0>.<name>`, where `<ns0>` is the last component of the base IRI
      and `<name>` is the name of the entity.
    - `skipmodules`: List of module names/namespaces to skip the test for.
      The modul names may be written either as the full module IRI or
      as the last component of the module IRI.
    - `labels`: List of annotation properties to check for uniqueness. This
      is only used for the `test_unique_labels` test. Default: `["prefLabel"]`.

Example configuration file:

    test_description:
      skipmodules:
        - manufacturing
        - conformityassessment

    test_unit_dimensions:
      exceptions:
        - myunits.MyUnitCategory1
        - myunits.MyUnitCategory2

    skip:
      - name_of_test_to_skip

    enable:
      - name_of_test_to_enable

"""

import sys
import re
import unittest
import itertools
import argparse
import fnmatch
import types

import owlready2

from ontopy.ontology import World
from ontopy.patch import get_preferred_label as get_label
from ontopy import onto_path

try:
    from ontopy.colortest import ColourTextTestRunner as TextTestRunner
except ImportError:
    from unittest import TextTestRunner


def format_issue(entity, prop, problem, **details) -> str:
    """Return a structured, consistently formatted failure message.

    Each field is written on its own line as an aligned `key: value`
    pair, such that it is easy to see what is wrong with which property
    of which entity.

    Arguments:
        entity: IRI (or other identifier) of the entity with the issue.
        prop: The (annotation) property that the issue concerns.
        problem: Short description of what is wrong.
        details: Additional `key=value` fields to include. Underscores
            in keys are shown as spaces. Fields with value None are left out.

    Returns:
        Error message.
    """
    fields = {"entity": entity, "property": prop, "problem": problem}
    fields.update(
        (key.replace("_", " "), value)
        for key, value in details.items()
        if value is not None
    )
    width = max(len(key) for key in fields) + 1
    return "\n".join(
        f"{key + ':':<{width}} {value}" for key, value in fields.items()
    )


def fmt_literal(value) -> str:
    """Return `value` formatted like a Turtle literal, e.g. 'label'@en."""
    lang = getattr(value, "lang", None)
    return f"{str(value)!r}@{lang}" if lang else repr(str(value))


# Namespaces whose terms are built into RDF/OWL and need no declaration
BUILTIN_NAMESPACES = (
    "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "http://www.w3.org/2000/01/rdf-schema#",
    "http://www.w3.org/2002/07/owl#",
    "http://www.w3.org/2001/XMLSchema#",
)

# Types that declare an IRI as a property
PROPERTY_TYPES = (
    "http://www.w3.org/1999/02/22-rdf-syntax-ns#Property",
    "http://www.w3.org/2002/07/owl#ObjectProperty",
    "http://www.w3.org/2002/07/owl#DatatypeProperty",
    "http://www.w3.org/2002/07/owl#AnnotationProperty",
    "http://www.w3.org/2002/07/owl#OntologyProperty",
)

# Namespace of the in-memory ontology holding automatic declarations
AUTODECLARED_IRI = "http://emmocheck.invalid/autodeclared"


def find_undeclared_properties(onto, check_imported=False) -> dict:
    """Return properties that are used, but not declared, in `onto`.

    A property is declared if it is typed as rdf:Property,
    owl:ObjectProperty, owl:DatatypeProperty, owl:AnnotationProperty or
    owl:OntologyProperty anywhere in the world, or if it is a property
    known to Owlready2. Properties in the RDF, RDFS, OWL and XSD
    namespaces are built in and never reported.

    Arguments:
        onto: The ontology to check.
        check_imported: Whether to also check usage in imported ontologies.

    Returns:
        Dict mapping the IRI of each undeclared property to a sorted list
        of IRIs of the subjects that use it.
    """
    world = onto.world
    ontologies = [onto]
    if check_imported:
        ontologies.extend(onto.get_imported_ontologies(recursive=True))
    graphs = [o.graph.c for o in ontologies]
    # pylint: disable=protected-access
    type_ids = {world._abbreviate(iri, False) for iri in PROPERTY_TYPES}
    execute = world.graph.execute

    def rows(query, *params):
        """Return the first column of all rows of `query`."""
        return {row[0] for row in execute(query, params).fetchall()}

    predicates = set()
    for graph in graphs:
        predicates.update(rows("SELECT DISTINCT p FROM quads WHERE c=?", graph))

    undeclared = {}
    for pid in predicates:
        iri = world._unabbreviate(pid)
        if iri.startswith(BUILTIN_NAMESPACES):
            continue
        if isinstance(world[iri], owlready2.prop.PropertyClass):
            continue
        rdftypes = rows(
            "SELECT o FROM quads WHERE s=? AND p=?", pid, owlready2.rdf_type
        )
        if rdftypes & type_ids:
            continue
        subjects = set()
        for graph in graphs:
            subjects.update(
                rows(
                    "SELECT DISTINCT s FROM quads WHERE p=? AND c=?", pid, graph
                )
            )
        undeclared[iri] = sorted(world._unabbreviate(sid) for sid in subjects)
    return undeclared


def declare_annotation_properties(world, iris):
    """Declare `iris` as annotation properties in an in-memory ontology.

    This lets the checks access undeclared properties (like an undeclared
    skos:prefLabel) via Owlready2, such that the rest of the checks can
    run normally. The checked ontology itself is not modified.
    """
    autodeclared = world.get_ontology(AUTODECLARED_IRI)
    for iri in iris:
        sep = "#" if "#" in iri else "/"
        base, name = iri.rsplit(sep, 1)
        if not name:
            continue
        with autodeclared.get_namespace(base + sep):
            types.new_class(name, (owlready2.AnnotationProperty,))


class TestEMMOConventions(unittest.TestCase):
    """Base class for testing an ontology against EMMO conventions."""

    config = {}  # configurations
    ignore_namespace = []
    # Maps IRIs of undeclared properties to the subjects using them.
    # Set by main(). If None, it is computed by test_undeclared_properties.
    undeclared_properties = None
    skip_foreign_namespaces = True
    own_namespaces = ()  # base IRIs (without trailing #/) of checked ontologies

    def get_config(self, string, default=None):
        """Returns the configuration specified by `string`.

        If configuration is not found in the configuration file, `default` is
        returned.

        Sub-configurations can be accessed by separating the components with
        dots, like "test_namespace.exceptions".
        """
        result = self.config
        try:
            for token in string.split("."):
                result = result[token]
        except KeyError:
            return default
        return result

    def missing_annotation_msg(self, names, testname):
        """Return a failure message for when none of the annotation
        properties in `names` are declared in the ontology or its imports.

        Arguments:
            names: Python names of the annotation properties looked for.
            testname: Name of the test that failed.
        """
        # pylint: disable=protected-access
        imported = [o.base_iri for o in self.onto.get_imported_ontologies(True)]
        known = sorted(
            name
            for name, prop in self.onto.world._props.items()
            if isinstance(prop, owlready2.AnnotationPropertyClass)
        )
        return format_issue(
            entity=f"{self.onto.base_iri} (ontology)",
            prop=" | ".join(names),
            problem="annotation property neither used nor declared in "
            "ontology or imports",
            imported=", ".join(imported) or "none",
            known=", ".join(known) or "none",
            fix=(
                "use it, import an ontology that declares it, "
                f"or skip {testname}"
            ),
        )

    def is_foreign_entity(self, entity):
        """Return whether `entity` does not belong to the namespace of any of
        the checked ontologies (see `own_namespaces`)."""
        entity_iri = getattr(entity, "iri", None)
        if entity_iri is None or not self.own_namespaces:
            return False
        for base in self.own_namespaces:
            # An exact match is the IRI of the ontology itself
            if entity_iri.startswith(base) and entity_iri[
                len(base) : len(base) + 1
            ] in ("", "#", "/"):
                return False
        return True

    def should_skip_entity(self, entity):
        """Return whether an entity should be ignored because of namespace."""
        if self.skip_foreign_namespaces and self.is_foreign_entity(entity):
            return True

        if not self.ignore_namespace:
            return False

        entity_iri = getattr(entity, "iri", None)
        if entity_iri is None:
            return False

        entity_namespace = entity_iri
        if "#" in entity_iri:
            entity_namespace = entity_iri.rsplit("#", 1)[0] + "#"
        elif "/" in entity_iri:
            entity_namespace = entity_iri.rsplit("/", 1)[0] + "/"

        for namespace in self.ignore_namespace:
            namespace = namespace.strip()
            if not namespace:
                continue

            variants = {namespace}
            if namespace.endswith(("#", "/")):
                variants.add(namespace.rstrip("#/"))
            else:
                variants.update((namespace + "#", namespace + "/"))

            if entity_iri in variants or entity_namespace in variants:
                return True

        return False


class TestSyntacticEMMOConventions(TestEMMOConventions):
    """Test syntactic EMMO conventions."""

    def test_undeclared_properties(self):
        """Check that all used properties are declared.

        A property, like skos:prefLabel, must be declared, e.g. as an
        owl:AnnotationProperty, owl:ObjectProperty or owl:DatatypeProperty,
        either in the ontology or in one of its imports.

        Undeclared properties are declared as annotation properties in
        memory before the checks run, so that the other checks still work.

        Configurations:
        - exceptions: IRIs of undeclared properties to ignore.
        """
        exceptions = set(
            self.get_config("test_undeclared_properties.exceptions", ())
        )
        undeclared = self.undeclared_properties
        if undeclared is None:
            undeclared = find_undeclared_properties(
                self.onto, self.check_imported
            )
        maxshown = 5
        for iri, subjects in sorted(undeclared.items()):
            if iri in exceptions:
                continue
            subjects = [
                s
                for s in subjects
                if not self.should_skip_entity(types.SimpleNamespace(iri=s))
            ]
            if not subjects:
                continue
            used_by = ", ".join(subjects[:maxshown])
            if len(subjects) > maxshown:
                used_by += f" (and {len(subjects) - maxshown} more)"
            with self.subTest(property=iri):
                self.fail(
                    format_issue(
                        entity=iri,
                        prop="rdf:type",
                        problem="used as a property, but not declared",
                        used_by=used_by,
                        fix=(
                            f"declare it, e.g. `<{iri}> a "
                            "owl:AnnotationProperty .`, or import an "
                            "ontology that declares it"
                        ),
                    )
                )

    def test_unique_labels(self):
        """Check that configured labels are unique within each namespace.

        This also checks imported ontologies. Modules/namespaces can be
        skipped via the `test_unique_labels.skipmodules` configuration
        in the YAML file.

        Configurations:
        - labels: annotation properties to validate. Default: `["prefLabel"]`.
        - exceptions: full names of entities to ignore.
        - skipmodules: namespaces to ignore.
        """
        testname = "test_unique_labels"
        exceptions = set()
        exceptions.update(self.get_config(f"{testname}.exceptions", ()))
        labels = self.get_config(f"{testname}.labels", ("prefLabel",))
        if isinstance(labels, str):
            labels = (labels,)

        for label in labels:
            if (
                label
                not in self.onto.world._props  # pylint: disable=protected-access
            ):
                self.fail(self.missing_annotation_msg([label], testname))

        def checker(onto, label):

            seen = {}
            entities = itertools.chain(
                onto.classes(),
                onto.object_properties(),
                onto.data_properties(),
                onto.individuals(),
                onto.annotation_properties(),
            )
            for entity in entities:
                if entity in visited:
                    continue
                if self.should_skip_entity(entity):
                    continue
                if hasattr(entity, "deprecated") and bool(
                    entity.deprecated.first()
                ):
                    continue
                visited.add(entity)

                r = repr(entity)
                if r in exceptions or skipmodule(
                    self, "test_unique_labels", entity
                ):
                    continue

                for lab in getattr(entity, label, []):
                    key = (str(lab), getattr(lab, "lang", None))
                    duplicate_entity = seen.get(key)
                    duplicate_iri = getattr(duplicate_entity, "iri", None)
                    entity_iri = getattr(entity, "iri", None)
                    with self.subTest(
                        label_property=label,
                        label_value=key[0],
                        lang=key[1],
                        entity=entity_iri,
                        duplicate_with=duplicate_iri,
                    ):
                        same_iri = (
                            duplicate_iri is not None
                            and duplicate_iri == entity_iri
                        )
                        if duplicate_entity and not same_iri:
                            self.fail(
                                format_issue(
                                    entity=entity_iri,
                                    prop=label,
                                    problem="duplicated value in namespace",
                                    value=fmt_literal(lab),
                                    also_used_by=duplicate_iri,
                                    namespace=onto.base_iri,
                                )
                            )
                    seen[key] = entity

            for imp_onto in onto.imported_ontologies:
                if imp_onto not in visited_onto[label]:
                    visited_onto[label].add(imp_onto)
                    checker(imp_onto, label)

        for label in labels:
            visited = set()
            visited_onto = {label: {self.onto}}
            checker(self.onto, label)

    def test_number_of_labels(self):
        """Check that all entities have one and only one prefLabel.

        The only allowed exception is entities who's representation
        starts with "owl.".
        """
        exceptions = set()
        exceptions.update(
            self.get_config("test_number_of_labels.exceptions", ())
        )
        if (
            "prefLabel"
            in self.onto.world._props  # pylint: disable=protected-access
        ):
            for entity in self.onto.classes(self.check_imported):
                if self.should_skip_entity(entity):
                    continue
                # Skip concepts from exceptions and common w3c vocabularies
                vocabs = (
                    "owl.",
                    "0.1.",
                    "bibo.",
                    "core.",
                    "terms.",
                    "vann.",
                    "schema.org",
                )
                r = repr(entity)
                if r in exceptions or any(r.startswith(v) for v in vocabs):
                    continue

                #    if repr(entity) not in exceptions:
                with self.subTest(
                    entity=entity,
                    label=get_label(entity),
                    prefLabels=entity.prefLabel,
                ):
                    if not repr(entity).startswith("owl."):
                        values = list(getattr(entity, "prefLabel", []))
                        if len(values) != 1:
                            self.fail(
                                format_issue(
                                    entity=entity.iri,
                                    prop="prefLabel",
                                    problem=(
                                        "missing"
                                        if not values
                                        else f"{len(values)} values, "
                                        "expected exactly 1"
                                    ),
                                    values=(
                                        ", ".join(map(fmt_literal, values))
                                        if values
                                        else None
                                    ),
                                )
                            )
        else:
            self.fail(
                self.missing_annotation_msg(
                    ["prefLabel"], "test_number_of_labels"
                )
            )

    def test_number_of_rdfslabels(self):
        """Check that all entities have one and only one rdfs:label.

        The only allowed exception is entities who's representation
        starts with "owl.".
        """
        exceptions = set()
        exceptions.update(
            self.get_config("test_number_of_rdfslabels.exceptions", ())
        )
        for entity in self.onto.classes(self.check_imported):
            if self.should_skip_entity(entity):
                continue
            # Skip concepts from exceptions and common w3c vocabularies
            vocabs = (
                "owl.",
                "0.1.",
                "bibo.",
                "core.",
                "terms.",
                "vann.",
                "schema.org",
            )
            r = repr(entity)
            if r in exceptions or any(r.startswith(v) for v in vocabs):
                continue

            with self.subTest(entity=entity, label=get_label(entity)):
                if not repr(entity).startswith("owl."):
                    self.assertEqual(1, len(entity.label))

    def test_class_label(self):
        """Check that class labels are CamelCase and valid identifiers.

        For CamelCase, we are currently only checking that the labels
        start with upper case.
        """
        exceptions = set(
            (
                "0-manifold",  # not needed in 1.0.0-beta
                "1-manifold",
                "2-manifold",
                "3-manifold",
                "C++",
                "3DPrinting",
            )
        )
        exceptions.update(self.get_config("test_class_label.exceptions", ()))

        for cls in self.onto.classes(self.check_imported):
            if self.should_skip_entity(cls):
                continue
            for label in cls.label + getattr(cls, "prefLabel", []):
                if str(label) not in exceptions:
                    with self.subTest(entity=cls, label=label):
                        self.assertTrue(label.isidentifier())
                        self.assertTrue(label[0].isupper())

    def test_object_property_label(self):
        """Check that object property labels are lowerCamelCase.

        Allowed exceptions: "EMMORelation"

        If they start with "has" or "is" they should be followed by a
        upper case letter.

        If they start with "is" they should also end with "Of".
        """
        exceptions = set(("EMMORelation",))
        exceptions.update(
            self.get_config("test_object_property_label.exceptions", ())
        )

        for obj_prop in self.onto.object_properties():
            if self.should_skip_entity(obj_prop):
                continue
            if repr(obj_prop) not in exceptions:
                for label in obj_prop.label:
                    with self.subTest(entity=obj_prop, label=label):
                        self.assertTrue(
                            label[0].islower(), "label start with lowercase"
                        )
                        if label.startswith("has"):
                            self.assertTrue(
                                label[3].isupper(),
                                'what follows "has" must be "uppercase"',
                            )
                        if label.startswith("is"):
                            self.assertTrue(
                                label[2].isupper(),
                                'what follows "is" must be "uppercase"',
                            )
                            self.assertTrue(
                                label.endswith(("Of", "With")),
                                'should end with "Of" or "With"',
                            )

    def test_class_preflabel(self):
        """Check that class prefLabels are CamelCase and valid identifiers.

        For CamelCase, we are currently only checking that the labels
        start with upper case.
        """
        exceptions = set(
            (
                "0-manifold",  # not needed in 1.0.0-beta
                "1-manifold",
                "2-manifold",
                "3-manifold",
                "C++",
                "3DPrinting",
            )
        )
        exceptions.update(
            self.get_config("test_class_preflabel.exceptions", ())
        )

        for cls in self.onto.classes(self.check_imported):
            if self.should_skip_entity(cls):
                continue
            for label in getattr(cls, "prefLabel", []):
                if str(label) not in exceptions:
                    with self.subTest(entity=cls, label=label):
                        self.assertTrue(label.isidentifier())
                        self.assertTrue(label[0].isupper())

    def test_property_preflabel(self):
        """Check that property prefLabels are lowerCamelCase.

        Allowed exceptions: "EMMORelation"

        If they start with "has" or "is" they should be followed by a
        upper case letter.

        """
        exceptions = set(("EMMORelation",))
        exceptions.update(
            self.get_config("test_property_preflabel.exceptions", ())
        )

        properties = itertools.chain(
            self.onto.object_properties(),
            self.onto.data_properties(),
            self.onto.annotation_properties(),
        )
        for prop in properties:
            if self.should_skip_entity(prop):
                continue
            if repr(prop) not in exceptions:
                for label in getattr(prop, "prefLabel", []):
                    with self.subTest(entity=prop, label=label):
                        self.assertTrue(
                            label[0].islower(), "label start with lowercase"
                        )
                        if label.startswith("has"):
                            self.assertTrue(
                                label[3].isupper(),
                                'what follows "has" must be "uppercase"',
                            )
                        if label.startswith("is"):
                            self.assertTrue(
                                label[2].isupper(),
                                'what follows "is" must be "uppercase"',
                            )


class TestFunctionalEMMOConventions(TestEMMOConventions):
    """Test functional EMMO conventions."""

    def test_description(self):
        """Check that all entities have a description.

        A description is either an emmo:elucidation, an
        emmo:definition or an emmo:conceptualisation.

        Exceptions include entities from standard w3c vocabularies.

        Note that after EMMO 1.0.4, the original IRIs of elucidation,
        definition and conceptualisation
        have been deprecated and replaced by emmo:elucidation, emmo:definition
        and emmo:conceptualisation.
        If you have updated to EMMO 1.0.4 or later, you should update your
        ontology to use the new IRIs (e.g. replace
        emmo:EMMO_967080e5_2f42_4eb2_a3a9_c58143e835f9" with emmo:elucidation).

        """
        # pylint: disable=invalid-name
        MeasurementUnit = (
            self.onto.MeasurementUnit
            if "MeasurementUnit" in self.onto
            else None
        )
        exceptions = set()
        exceptions.update(self.get_config("test_description.exceptions", ()))
        props = self.onto.world._props  # pylint: disable=protected-access
        descriptions = [
            "EMMO_967080e5_2f42_4eb2_a3a9_c58143e835f9",
            "EMMO_31252f35_c767_4b97_a877_1235076c3e13",
            "EMMO_70fe84ff_99b6_4206_a9fc_9a8931836d84",
            "elucidation",
            "definition",
            "conceptualisation",
        ]

        if not any(desc in props for desc in descriptions):
            self.fail(
                self.missing_annotation_msg(
                    ["elucidation", "definition", "conceptualisation"],
                    "test_description",
                )
            )

        for entity in self.onto.classes(self.check_imported):
            if self.should_skip_entity(entity):
                continue

            # Skip concepts from exceptions and common w3c vocabularies
            vocabs = (
                "owl.",
                "0.1.",
                "bibo.",
                "core.",
                "terms.",
                "vann.",
                "shchema.org",
            )
            r = repr(entity)
            if r in exceptions or any(r.startswith(v) for v in vocabs):
                continue

            # Skip units subclasses with a physical dimension
            if (
                MeasurementUnit
                and issubclass(entity, MeasurementUnit)
                and any(
                    str(r.property.prefLabel.first()) == "hasDimensionString"
                    for r in entity.get_indirect_is_a()
                    if hasattr(r, "property")
                    and hasattr(r.property, "prefLabel")
                )
            ):
                continue

            # Check skipmodules
            if skipmodule(self, "test_description", entity):
                continue

            label = str(get_label(entity))
            with self.subTest(entity=entity, label=label):
                names = ("elucidation", "definition", "conceptualisation")
                if not any(getattr(entity, name, None) for name in names):
                    self.fail(
                        format_issue(
                            entity=entity.iri,
                            prop=" | ".join(names),
                            problem="missing, expected at least one",
                        )
                    )
                for name in names:
                    english = [
                        s
                        for s in getattr(entity, name, [])
                        if not hasattr(s, "lang") or s.lang == "en"
                    ]
                    if len(english) > 1:
                        self.fail(
                            format_issue(
                                entity=entity.iri,
                                prop=name,
                                problem=f"{len(english)} English values, "
                                "expected at most 1",
                            )
                        )

    def test_unit_dimension(self):
        """Check that all measurement units have a physical dimension.

        Configurations:
            exceptions - full class names of classes to ignore.
        """
        exceptions = set(
            (
                "emmo.UnitSymbol",
                "emmo.SIUnitSymbol",
                "emmo.SIAccepted",
            )
        )
        if not hasattr(self.onto, "MeasurementUnit"):
            return
        exceptions.update(self.get_config("test_unit_dimension.exceptions", ()))
        regex = re.compile(r"^(emmo|metrology).hasDimensionString.value\(.*\)$")
        classes = set(self.onto.classes(self.check_imported))
        for cls in self.onto.MeasurementUnit.descendants(include_self=False):
            if self.should_skip_entity(cls):
                continue
            if get_label(cls).endswith("Unit"):
                continue
            if not self.check_imported and cls not in classes:
                continue
            # Assume that actual units are not subclassed
            if not next(cls.subclasses(), None) and repr(cls) not in exceptions:
                with self.subTest(cls=cls, label=get_label(cls)):
                    self.assertTrue(
                        any(
                            regex.match(repr(r))
                            for r in cls.get_indirect_is_a()
                        ),
                        msg=cls,
                    )

    def test_unit_dimension_rc1(self):
        """Check that all measurement units have a physical dimension.

        Configurations:
            exceptions - full class names of classes to ignore.
        """
        exceptions = set(
            (
                "metrology.UnitSymbol",
                "siunits.SIUnitSymbol",
                "emmo.UnitSymbol",
                "emmo.SIAccepted",
                "emmo.SIUnitSymbol",
            )
        )
        if not hasattr(self.onto, "MeasurementUnit"):
            return
        exceptions.update(self.get_config("test_unit_dimension.exceptions", ()))
        regex = re.compile(r"^(emmo|metrology).hasDimensionString.value\(.*\)$")
        classes = set(self.onto.classes(self.check_imported))
        for cls in self.onto.MeasurementUnit.descendants():
            if self.should_skip_entity(cls):
                continue
            label = get_label(cls)
            if label.endswith("Unit"):
                continue
            if not self.check_imported and cls not in classes:
                continue
            # Assume that actual units are not subclassed
            if not list(cls.subclasses()) and repr(cls) not in exceptions:
                with self.subTest(cls=cls, label=label):
                    self.assertTrue(
                        any(
                            regex.match(repr(r))
                            for r in cls.get_indirect_is_a()
                        ),
                        msg=cls,
                    )

    def test_quantity_dimension_beta3(self):
        """Check that all quantities have a physicalDimension annotation.

        Note: this test will be deprecated when isq is moved to emmo/domain.

        Configurations:
            exceptions - full class names of classes to ignore.
        """
        exceptions = set(
            (
                "properties.ModelledQuantitativeProperty",
                "properties.MeasuredQuantitativeProperty",
                "properties.ConventionalQuantitativeProperty",
                "metrology.QuantitativeProperty",
                "metrology.Quantity",
                "metrology.OrdinalQuantity",
                "metrology.BaseQuantity",
                "metrology.PhysicalConstant",
                "metrology.PhysicalQuantity",
                "metrology.ExactConstant",
                "metrology.MeasuredConstant",
                "metrology.DerivedQuantity",
                "isq.ISQBaseQuantity",
                "isq.InternationalSystemOfQuantity",
                "isq.ISQDerivedQuantity",
                "isq.SIExactConstant",
                "emmo.ModelledQuantitativeProperty",
                "emmo.MeasuredQuantitativeProperty",
                "emmo.ConventionalQuantitativeProperty",
                "emmo.QuantitativeProperty",
                "emmo.Quantity",
                "emmo.OrdinalQuantity",
                "emmo.BaseQuantity",
                "emmo.PhysicalConstant",
                "emmo.PhysicalQuantity",
                "emmo.ExactConstant",
                "emmo.MeasuredConstant",
                "emmo.DerivedQuantity",
                "emmo.ISQBaseQuantity",
                "emmo.InternationalSystemOfQuantity",
                "emmo.ISQDerivedQuantity",
                "emmo.SIExactConstant",
                "emmo.NonSIUnits",
                "emmo.StandardizedPhysicalQuantity",
                "emmo.CategorizedPhysicalQuantity",
                "emmo.AtomicAndNuclear",
                "emmo.Defined",
                "emmo.Electromagnetic",
                "emmo.FrequentlyUsed",
                "emmo.PhysicoChemical",
                "emmo.ChemicalCompositionQuantity",
                "emmo.Universal",
            )
        )
        if not hasattr(self.onto, "PhysicalQuantity"):
            return
        exceptions.update(
            self.get_config("test_quantity_dimension.exceptions", ())
        )
        regex = re.compile(
            "^T([+-][1-9]|0) L([+-][1-9]|0) M([+-][1-9]|0) I([+-][1-9]|0) "
            "(H|Θ)([+-][1-9]|0) N([+-][1-9]|0) J([+-][1-9]|0)$"
        )
        classes = set(self.onto.classes(self.check_imported))
        for cls in self.onto.PhysicalQuantity.descendants():
            if self.should_skip_entity(cls):
                continue
            if not self.check_imported and cls not in classes:
                continue
            if repr(cls) not in exceptions:
                with self.subTest(cls=cls, label=get_label(cls)):
                    anno = cls.get_annotations()
                    self.assertIn("physicalDimension", anno, msg=cls)
                    physdim = anno["physicalDimension"].first()
                    self.assertRegex(physdim, regex, msg=cls)

    def test_quantity_dimension(self):
        """Check that all quantities have a physicalDimension.

        Note: this test will be deprecated when isq is moved to emmo/domain.

        Configurations:
            exceptions - full class names of classes to ignore.
        """
        # pylint: disable=invalid-name
        exceptions = set(
            (
                "properties.ModelledQuantitativeProperty",
                "properties.MeasuredQuantitativeProperty",
                "properties.ConventionalQuantitativeProperty",
                "metrology.QuantitativeProperty",
                "metrology.Quantity",
                "metrology.OrdinalQuantity",
                "metrology.BaseQuantity",
                "metrology.PhysicalConstant",
                "metrology.PhysicalQuantity",
                "metrology.ExactConstant",
                "metrology.MeasuredConstant",
                "metrology.DerivedQuantity",
                "metrology.PhysicalQuantiyByDefinition",
                "isq.ISQBaseQuantity",
                "isq.InternationalSystemOfQuantity",
                "isq.ISQDerivedQuantity",
                "isq.SIExactConstant",
                "emmo.ModelledQuantitativeProperty",
                "emmo.MeasuredQuantitativeProperty",
                "emmo.ConventionalQuantitativeProperty",
                "emmo.QuantitativeProperty",
                "emmo.Quantity",
                "emmo.OrdinalQuantity",
                "emmo.BaseQuantity",
                "emmo.PhysicalConstant",
                "emmo.PhysicalQuantity",
                "emmo.ExactConstant",
                "emmo.MeasuredConstant",
                "emmo.DerivedQuantity",
                "emmo.ISQBaseQuantity",
                "emmo.InternationalSystemOfQuantity",
                "emmo.ISQDerivedQuantity",
                "emmo.SIExactConstant",
                "emmo.NonSIUnits",
                "emmo.StandardizedPhysicalQuantity",
                "emmo.CategorizedPhysicalQuantity",
                "emmo.ISO80000Categorised",
                "emmo.AtomicAndNuclear",
                "emmo.Defined",
                "emmo.Electromagnetic",
                "emmo.FrequentlyUsed",
                "emmo.ChemicalCompositionQuantity",
                "emmo.EquilibriumConstant",  # physical dimension may change
                "emmo.Solubility",
                "emmo.Universal",
                "emmo.Intensive",
                "emmo.Extensive",
                "emmo.Concentration",
                "emmo.PhysicalQuantiyByDefinition",
            )
        )
        if not hasattr(self.onto, "PhysicalQuantity"):
            return
        exceptions.update(
            self.get_config("test_quantity_dimension.exceptions", ())
        )
        classes = set(self.onto.classes(self.check_imported))
        for cls in self.onto.PhysicalQuantity.descendants():
            if self.should_skip_entity(cls):
                continue
            if not self.check_imported and cls not in classes:
                continue
            if issubclass(cls, self.onto.ISO80000Categorised):
                continue
            label = get_label(cls)
            if repr(cls) not in exceptions:
                with self.subTest(cls=cls, label=label):
                    for r in cls.get_indirect_is_a():
                        if isinstance(r, owlready2.Restriction) and repr(
                            r
                        ).startswith("emmo.hasMeasurementUnit.some"):
                            self.assertTrue(
                                issubclass(
                                    r.value,
                                    (
                                        self.onto.DimensionalUnit,
                                        self.onto.DimensionlessUnit,
                                    ),
                                ),
                            )
                            break
                    else:
                        qlabel = get_label(self.onto.ISQDimensionlessQuantity)
                        self.assertTrue(
                            issubclass(cls, self.onto.ISQDimensionlessQuantity),
                            f"{label} is not a subclass of {qlabel}",
                        )

    def test_dimensional_unit_rc2(self):
        """Check correct syntax of dimension string of dimensional units."""

        # This test requires that the ontology has imported SIDimensionalUnit
        if "SIDimensionalUnit" not in self.onto:
            self.skipTest("SIDimensionalUnit is not imported")

        # pylint: disable=invalid-name
        regex = re.compile(
            "^T([+-][1-9][0-9]*|0) L([+-][1-9]|0) M([+-][1-9]|0) "
            "I([+-][1-9]|0) (H|Θ)([+-][1-9]|0) N([+-][1-9]|0) "
            "J([+-][1-9]|0)$"
        )
        for cls in self.onto.SIDimensionalUnit.__subclasses__():
            if self.should_skip_entity(cls):
                continue
            with self.subTest(cls=cls, label=get_label(cls)):
                self.assertEqual(len(cls.equivalent_to), 1)
                r = cls.equivalent_to[0]
                self.assertIsInstance(r, owlready2.Restriction)
                self.assertRegex(r.value, regex)

    def test_dimensional_unit(self):
        """Check correct syntax of dimension string of dimensional units."""

        # This test requires that the ontology has imported SIDimensionalUnit
        if "SIDimensionalUnit" not in self.onto:
            self.skipTest("SIDimensionalUnit is not imported")

        # pylint: disable=invalid-name
        regex = re.compile(
            "^T([+-][1-9][0-9]*|0) L([+-][1-9]|0) M([+-][1-9]|0) "
            "I([+-][1-9]|0) (H|Θ)([+-][1-9]|0) N([+-][1-9]|0) "
            "J([+-][1-9]|0)$"
        )
        for cls in self.onto.SIDimensionalUnit.__subclasses__():
            if self.should_skip_entity(cls):
                continue
            with self.subTest(cls=cls, label=get_label(cls)):
                dimstr = [
                    r.value
                    for r in cls.is_a
                    if isinstance(r, owlready2.Restriction)
                    and repr(r.property) == "emmo.hasDimensionString"
                ]
                self.assertEqual(
                    len(dimstr),
                    1,
                    msg="expect one emmo:hasDimensionString value restriction",
                )
                self.assertRegex(
                    dimstr[0],
                    regex,
                    msg=f"invalid dimension string: '{dimstr[0]}'",
                )

    def test_physical_quantity_dimension(self):
        """Check that all physical quantities have `hasPhysicalDimension`.

        Note: this test will fail before isq is moved to emmo/domain.

        Configurations:
            exceptions - full class names of classes to ignore.

        """
        exceptions = set(
            (
                "emmo.ModelledQuantitativeProperty",
                "emmo.MeasuredQuantitativeProperty",
                "emmo.ConventionalQuantitativeProperty",
                "emmo.QuantitativeProperty",
                "emmo.BaseQuantity",
                "emmo.PhysicalConstant",
                "emmo.PhysicalQuantity",
                "emmo.ExactConstant",
                "emmo.MeasuredConstant",
                "emmo.DerivedQuantity",
                "emmo.ISQBaseQuantity",
                "emmo.InternationalSystemOfQuantity",
                "emmo.ISQDerivedQuantity",
                "emmo.SIExactConstant",
                "emmo.NonSIUnits",
                "emmo.StandardizedPhysicalQuantity",
                "emmo.CategorizedPhysicalQuantity",
                "emmo.AtomicAndNuclearPhysicsQuantity",
                "emmo.ThermodynamicalQuantity",
                "emmo.LightAndRadiationQuantity",
                "emmo.SpaceAndTimeQuantity",
                "emmo.AcousticQuantity",
                "emmo.PhysioChememicalQuantity",
                "emmo.ElectromagneticQuantity",
                "emmo.MechanicalQuantity",
                "emmo.CondensedMatterPhysicsQuantity",
                "emmo.ChemicalCompositionQuantity",
                "emmo.Extensive",
                "emmo.Intensive",
            )
        )
        if not hasattr(self.onto, "PhysicalQuantity"):
            return
        exceptions.update(
            self.get_config("test_physical_quantity_dimension.exceptions", ())
        )
        classes = set(self.onto.classes(self.check_imported))
        for cls in self.onto.PhysicalQuantity.descendants():
            if self.should_skip_entity(cls):
                continue
            if not self.check_imported and cls not in classes:
                continue
            if repr(cls) not in exceptions:
                with self.subTest(cls=cls, label=get_label(cls)):
                    try:
                        class_props = cls.INDIRECT_get_class_properties()
                    except AttributeError:
                        # The INDIRECT_get_class_properties() method
                        # does not support inverse properties.  Build
                        # class_props manually...
                        class_props = set()
                        for _ in cls.mro():
                            if hasattr(_, "is_a"):
                                class_props.update(
                                    [
                                        restriction.property
                                        for restriction in _.is_a
                                        if isinstance(
                                            restriction, owlready2.Restriction
                                        )
                                    ]
                                )

                    self.assertIn(
                        self.onto.hasPhysicalDimension, class_props, msg=cls
                    )

    def test_namespace(self):
        """Check that all IRIs are namespaced after their (sub)ontology.

        Configurations:
            exceptions - full name of entities to ignore.
        """
        exceptions = set(
            (
                "owl.qualifiedCardinality",
                "owl.minQualifiedCardinality",
                "terms.creator",
                "terms.contributor",
                "terms.publisher",
                "terms.title",
                "terms.license",
                "terms.abstract",
                "core.prefLabel",
                "core.altLabel",
                "core.hiddenLabel",
                "mereotopology.Item",
                "manufacturing.EngineeredMaterial",
            )
        )
        exceptions.update(self.get_config("test_namespace.exceptions", ()))

        def checker(onto, ignore_namespace):
            if list(
                filter(onto.base_iri.strip("#").endswith, self.ignore_namespace)
            ):
                print(f"Skipping namespace: {onto.base_iri}")
                return
            entities = itertools.chain(
                onto.classes(),
                onto.object_properties(),
                onto.data_properties(),
                onto.individuals(),
                onto.annotation_properties(),
            )
            for entity in entities:
                if entity not in visited and repr(entity) not in exceptions:
                    visited.add(entity)
                    with self.subTest(
                        iri=entity.iri,
                        base_iri=onto.base_iri,
                        entity=repr(entity),
                    ):
                        self.assertTrue(
                            entity.iri.endswith(entity.name),
                            msg=(
                                "the final part of entity IRIs must be their "
                                "name"
                            ),
                        )
                        self.assertEqual(
                            entity.iri,
                            onto.base_iri + entity.name,
                            msg=(
                                f"IRI {entity.iri!r} does not correspond to "
                                f"module namespace: {onto.base_iri!r}"
                            ),
                        )

            if self.check_imported:
                for imp_onto in onto.imported_ontologies:
                    if imp_onto not in visited_onto:
                        visited_onto.add(imp_onto)
                        checker(imp_onto, ignore_namespace)

        visited = set()
        visited_onto = set()
        checker(self.onto, self.ignore_namespace)


def skipmodule(testobj, testname, entity):
    """Return true if `entity` is in a module that should be skipped."""
    skipmodules = testobj.get_config(f"{testname}.skipmodules")

    if not skipmodules:
        return False

    # Infer base iri
    if entity.namespace.ontology.base_iri != "https://w3id.org/emmo#":
        base_iri = entity.namespace.ontology.base_iri.rstrip("/#")
    elif hasattr(entity, "isDefinedBy") and entity.isDefinedBy:
        base_iri = entity.isDefinedBy.first().rstrip("/#")
    else:
        base_iri = entity.namespace.ontology.base_iri.rstrip("/#")

    for module in skipmodules:
        module = module.rstrip("/#")
        if "/" in module:
            if module == base_iri:
                return True
        elif module == base_iri.rsplit("/", 1)[-1]:
            return True

    return False


def main(
    argv: list = None,
):  # pylint: disable=too-many-locals,too-many-branches,too-many-statements
    """Run all checks on ontology `iri`.

    Default is 'http://emmo.info/emmo'.

    Parameters:
        argv: List of arguments, similar to `sys.argv[1:]`.
            Mainly for testing purposes, since it allows one to invoke the tool
            manually / through Python.

    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iri", help="File name or URI to the ontology to test.")
    parser.add_argument(
        "--database",
        "-d",
        metavar="FILENAME",
        default=":memory:",
        help=(
            "Load ontology from Owlready2 sqlite3 database. The `iri` argument"
            " should in this case be the IRI of the ontology you want to "
            "check."
        ),
    )
    parser.add_argument(
        "--local",
        "-l",
        action="store_true",
        help=(
            "Load imported ontologies locally.  Their paths are specified in "
            "Protègè catalog files or via the --path option.  The IRI should "
            "be a file name."
        ),
    )
    parser.add_argument(
        "--catalog-file",
        default="catalog-v001.xml",
        help=(
            "Name of Protègè catalog file in the same folder as the ontology. "
            "This option is used together with --local and defaults to "
            '"catalog-v001.xml".'
        ),
    )
    parser.add_argument(
        "--path",
        action="append",
        default=[],
        help=(
            "Paths where imported ontologies can be found. May be provided as "
            "a comma-separated string and/or with multiple --path options."
        ),
    )
    parser.add_argument(
        "--check-imported",
        "-i",
        action="store_true",
        help="Whether to check imported ontologies.",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="Verbosity level."
    )
    parser.add_argument(
        "--configfile",
        "-c",
        help="A yaml file with additional test configurations.",
    )
    parser.add_argument(
        "--skip",
        "-s",
        action="append",
        default=[],
        help=(
            "Shell pattern matching tests to skip.  This option may be "
            "provided multiple times."
        ),
    )
    parser.add_argument(
        "--enable",
        "-e",
        action="append",
        default=[],
        help=(
            "Shell pattern matching tests to enable that have been skipped by "
            "default or in the config file.  This option may be provided "
            "multiple times."
        ),
    )
    parser.add_argument(  # deprecated, replaced by --no-catalog
        "--url-from-catalog",
        "-u",
        default=None,
        action="store_true",
        help="Get url from catalog file",
    )
    parser.add_argument(
        "--no-catalog",
        action="store_false",
        dest="url_from_catalog",
        default=None,
        help="Whether to not read catalog file even if it exists.",
    )
    parser.add_argument(
        "--ignore-namespace",
        "-n",
        action="append",
        default=[],
        help="Namespace to be ignored. Can be given multiple times",
    )
    parser.add_argument(
        "--skip-foreign-namespaces",
        dest="skip_foreign_namespaces",
        action="store_true",
        default=None,
        help=(
            "Skip entities whose IRI does not belong to the namespace of the "
            "checked ontology (or of its imported ontologies, with "
            "--check-imported).  This is the default, unless disabled with "
            "`skip_foreign_namespaces: false` in the config file."
        ),
    )
    parser.add_argument(
        "--no-skip-foreign-namespaces",
        dest="skip_foreign_namespaces",
        action="store_false",
        help="Also check entities from foreign namespaces.",
    )

    # Options to pass forward to unittest
    parser.add_argument(
        "--buffer",
        "-b",
        dest="unittest",
        action="append_const",
        const="-b",
        help=(
            "The standard output and standard error streams are buffered "
            "during the test run. Output during a passing test is discarded. "
            "Output is echoed normally on test fail or error and is added to "
            "the failure messages."
        ),
    )
    parser.add_argument(
        "--catch",
        dest="unittest",
        action="append_const",
        const="-c",
        help=(
            "Control-C during the test run waits for the current test to end "
            "and then reports all the results so far. A second control-C "
            "raises the normal KeyboardInterrupt exception"
        ),
    )
    parser.add_argument(
        "--failfast",
        "-f",
        dest="unittest",
        action="append_const",
        const="-f",
        help="Stop the test run on the first error or failure.",
    )
    try:
        args = parser.parse_args(args=argv)
        sys.argv[1:] = args.unittest if args.unittest else []
        if args.verbose:
            sys.argv.append("-v")
    except SystemExit as exc:
        sys.exit(exc.code)  # Exit without traceback on invalid arguments

    # Append to onto_path
    for paths in args.path:
        for path in paths.split(","):
            if path not in onto_path:
                onto_path.append(path)

    # Load ontology
    world = World(filename=args.database)
    if args.database != ":memory:" and args.iri not in world.ontologies:
        parser.error(
            "The IRI argument should be one of the ontologies in "
            "the database:\n  " + "\n  ".join(world.ontologies.keys())
        )

    onto = world.get_ontology(args.iri)
    onto.load(
        only_local=args.local,
        url_from_catalog=args.url_from_catalog,
        catalog_file=args.catalog_file,
    )

    # Configure tests
    TestEMMOConventions.config = {}
    TestEMMOConventions.ignore_namespace = list(args.ignore_namespace)

    verbosity = 2 if args.verbose else 1
    if args.configfile:
        import yaml  # pylint: disable=import-outside-toplevel

        with open(args.configfile, "rt") as f:
            conf = yaml.safe_load(f)
        TestEMMOConventions.config.update(conf if conf else {})

    config_ignore_namespace = TestEMMOConventions.config.get(
        "ignore_namespace", []
    )
    if isinstance(config_ignore_namespace, str):
        config_ignore_namespace = [config_ignore_namespace]
    elif not isinstance(config_ignore_namespace, (list, tuple)):
        config_ignore_namespace = []

    skip_foreign_namespaces = args.skip_foreign_namespaces
    if skip_foreign_namespaces is None:
        skip_foreign_namespaces = bool(
            TestEMMOConventions.config.get("skip_foreign_namespaces", True)
        )

    checked_ontologies = [onto]
    if args.check_imported:
        checked_ontologies.extend(onto.get_imported_ontologies(recursive=True))
    own_namespaces = tuple(
        dict.fromkeys(
            o.base_iri.rstrip("#/") for o in checked_ontologies if o.base_iri
        )
    )

    # Find undeclared properties and declare them in memory, such that
    # the checks can use them. They are reported by
    # test_undeclared_properties.
    undeclared = find_undeclared_properties(onto, args.check_imported)
    declare_annotation_properties(world, undeclared)
    TestEMMOConventions.undeclared_properties = undeclared

    # Store settings TestEMMOConventions
    TestEMMOConventions.onto = onto
    TestEMMOConventions.check_imported = args.check_imported
    TestEMMOConventions.skip_foreign_namespaces = skip_foreign_namespaces
    TestEMMOConventions.own_namespaces = own_namespaces
    TestEMMOConventions.ignore_namespace = list(
        dict.fromkeys(
            [*TestEMMOConventions.ignore_namespace, *config_ignore_namespace]
        )
    )

    # Run all subclasses of TestEMMOConventions as test suites
    status = 0
    for cls in TestEMMOConventions.__subclasses__():
        # pylint: disable=cell-var-from-loop,undefined-loop-variable

        suite = unittest.TestLoader().loadTestsFromTestCase(cls)

        # Mark tests to be skipped
        for test in suite:
            name = test.id().split(".")[-1]
            skipped = set(  # skipped by default
                [
                    "test_class_preflabel",
                    "test_property_preflabel",
                    "test_number_of_rdfslabels",
                    "test_namespace",
                    "test_physical_quantity_dimension_annotation",
                    "test_quantity_dimension_beta3",
                    "test_physical_quantity_dimension",
                    "test_dimensional_unit_rc2",
                ]
            )
            msg = {name: "skipped by default" for name in skipped}

            # enable/skip tests from config file
            for pattern in test.get_config("enable", ()):
                if fnmatch.fnmatchcase(name, pattern):
                    skipped.discard(name)
            for pattern in test.get_config("skip", ()):
                if fnmatch.fnmatchcase(name, pattern):
                    skipped.add(name)
                    msg[name] = "skipped from config file"

            # enable/skip from command line
            for pattern in args.enable:
                if fnmatch.fnmatchcase(name, pattern):
                    skipped.discard(name)
            for pattern in args.skip:
                if fnmatch.fnmatchcase(name, pattern):
                    skipped.add(name)
                    msg[name] = "skipped from command line"

            if name in skipped:
                setattr(
                    test,
                    "setUp",
                    lambda test_case=test, reason=msg.get(
                        name, ""
                    ): test_case.skipTest(reason),
                )

        runner = TextTestRunner(verbosity=verbosity)
        runner.resultclass.checkmode = True
        result = runner.run(suite)
        if result.failures:
            status = 1

    return status


if __name__ == "__main__":
    sys.exit(main())
