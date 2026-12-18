"""
A module for documenting ontologies.
"""

# pylint: disable=fixme,too-many-lines,no-member,too-many-instance-attributes
# pylint: disable=invalid-name
# pylint: disable=line-too-long # SHOULD BE REMOVED LATER, because of templates
import hashlib
import itertools
import re
import time
import warnings
from pathlib import Path
from typing import TYPE_CHECKING
import shutil
from urllib.request import urlopen
from urllib.parse import urlparse

import rdflib
from rdflib import DCTERMS, OWL, URIRef
from rdflib.collection import Collection

from ontopy.ontology import Ontology, get_ontology
from ontopy.utils import asstring, get_label, getiriname
from ontopy.exceptions import NoSuchLabelError

import owlready2  # pylint: disable=wrong-import-order

SETUPTEMPLATES_DIR = (
    Path(__file__).resolve().parent / "ontokit" / "setuptemplates"
)

if TYPE_CHECKING:
    from typing import Iterable, Optional, Type, Union

    Cls = Type[owlready2.Thing]
    Property = Type[owlready2.Property]
    Individual = owlready2.Thing  # also datatype
    Entity = Union[Cls, Property, Individual]

# Standard IRIs for the built‑in annotation properties
ANNOTATION_RANK = {
    "prefLabel": "http://www.w3.org/2004/02/skos/core#prefLabel",
    "altLabel": "http://www.w3.org/2004/02/skos/core#altLabel",
    "label": "http://www.w3.org/2000/01/rdf-schema#label",
    "elucidation": "https://w3id.org/emmo"
    "#EMMO_967080e5_2f42_4eb2_a3a9_c58143e835f9",
    # "comment": "http://www.w3.org/2000/01/rdf-schema#comment",
    "example": "http://www.w3.org/2004/02/skos/core#example",
    "seeAlso": "http://www.w3.org/2000/01/rdf-schema#seeAlso",
    "isDefinedBy": "http://www.w3.org/2000/01/rdf-schema#isDefinedBy",
}

# Entity type of each reference index subsection: (css name, badge text).
# The css name is used in the classes `entity-<css name>` of the entity
# table and its type badge, which are styled in custom.css.
ENTITY_TYPES = {
    "classes": ("class", "Class"),
    "object_properties": ("object-property", "Object property"),
    "data_properties": ("data-property", "Data property"),
    "annotation_properties": ("annotation-property", "Annotation property"),
    "individuals": ("individual", "Individual"),
    "datatypes": ("datatype", "Datatype"),
}

# Annotations that should render as admonitions
CALLOUTS = {
    # admonition type -> (directive, optional title)
    "note": ("note", None),
    "comment": ("note", None),  # treat rdfs:comment as a note (optional)
    "scopenote": ("note", None),
    "example": ("admonition", "Example"),
    "tip": ("tip", None),
    "caution": ("caution", None),
    "warning": ("warning", None),
    "important": ("important", None),
    "danger": ("danger", None),
    "error": ("error", None),
}


def _annotation_rank_key(onto: Ontology):
    """Return a sort key for annotation properties.

    Annotation properties listed in `ANNOTATION_RANK` come first, in that
    order, followed by the rest sorted by label.
    """
    # Resolve IRIs → AnnotationProperty instances (in defined order)
    # Not all IRIs may be present in the ontology
    priorities = [onto[iri] for iri in ANNOTATION_RANK.values() if iri in onto]

    def rank(prop):
        # Exact match for the first three anchors
        if prop in priorities[:3]:

            return priorities.index(prop)

        # Otherwise find the earliest anchor among its ancestors
        ancestors = set(prop.ancestors())
        for idx, anchor in enumerate(priorities[3:], start=3):
            if anchor in ancestors:
                return idx

        # Anything else falls to the bottom
        return len(priorities)

    return lambda prop: (rank(prop), get_label(prop))


def _entity_properties(world, entity, declared):
    """Return the properties that `entity` has values for.

    All properties are found in one pass over the triples with `entity`
    as subject.

    Arguments:
        world: The world that `entity` belongs to.
        entity: The class, property or individual.
        declared: Set of the properties declared in the documented
            ontology or any of its imports.  Other properties are not
            documented.

    Returns:
        A tuple `(annotation_properties, relations, undeclared)`, where
        `relations` are the object and data properties and `undeclared`
        are the properties that `entity` has values for, but which are
        not in `declared`.
    """
    annotations, relations, undeclared = [], [], []
    seen = set()
    # pylint: disable=protected-access
    for pred, _, _ in world._get_triples_s_pod(entity.storid):
        if pred in seen:
            continue
        seen.add(pred)
        prop = world._get_by_storid(pred)
        if not isinstance(
            prop,
            (
                owlready2.AnnotationPropertyClass,
                owlready2.ObjectPropertyClass,
                owlready2.DataPropertyClass,
            ),
        ):
            continue
        if prop not in declared:
            undeclared.append(prop)
        elif isinstance(prop, owlready2.AnnotationPropertyClass):
            annotations.append(prop)
        else:
            relations.append(prop)
    return annotations, relations, undeclared


_DC = "http://purl.org/dc/elements/1.1/"
_DCT = "http://purl.org/dc/terms/"
_OWL = "http://www.w3.org/2002/07/owl#"
_RDFS = "http://www.w3.org/2000/01/rdf-schema#"
_SKOS = "http://www.w3.org/2004/02/skos/core#"
_FOAF = "http://xmlns.com/foaf/0.1/"
_VANN = "http://purl.org/vocab/vann/"
_VANN_NAMESPACE = _VANN + "preferredNamespaceUri"
_VANN_PREFIX = _VANN + "preferredNamespacePrefix"
_EMMO_ELUCIDATION = (
    "https://w3id.org/emmo#EMMO_967080e5_2f42_4eb2_a3a9_c58143e835f9"
)

# Preferred order of the ontology-level metadata on the About page.
# Properties not listed here are shown after these, sorted alphabetically.
ABOUT_ORDER = [
    _OWL + "versionIRI",
    _OWL + "versionInfo",
    _OWL + "priorVersion",
    _VANN_PREFIX,
    _DCT + "abstract",
    _DCT + "description",
    _RDFS + "comment",
    _EMMO_ELUCIDATION,
    _DCT + "creator",
    _DCT + "contributor",
    _DCT + "publisher",
    _DCT + "license",
    _DCT + "rights",
    _DCT + "bibliographicCitation",
    _DCT + "created",
    _DCT + "issued",
    _DCT + "modified",
    _OWL + "imports",
    _RDFS + "seeAlso",
    _FOAF + "logo",
]

# Properties whose values are rendered as paragraphs in their own section.
ABOUT_PROSE_PROPERTIES = {
    _DCT + "abstract",
    _DCT + "description",
    _DC + "description",
    _RDFS + "comment",
    _EMMO_ELUCIDATION,
    _SKOS + "definition",
    _SKOS + "note",
}

# Properties used for the page title (first one found is used).
ABOUT_TITLE_PROPERTIES = [
    _DCT + "title",
    _DC + "title",
    _RDFS + "label",
    _SKOS + "prefLabel",
]

# Properties used for the short module summary in the reference index.
SUMMARY_PROPERTIES = [
    _DCT + "abstract",
    _DCT + "description",
    _DC + "description",
    _RDFS + "comment",
]

# Properties used to find a human-readable name for a resource, like a
# creator or an imported ontology.
_NAME_PROPERTIES = (
    _DCT + "title",
    _DC + "title",
    _SKOS + "prefLabel",
    _RDFS + "label",
    _FOAF + "name",
    "https://schema.org/name",
    "http://schema.org/name",
)

_URL_RE = re.compile(r"^(https?|ftp)://\S+$")
_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp")
_IMAGE_PROPERTIES = {
    _FOAF + "logo",
    "https://schema.org/logo",
    "http://schema.org/logo",
}


def _is_image(value, predicate: str) -> bool:
    """Whether metadata `value` of `predicate` should be shown as image."""
    if isinstance(value, rdflib.BNode):
        return False
    return str(predicate) in _IMAGE_PROPERTIES or bool(
        _URL_RE.match(value) and str(value).lower().endswith(_IMAGE_SUFFIXES)
    )


def _image_ref(url: str) -> str:
    """Return a stable RST substitution name for an image URL."""
    return "image-" + hashlib.sha256(str(url).encode("utf8")).hexdigest()[:10]


def _rst_escape(text: str) -> str:
    """Escape text so that it is rendered literally by reStructuredText."""
    text = str(text).replace("\\", "\\\\")
    for char in "*`|<>":
        text = text.replace(char, "\\" + char)
    # Trailing underscores create hyperlink references; leading ones targets
    text = re.sub(r"(?<=\w)_(?=\W|$)", r"\\_", text)
    text = re.sub(r"(?:(?<=\s)|^)_(?=\w)", r"\\_", text)
    return text


def _rst_prose(text: str) -> "list[str]":
    """Return prose as escaped RST lines, keeping paragraph breaks."""
    lines = []
    for line in str(text).strip().splitlines():
        line = _rst_escape(line.strip())
        lines.append("\\" + line if line.startswith("..") else line)
    return lines


def _rst_link(url: str, text: "Optional[str]" = None) -> str:
    """Return an anonymous RST hyperlink (or escaped text if `url` is not
    a URL and no `text` is given)."""
    url = str(url)
    if text and str(text) != url:
        return f"`{_rst_escape(text)} <{url}>`__"
    if _URL_RE.match(url):
        return f"`{_rst_escape(url)} <{url}>`__"
    return _rst_escape(url)


def _expand_curie(ontology: "Ontology", curie: str) -> str:
    """Expand `curie` using the namespaces known to `ontology`.

    Full IRIs and strings without a colon are returned unchanged.
    """
    curie = str(curie)
    if "://" in curie or ":" not in curie:
        return curie
    prefix, name = curie.split(":", 1)
    namespaces = {"dcterms": _DCT, "dc": _DC, "vann": _VANN}
    namespaces.update(
        (p, str(ns)) for p, ns in ontology.world.as_rdflib_graph().namespaces()
    )
    namespaces.update(getattr(ontology, "prefix_maps", {}) or {})
    if ontology.prefix:
        namespaces.setdefault(ontology.prefix, ontology.base_iri)
    if prefix in namespaces:
        return namespaces[prefix] + name
    warnings.warn(f"Cannot expand CURIE '{curie}', unknown prefix")
    return curie


def _ontology_identifiers(ontology: "Ontology") -> "set[str]":
    """Return strings that identify `ontology` as a module: its IRI,
    version IRI(s), base IRI (with and without trailing separator) and
    name."""
    # pylint: disable=protected-access
    iri = ontology.world._unabbreviate(ontology.storid)
    graph = ontology.world.as_rdflib_graph()
    ids = {iri, iri.rstrip("#/"), ontology.base_iri, ontology.name}
    ids.add(ontology.base_iri.rstrip("#/"))
    ids.update(str(v) for v in graph.objects(URIRef(iri), OWL.versionIRI))
    return ids


class OntologyMetadataDocumentation:
    """Documentation of the ontology-level metadata (the ontology header).

    All triples with the ontology node as subject are included,
    regardless of which annotation properties are used.  Properties
    listed in `order` come first, in that order.  Everything else
    follows, sorted alphabetically by display label.

    Arguments:
        ontology: The ontology to document.
        order: Preferred order of metadata properties, as full IRIs or
            CURIEs (e.g. ``"dcterms:abstract"``).  Defaults to
            :data:`ABOUT_ORDER`.
        exclude: Metadata properties to leave out, as full IRIs or CURIEs.
        title: Page title.  Defaults to the title of the ontology.
        lang: Preferred language for literals.
    """

    def __init__(  # pylint: disable=too-many-arguments
        self,
        ontology: Ontology,
        *,
        order: "Optional[Iterable[str]]" = None,
        exclude: "Optional[Iterable[str]]" = None,
        title: "Optional[str]" = None,
        lang: str = "en",
    ) -> None:
        self.ontology = ontology
        self.graph = ontology.world.as_rdflib_graph()
        self.lang = lang
        self.title = title
        self.order = [
            self.expand(iri)
            for iri in (ABOUT_ORDER if order is None else order)
        ]
        self.exclude = {self.expand(iri) for iri in (exclude or [])}
        # pylint: disable=protected-access
        self.node = URIRef(ontology.world._unabbreviate(ontology.storid))

    def expand(self, curie: str) -> str:
        """Expand a CURIE using the namespaces known to the ontology."""
        return _expand_curie(self.ontology, curie)

    def _values(self, subject, predicate) -> list:
        """Return the objects of (subject, predicate), sorted, with RDF
        lists expanded.  Literals in other languages than the preferred
        one are left out, unless there are no others."""
        values = []
        for obj in self.graph.objects(subject, URIRef(predicate)):
            if (obj, rdflib.RDF.first, None) in self.graph:
                values.extend(Collection(self.graph, obj))
            else:
                values.append(obj)
        literals = [v for v in values if isinstance(v, rdflib.Literal)]
        others = [v for v in values if not isinstance(v, rdflib.Literal)]
        preferred = [
            v for v in literals if v.language in (None, self.lang)
        ] or literals
        return sorted(preferred, key=str) + sorted(others, key=str)

    def _name(self, subject, props=_NAME_PROPERTIES) -> "Optional[str]":
        """Return the first literal value of `props` on `subject`."""
        for prop in props:
            for value in self._values(subject, prop):
                if isinstance(value, rdflib.Literal):
                    return " ".join(str(value).split())
        return None

    def property_label(self, predicate: str) -> str:
        """Return a human-readable label for a metadata property."""
        label = self._name(
            URIRef(str(predicate)), (_SKOS + "prefLabel", _RDFS + "label")
        )
        if label:
            return label
        name = getiriname(str(predicate).rstrip("#/")) or str(predicate)
        name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).replace("_", " ")
        return name[:1].upper() + name[1:]

    def resource_name(self, iri) -> "Optional[str]":
        """Return a human-readable name of a resource, if the ontology
        (or anything loaded with it) provides one.  Loaded ontologies
        are named by title and version."""
        subject = URIRef(str(iri).rstrip("#/"))
        # A version IRI of a loaded ontology refers to that ontology
        subject = next(self.graph.subjects(OWL.versionIRI, subject), subject)
        if subject == self.node:
            # Don't name the ontology (or its version IRI) by its own title
            return None
        name = self._name(subject)
        version = self.graph.value(subject, OWL.versionInfo)
        if (
            name
            and version
            and (subject, rdflib.RDF.type, OWL.Ontology) in (self.graph)
        ):
            name = f"{name} (version {version})"
        return name

    def _format_value(self, value, predicate: str = "") -> str:
        """Return an RST-formatted metadata value of `predicate`."""
        if _is_image(value, predicate):
            return f"|{_image_ref(value)}|"
        if isinstance(value, rdflib.BNode):
            return self._format_bnode(value)
        if isinstance(value, rdflib.Literal) and not _URL_RE.match(value):
            rst = " ".join(_rst_escape(value).split())
            lang = value.language
            return f"{rst} ({lang})" if lang and lang != self.lang else rst
        return _rst_link(value, self.resource_name(value))

    def _format_bnode(self, bnode) -> str:
        """Return a one-line RST rendering of a blank node, like a creator
        given as ``[ foaf:name "..." ; foaf:mbox <...> ]``."""
        name = self._name(bnode)
        details = [
            f"{_rst_escape(self.property_label(pred))}: "
            f"{self._format_value(val, str(pred))}"
            for pred in sorted(set(self.graph.predicates(bnode, None)), key=str)
            if str(pred) not in _NAME_PROPERTIES and pred != rdflib.RDF.type
            for val in self._values(bnode, pred)
        ]
        if name and details:
            return f"{_rst_escape(name)} ({'; '.join(details)})"
        return _rst_escape(name) if name else "; ".join(details)

    def get_names(self, predicate: str) -> "list[str]":
        """Return the values of `predicate` on the ontology node as plain
        strings.  Resources are represented by their name if one is
        known, otherwise by their IRI."""
        names = []
        for val in self._values(self.node, self.expand(predicate)):
            if isinstance(val, rdflib.BNode):
                name = self._name(val)
            elif isinstance(val, rdflib.Literal):
                name = str(val)
            else:
                name = self.resource_name(val) or str(val)
            if name:
                names.append(name)
        return names

    def _title_property(self) -> "Optional[str]":
        """Return the property used for the title, if any."""
        if self.title:
            return None
        for prop in ABOUT_TITLE_PROPERTIES:
            if self._values(self.node, prop):
                return prop
        return None

    def get_title(self) -> str:
        """Return the title of the ontology."""
        prop = self._title_property()
        if prop:
            return " ".join(str(self._values(self.node, prop)[0]).split())
        return self.title or self.ontology.name

    def get_metadata(self) -> "list[tuple[str, str, list]]":
        """Return the ontology metadata as an ordered list of
        ``(predicate_iri, label, values)`` tuples.

        `rdf:type`, the title property and the namespace (shown
        separately) are not included.
        """
        skip = {str(rdflib.RDF.type), self._title_property(), _VANN_NAMESPACE}
        predicates = (
            {str(p) for p in self.graph.predicates(self.node, None)}
            - skip
            - self.exclude
        )
        ordered = [p for p in self.order if p in predicates]
        rest = sorted(
            predicates - set(ordered),
            key=lambda p: (self.property_label(p).lower(), p),
        )
        return [
            (pred, self.property_label(pred), self._values(self.node, pred))
            for pred in ordered + rest
        ]

    def get_namespace_mismatch(self) -> "Optional[tuple]":
        """Return ``(namespace_uri, prefix, prefix_ns)`` if
        `vann:preferredNamespaceUri` differs from the namespace declared
        for the preferred prefix in the source file.  Otherwise None."""
        namespace_uri, prefix, prefix_ns = self._namespace_candidates()
        if namespace_uri and prefix_ns and namespace_uri != prefix_ns:
            return namespace_uri, prefix, prefix_ns
        return None

    def _namespace_candidates(self) -> "tuple":
        """Return ``(namespace_uri, prefix, prefix_ns)``: the value of
        `vann:preferredNamespaceUri`, the preferred prefix (default "") and
        the namespace declared for that prefix in the source file.  Values
        that are not available are None."""
        namespace_uri = self._name(self.node, [_VANN_NAMESPACE])
        prefix = self._name(self.node, [_VANN_PREFIX]) or ""
        bindings = getattr(self.ontology, "prefix_maps", {}) or {}
        return namespace_uri, prefix, bindings.get(prefix)

    def get_namespace(self) -> str:
        """Return the namespace of the ontology.

        The namespace is determined from, in order of preference:

        1. `vann:preferredNamespaceUri`
        2. the `@prefix` declaration in the source file for the prefix
           given by `vann:preferredNamespacePrefix` (or the default
           prefix ``:`` if no preferred prefix is declared)
        3. Owlready2's `base_iri`, which is only a guess based on the
           IRIs of the entities in the ontology

        A warning is issued if both 1 and 2 are available and they differ.
        The About page then also shows the mismatch as a warning box.
        """
        namespace_uri, prefix, prefix_ns = self._namespace_candidates()
        if self.get_namespace_mismatch():
            warnings.warn(
                f"Ontology {self.node}: vann:preferredNamespaceUri "
                f"'{namespace_uri}' does not match the namespace "
                f"'{prefix_ns}' declared for prefix '{prefix}:'. "
                "Using vann:preferredNamespaceUri."
            )
        return namespace_uri or prefix_ns or self.ontology.base_iri

    def _namespace_warning(self) -> "list[str]":
        """Return RST lines with a warning about a namespace mismatch, or
        an empty list if there is none."""
        mismatch = self.get_namespace_mismatch()
        if not mismatch:
            return []
        namespace_uri, prefix, prefix_ns = mismatch
        prefix_text = (
            f"prefix ``{prefix}:``" if prefix else "default prefix ``:``"
        )
        return [
            ".. warning:: **Namespace mismatch**",
            "",
            "   The ontology declares ``vann:preferredNamespaceUri`` as",
            f"   ``{namespace_uri}``, but the {prefix_text} is declared as",
            f"   ``{prefix_ns}``.  The namespace shown on this page is taken",
            "   from ``vann:preferredNamespaceUri``.",
            "",
        ]

    @staticmethod
    def _image_definitions(metadata) -> "list[str]":
        """Return RST substitution definitions for images in `metadata`."""
        images = sorted(
            {str(v) for p, _, vs in metadata for v in vs if _is_image(v, p)}
        )
        lines = [""] if images else []
        for url in images:
            lines.extend(
                [
                    f".. |{_image_ref(url)}| image:: {url}",
                    f"   :alt: {_rst_escape(url)}",
                    "   :height: 80px",
                ]
            )
        return lines

    def get_doc(self, header: bool = True) -> str:
        """Return the About page as reStructuredText."""
        lines = []
        if header:
            title = _rst_escape(self.get_title())
            lines.extend(["=" * len(title), title, "=" * len(title), ""])

        lines.extend(self._namespace_warning())

        # Facts derived from the ontology itself, rather than from triples
        lines.append(f":Ontology IRI: {_rst_link(self.node)}")
        lines.append(f":Namespace: {_rst_escape(self.get_namespace())}")

        in_section = False
        metadata = self.get_metadata()
        for pred, label, values in metadata:
            if pred in ABOUT_PROSE_PROPERTIES:
                heading = _rst_escape(label)
                lines.extend(["", heading, "-" * len(heading)])
                for val in values:
                    lines.append("")
                    lines.extend(_rst_prose(val))
                    lang = getattr(val, "language", None)
                    if lang and lang != self.lang:
                        lines.append(f"({lang})")
                in_section = True
                continue
            if in_section:
                lines.extend(["", "Details", "-------", ""])
                in_section = False
            name = _rst_escape(label).replace(":", "\\:")
            formatted = [self._format_value(v, pred) for v in values]
            if len(formatted) == 1:
                lines.append(f":{name}: {formatted[0]}")
            else:
                lines.extend([f":{name}:", ""])
                lines.extend(f"   - {v}" for v in formatted)
                lines.append("")
        lines.extend(self._image_definitions(metadata))
        return "\n".join(lines) + "\n"

    def get_summary(self) -> str:
        """Return a short RST summary of the ontology, for use at the
        top of a module in the reference index."""
        lines = [f":IRI: {_rst_link(self.node)}"]
        version = self._name(self.node, [_OWL + "versionInfo"])
        if version:
            lines.append(f":Version: {_rst_escape(version)}")
        for prop in SUMMARY_PROPERTIES:
            values = self._values(self.node, prop)
            if values:
                lines.extend([""] + _rst_prose(values[0]))
                break
        return "\n".join(lines) + "\n"


def _extract_all_annotations(value_list, lang="en"):
    """Extract text values, prioritizing a language (default: en)."""
    result = []
    for elem in value_list:
        if isinstance(elem, str):
            result.append(elem)
        elif hasattr(elem, "lang") and elem.lang == lang:
            result.append(elem)
    return result


class ModuleDocumentation:
    """Class for documentating a module in an ontology.

    Arguments:
        ontology: Ontology to include in the generated documentation.
            All entities in this ontology will be included.
        entities: Explicit listing of entities (classes, properties,
            individuals, datatypes) to document.  Normally not needed.
        title: Header title.  Be default it is inferred from title of
        iri_regex: A regular expression that the IRI of documented entities
            should match.
        exclude: IRIs of entities that should not be documented.
    """

    def __init__(  # pylint: disable=too-many-arguments
        self,
        ontology: "Optional[Ontology]" = None,
        entities: "Optional[Iterable[Entity]]" = None,
        title: "Optional[str]" = None,
        iri_regex: "Optional[str]" = None,
        *,
        exclude: "Optional[Iterable[str]]" = None,
    ) -> None:
        self.ontology = ontology
        self.title = title
        self.iri_regex = iri_regex
        self.exclude = set(exclude or ())
        self.graph = (
            ontology.world.as_rdflib_graph() if ontology else rdflib.Graph()
        )
        self.classes = set()
        self.object_properties = set()
        self.data_properties = set()
        self.annotation_properties = set()
        self.individuals = set()
        self.datatypes = set()

        # All navigation IDs added by the ontology. Used to warn about
        # dublicated IDs
        self.navids = set()

        if ontology:
            self.add_ontology(ontology)

        if entities:
            for entity in entities:
                self.add_entity(entity)

    def nonempty(self) -> bool:
        """Returns whether the module has any classes, properties, individuals
        or datatypes."""
        return (
            self.classes
            or self.object_properties
            or self.data_properties
            or self.annotation_properties
            or self.individuals
            or self.datatypes
        )

    def add_entity(self, entity: "Entity") -> None:
        """Add `entity` (class, property, individual, datatype) to list of
        entities to document.
        """
        if self.iri_regex and not re.match(self.iri_regex, entity.iri):
            return
        if entity.iri in self.exclude:
            return

        if isinstance(entity, owlready2.ThingClass):
            self.classes.add(entity)
        elif isinstance(entity, owlready2.ObjectPropertyClass):
            self.object_properties.add(entity)
        elif isinstance(entity, owlready2.DataPropertyClass):
            self.data_properties.add(entity)
        elif isinstance(entity, owlready2.AnnotationPropertyClass):
            self.annotation_properties.add(entity)
        elif isinstance(entity, owlready2.Thing):
            if (
                hasattr(entity.__class__, "iri")
                and entity.__class__.iri
                == "http://www.w3.org/2000/01/rdf-schema#Datatype"
            ):
                self.datatypes.add(entity)
            else:
                self.individuals.add(entity)

    def add_ontology(
        self, ontology: "Ontology", imported: bool = False
    ) -> None:
        """Add ontology to documentation."""
        for entity in ontology.get_entities(imported=imported):
            self.add_entity(entity)

    def individuals_by_class(
        self,
    ) -> "list[tuple[owlready2.ThingClass, list, list]]":
        """Return the documented individuals grouped by class.

        Returns:
            List of ``(cls, individuals, also)`` tuples sorted by class
            label.  `individuals` are the (non-deprecated) individuals
            that are documented under `cls`, sorted by label.  An
            individual with several classes is documented under the
            first of them (sorted by label) and listed in `also` for the
            other classes.
        """
        primary = {}
        also = {}
        for individual in self.individuals:
            if (
                hasattr(individual, "deprecated")
                and individual.deprecated.first()
            ):
                continue
            classes = sorted(
                {
                    cls
                    for cls in individual.is_a
                    if isinstance(cls, owlready2.ThingClass)
                },
                key=get_label,
            ) or [owlready2.Thing]
            primary.setdefault(classes[0], []).append(individual)
            for cls in classes[1:]:
                also.setdefault(cls, []).append(individual)

        return [
            (
                cls,
                sorted(primary.get(cls, []), key=get_label),
                sorted(also.get(cls, []), key=get_label),
            )
            for cls in sorted(set(primary) | set(also), key=get_label)
        ]

    def get_title(self) -> str:
        """Return a module title."""
        iri = self.ontology.base_iri.rstrip("#/")
        if self.title:
            title = self.title
        elif self.ontology:
            title = self.graph.value(URIRef(iri), DCTERMS.title)
        if not title:
            title = iri.rsplit("/", 1)[-1]

        return title

    def get_header(self, include_module_prefix: bool = True) -> str:
        """Return the reStructuredText header as a string."""
        heading = (
            f"Module: {self.get_title()}"
            if include_module_prefix
            else self.get_title()
        )
        return f"""

{heading.title()}
{'='*len(heading)}

"""

    def get_refdoc(
        self,
        subsections: str = "all",
        header: bool = True,
        include_module_prefix: bool = True,
        summary: "Optional[str]" = None,
    ) -> str:
        # pylint: disable=too-many-branches,too-many-locals,too-many-statements
        """Return reference documentation of all module entities.

        Arguments:
            subsections: Comma-separated list of subsections to include in
                the returned documentation.  Valid subsection names are:
                  - classes
                  - object_properties
                  - data_properties
                  - annotation_properties
                  - individuals
                  - datatypes
                If "all", all subsections will be documented.
                Individuals are grouped by their class.
            header: Whether to also include the header in the returned
                documentation.
            include_module_prefix: Whether to prefix header title with
                ``"Module:"``.
            summary: Optional reStructuredText to insert right after the
                header, e.g. a short description of the module.

        Returns:
            String with reference documentation.
        """
        # pylint: disable=too-many-nested-blocks
        if subsections == "all":
            subsections = (
                "classes,object_properties,data_properties,"
                "annotation_properties,individuals,datatypes"
            )

        maps = {
            "classes": self.classes,
            "object_properties": self.object_properties,
            "data_properties": self.data_properties,
            "annotation_properties": self.annotation_properties,
            "individuals": self.individuals,
            "datatypes": self.datatypes,
        }
        # Get all IRIs that will be documented on this page
        page_entity_iris = {
            entity.iri
            for subsection in subsections.split(",")
            for entity in maps[subsection]
            if hasattr(entity, "iri")
        }
        lines = []
        if header:
            lines.append(
                self.get_header(include_module_prefix=include_module_prefix)
            )
        if summary:
            lines.extend([summary, ""])

        annotation_rank = _annotation_rank_key(self.ontology)
        declared = set(
            itertools.chain(
                self.ontology.annotation_properties(imported=True),
                self.ontology.object_properties(imported=True),
                self.ontology.data_properties(imported=True),
            )
        )
        warned = set()

        def add_header(name):
            """Help function to add header row to table."""
            clsname = f"element-table-{name.lower().replace(' ', '-')}"
            lines.extend(
                [
                    "  <tr>",
                    f'    <th class="{clsname}" colspan="2">{name}</th>',
                    "  </tr>",
                ]
            )

        def _get_links(item, key):
            """Get HTML links for a list of entitities that
            can be fetched from the ontology as keys."""
            links = []
            for ent in item[key]:
                full_iri = ent.iri
                try:
                    val = ent.prefLabel.get_lang("en")[0]
                except (IndexError, AttributeError):
                    val = ent
                links.append(_html_links(full_iri, display_text=val))

            return links

        def _linkify_manchester(text: str, onto) -> str:
            """
            Convert manchester notation as string to HTML links.
            """

            def _replace(match):
                word = match.group(0)
                try:
                    full = onto[word].iri
                    return _html_links(full, word)
                except (KeyError, AttributeError):
                    return word

            return re.sub(r"\w+", _replace, text)

        def _html_links(full_iri, display_text):
            """Create the HTML code so that links lead to
            the correct fragment in the same document if possibe,
            otherwise link to the full IRI"""
            if full_iri not in page_entity_iris:
                # Link to the full IRI if it's not documented on this page
                return f"<a href='{full_iri}'>{display_text}</a>"

            name = getiriname(full_iri)
            return (
                f"<a href='#{name}' "
                f'onclick="'
                f"if(!document.getElementById('{name}'))"
                f"{{window.location.href='{full_iri}'; return false;}}"
                f'">'
                f"{display_text}</a>"
            )

        def _display_iri_label(iri: str) -> str:
            """Return a compact display label for well-known IRIs."""
            if iri.startswith("http://www.w3.org/2001/XMLSchema#"):
                return f"xsd:{iri.split('#', maxsplit=1)[-1]}"
            return iri

        def _linkify_value(val: str) -> str:
            """
            If `val` contains one or more IRIs, return them as separate links.
            - If exactly one IRI and it's an image, embed the image.
            - Otherwise, link each IRI separately and join with '; '.
            """
            if not isinstance(val, str):
                return val

            # find IRIs (separated by ; , or whitespace)
            urls = re.findall(r"https?://[^\s;,]+", val)
            if not urls:
                return val

            # single image → embed
            if len(urls) == 1 and urls[0].lower().endswith(
                (".png", ".jpg", ".jpeg", ".gif", ".svg")
            ):
                u = urls[0]
                return (
                    f'<a href="{u}"><img src="{u}" alt="{u}" '
                    f'style="max-width:400px; max-height:300px;"/></a>'
                )

            # otherwise, link each separately with a compact display label
            links = []
            for u in urls:
                links.append(_html_links(u, _display_iri_label(u)))
            return "; ".join(links)

        def add_keyvalue(
            key,
            value,
            iri=None,
        ):
            """Help function for adding a key-value row to table.

            Arguments:
                key: Key to show in the table.
                value: Value to show in the table.
                iri: IRI to link to, if value does not have attribute .iri.
            """
            if not isinstance(value, list):
                values = [value]
            else:
                values = value

            strval = ""
            count = 0
            for val in values:
                if count > 0 and not key == "Restrictions":
                    strval += ", "
                count += 1
                if hasattr(val, "iri"):
                    strval += _html_links(val.iri, get_label(val))
                elif iri:
                    strval += _html_links(iri, val)
                elif key == "Restrictions":
                    strval += (
                        "<li>"
                        + _linkify_manchester(
                            asstring(val),
                            self.ontology,
                        )
                        + "</li>"
                    )
                elif isinstance(val, (owlready2.ClassConstruct,)):
                    strval += _linkify_manchester(
                        asstring(val),
                        self.ontology,
                    )
                else:
                    strval += str(_linkify_value(val))
                    strval = strval.replace("\n", "<br>")

            # Build a self-contained snippet to prevent table misalignment
            if key == "Restrictions":
                strval = (
                    f'<div class="restriction-list"><ul>{strval}</ul></div>'
                )

            lines.extend(
                [
                    "  <tr>",
                    '    <td class="element-table-key">'
                    f'<span class="element-table-key">'
                    f"{key}</span></td>",
                    f'    <td class="element-table-value">{strval}</td>',
                    "  </tr>",
                ]
            )

        def individual_group_header(cls, also):
            """Return a `(None, lines)` item with the header of a group of
            individuals of class `cls`.  `also` are individuals of `cls`
            that are documented under another class."""
            # Link within the page if the class is documented here
            url = (
                f"#{getiriname(cls.iri)}"
                if cls.iri in page_entity_iris
                else cls.iri
            )
            heading = f"Individuals of class {_rst_link(url, get_label(cls))}"
            group_lines = ["", heading, "^" * len(heading), ""]
            if also:
                links = ", ".join(
                    _html_links(ind.iri, get_label(ind)) for ind in also
                )
                group_lines.extend(
                    [
                        ".. raw:: html",
                        "",
                        f'   <p class="individuals-also">Also: {links}</p>',
                        "",
                    ]
                )
            return None, group_lines

        for subsection in subsections.split(","):
            if maps[subsection]:
                moduletitle = self.get_title().lower().replace(" ", "-")
                anchor = f"{moduletitle}-{subsection.replace('_', '-')}"
                lines.extend(
                    [
                        "",
                        f".. _{anchor}:",
                        "",
                        subsection.replace("_", " ").title(),
                        "-" * len(subsection),
                        "",
                    ]
                )
            if subsection == "individuals":
                items = []
                for cls, individuals, also in self.individuals_by_class():
                    items.append(individual_group_header(cls, also))
                    items.extend((ind, '"') for ind in individuals)
            else:
                items = [
                    (entity, "^")
                    for entity in sorted(maps[subsection], key=get_label)
                ]
            entity_type, badge = ENTITY_TYPES[subsection]
            for entity, underline in items:
                if entity is None:  # raw lines, like a group header
                    lines.extend(underline)
                    continue
                if hasattr(entity, "deprecated") and entity.deprecated.first():
                    continue
                label = get_label(entity)
                navid = navid2 = ""
                entity_anchor = getiriname(entity.iri)
                if entity_anchor in self.navids:
                    warnings.warn(f"duplicated entity names: {entity_anchor}")
                else:
                    self.navids.add(entity_anchor)
                    navid = f'   <div id="{entity_anchor}"></div>'
                if hasattr(entity, "prefLabel"):
                    preflabel = str(entity.prefLabel.first())
                    if preflabel != entity_anchor:
                        if preflabel in self.navids:
                            warnings.warn(f"duplicated prefLabel: {preflabel}")
                        else:
                            self.navids.add(preflabel)
                            navid2 = f'   <div id="{preflabel}"></div>'

                lines.extend(
                    [
                        ".. raw:: html",
                        "",
                        navid,
                        navid2,
                        "",
                        f"{label}",
                        underline * len(label),
                        "",
                        ".. raw:: html",
                        "",
                        f'  <span class="entity-badge entity-{entity_type}">'
                        f"{badge}</span>",
                        f'  <table class="element-table entity-{entity_type}">',
                    ]
                )
                add_keyvalue("IRI", entity.iri, entity.iri)
                if hasattr(entity, "get_annotations") or hasattr(
                    entity, "get_individual_annotations"
                ):
                    annotation_props, relations, undeclared = (
                        _entity_properties(
                            self.ontology.world, entity, declared
                        )
                    )
                    for prop in undeclared:
                        if prop not in warned:
                            warned.add(prop)
                            warnings.warn(
                                f"Property {prop.iri} is not declared in the "
                                "ontology or any of its imports. Its values "
                                "are not documented."
                            )
                    annotations = {}
                    for a in sorted(annotation_props, key=annotation_rank):
                        # pylint: disable=protected-access
                        values = a._get_values_for_class(entity)
                        if values:
                            annotations[a] = values
                    if len(annotations) > 0:
                        add_header("Annotations")

                    long_annotations = [
                        "http://www.w3.org/2004/02/skos/core#example",
                        "https://w3id.org/emmo#"
                        "EMMO_c7b62dd7_063a_4c2a_8504_42f7264ba83f",
                        "https://w3id.org/emmo#EMMO_967080e5_2f42_4eb2_a3a9_c58143e835f9",
                        "https://w3id.org/emmo#EMMO_31252f35_c767_4b97_a877_1235076c3e13",
                        "https://w3id.org/emmo#EMMO_70fe84ff_99b6_4206_a9fc_9a8931836d84",
                    ]

                    table_annotations = {
                        key: value
                        for key, value in annotations.items()
                        if get_label(key) not in CALLOUTS
                    }

                    for key, item in table_annotations.items():
                        if key.iri not in long_annotations:
                            add_keyvalue(get_label(key), table_annotations[key])
                        else:
                            add_keyvalue(get_label(key), item)

                    # Fetch parents (all direct superclasses)
                    parents = [
                        ent
                        for ent in entity.is_a
                        if (
                            isinstance(
                                ent,
                                (owlready2.ThingClass, owlready2.PropertyClass),
                            )
                        )
                    ]

                    # Fetch direct subclasses
                    subclasses = (
                        list(entity.subclasses())
                        if isinstance(entity, owlready2.ThingClass)
                        else []
                    )

                    # Fetch OWL restrictions (object property + someValuesFrom)
                    restrictions = [
                        restriction
                        for restriction in entity.is_a
                        if isinstance(restriction, owlready2.Restriction)
                    ]

                    if entity.is_a or entity.equivalent_to:
                        add_header("Formal description")
                        for r in entity.equivalent_to:

                            # FIXME: Skip restrictions with value None to work
                            # around bug in Owlready2 that doesn't handle custom
                            # datatypes in restrictions correctly...
                            if hasattr(r, "value") and r.value is None:
                                continue

                            add_keyvalue(
                                "equivalentTo",
                                r,
                            )
                        if hasattr(entity, "inverse") and entity.inverse:
                            add_keyvalue("inverseOf", entity.inverse)
                        # Add SubclassOf/SubPropertyOf/InstanceOf for direct parents
                        if isinstance(entity, owlready2.ThingClass):
                            add_keyvalue("subClassOf", parents)
                        elif isinstance(entity, (owlready2.PropertyClass)):
                            add_keyvalue("subPropertyOf", parents)
                        elif isinstance(entity, owlready2.Thing):
                            add_keyvalue("Instance of", parents)
                            # Add object and data property values
                            for prop in sorted(relations, key=get_label):
                                values = list(prop[entity])
                                if values:
                                    add_keyvalue(
                                        _html_links(prop.iri, get_label(prop)),
                                        values,
                                    )
                        # Add Subclasses if any
                        if subclasses:
                            add_keyvalue("Subclasses", subclasses)

                        # Add Restrictions if any
                        if restrictions:
                            add_keyvalue("Restrictions", restrictions)
                        if isinstance(entity, owlready2.PropertyClass):
                            # Add domain and range for properties
                            try:
                                # Remove None from domain list if present (Owlready2 quirk)
                                entity.domain = [
                                    d for d in entity.domain if d is not None
                                ]
                                if entity.domain:
                                    add_keyvalue("Domain", entity.domain)
                            except (NoSuchLabelError, AttributeError):
                                pass
                            try:
                                # Remove None from range lists if present
                                # (Owlready2 quirk). Use the range IRI only for
                                # Python datatypes, otherwise keep the ontology
                                # entity so it is rendered as an internal link.
                                ranges = [
                                    r for r in entity.range if r is not None
                                ]
                                range_iris = [
                                    r for r in entity.range_iri if r is not None
                                ]

                                range_values = [
                                    (
                                        range_
                                        if hasattr(range_, "iri")
                                        else range_iri
                                    )
                                    for range_, range_iri in zip(
                                        ranges, range_iris
                                    )
                                ]

                                if range_values:
                                    add_keyvalue("Range", range_values)
                            except (NoSuchLabelError, AttributeError):
                                pass

                    lines.extend(["  </table>", ""])

                    # raw html block content (indented)
                    lines.extend(
                        [
                            "  </table>",
                            "",  # end of indented raw content
                            "",  # blank line after raw directive block
                        ]
                    )
                    callout_annotations = {
                        key: value
                        for key, value in annotations.items()
                        if get_label(key) in CALLOUTS
                    }

                    def _indent(block: str, n: int = 3) -> str:
                        pad = " " * n
                        return "\n".join(
                            (pad + ln) if ln.strip() else ""
                            for ln in block.splitlines()
                        )

                    for key, item in callout_annotations.items():
                        directive, title = CALLOUTS[get_label(key)]
                        lines.extend(
                            [
                                f".. {directive}::"
                                + (f" {title}" if title else "")
                                + "\n\n"
                            ]
                        )
                        content = _extract_all_annotations(item)
                        content = "\n\n".join(content)
                        content = _indent(content, n=3)
                        lines.extend([content, ""])

                    lines.extend(["\n"])  # blank line between callouts

        lines = "\n".join(lines)

        return lines


class ReferenceDocumentation:
    """Reference documentation for ontologies.

    Arguments:
        ontologies: Ontologies to include in the generated documentation.
            All entities in these ontologies will be included.
        imported: Whether to include imported ontologies.
        recursive: Whether to recursively import all imported ontologies.
            Implies `recursive=True`.
        iri_regex: A regular expression that the IRI of documented entities
            should match.
        title: Title of the reference index section. Defaults to
            ``"Reference Index"``.
        exclude: Entities that should not be listed, as IRIs or CURIEs.
        exclude_modules: Modules (ontologies) whose entities should not be
            listed.  A module can be given by its IRI, version IRI, base
            IRI or name.
        module_order: Preferred order of the modules in the reference
            index, given by IRI, version IRI, base IRI or name.  Listed
            modules come first in the given order, followed by the
            remaining modules in their default order.

    Excluded entities and modules are only left out of the reference
    index.  They are still loaded, so that e.g. the About page can use
    them (like names of contributors).
    """

    def __init__(  # pylint: disable=too-many-arguments,too-many-branches
        self,
        ontologies: "Iterable[Ontology]",
        *,
        imported: bool = True,
        recursive: bool = False,
        iri_regex: "Optional[str]" = None,
        title: str = "Reference Index",
        exclude: "Optional[Iterable[str]]" = None,
        exclude_modules: "Optional[Iterable[str]]" = None,
        module_order: "Optional[Iterable[str]]" = None,
    ) -> None:
        if isinstance(ontologies, (Ontology, str, Path)):
            ontologies = [ontologies]

        if recursive:
            imported = True

        self.title = title
        self.iri_regex = iri_regex
        self.module_documentations = []
        self.excluded_modules = []

        # Explicitly included ontologies
        included_ontologies = {}
        for onto in ontologies:
            if isinstance(onto, (str, Path)):
                onto = get_ontology(onto).load()
            elif not isinstance(onto, Ontology):
                raise TypeError(
                    "expected ontology as an IRI, Path or Ontology object, "
                    f"got: {onto}"
                )
            if onto.base_iri not in included_ontologies:
                included_ontologies[onto.base_iri] = onto

        # Indirectly included ontologies (imported)
        if imported:
            for onto in list(included_ontologies.values()):
                for o in onto.get_imported_ontologies(recursive=recursive):
                    if o.base_iri not in included_ontologies:
                        included_ontologies[o.base_iri] = o

        if not included_ontologies:
            raise ValueError("No ontologies to document")
        self._top_ontology = next(iter(included_ontologies.values()))

        # Entities and modules to leave out of the reference index
        self.exclude = {
            _expand_curie(self._top_ontology, iri) for iri in exclude or ()
        }
        exclude_modules = {
            _expand_curie(self._top_ontology, module)
            for module in exclude_modules or ()
        }

        # Module documentations
        for onto in self._order_modules(
            list(included_ontologies.values()), module_order
        ):
            if exclude_modules & _ontology_identifiers(onto):
                self.excluded_modules.append(onto)
                continue
            self.module_documentations.append(
                ModuleDocumentation(
                    onto, iri_regex=iri_regex, exclude=self.exclude
                )
            )

    def _order_modules(
        self,
        ontologies: "list[Ontology]",
        module_order: "Optional[Iterable[str]]",
    ) -> "list[Ontology]":
        """Return `ontologies` sorted according to `module_order`.

        Modules matching an entry in `module_order` come first, in the
        given order.  The remaining modules keep their original order.
        Entries that do not match any module are ignored, such that the
        same order can be used for several reference indices.
        """
        if not module_order:
            return ontologies
        identifiers = [_ontology_identifiers(onto) for onto in ontologies]
        ordered = []
        for module in module_order:
            module_id = _expand_curie(self._top_ontology, module)
            ordered.extend(
                i
                for i, ids in enumerate(identifiers)
                if module_id in ids and i not in ordered
            )
        ordered.extend(i for i in range(len(ontologies)) if i not in ordered)
        return [ontologies[i] for i in ordered]

    def get_header(self) -> str:
        """Return the reStructuredText header as a string."""
        header = "=" * len(self.title)
        return f"\n{header}\n{self.title}\n{header}\n"

    def get_refdoc(
        self,
        header: bool = True,
        subsections: str = "all",
        module_summary: bool = False,
        about: "Optional[tuple[str, Ontology]]" = None,
    ) -> str:
        """Return reference documentation of all module entities.

        Arguments:
            header: Whether to also include the header in the returned
                documentation.
            subsections: Comma-separated list of subsections to include in
                the returned documentation. See ModuleDocumentation.get_refdoc()
                for more info.
            module_summary: Whether to add a short summary (IRI, version
                and abstract) below the header of each module.
            about: Optional ``(docname, ontology)`` tuple referring to an
                About page documenting the metadata of `ontology`.  The
                module documenting that ontology links to the About page
                instead of showing a summary.

        Returns:
            String with reference documentation.
        """
        moduledocs = []
        nonempty_modules = [
            md for md in self.module_documentations if md.nonempty()
        ]
        include_module_prefix = len(nonempty_modules) > 1
        if header:
            moduledocs.append(self.get_header())
        moduledocs.extend(
            md.get_refdoc(
                subsections=subsections,
                include_module_prefix=include_module_prefix,
                summary=self._module_summary(md, module_summary, about),
            )
            for md in nonempty_modules
        )
        return "\n".join(moduledocs)

    @staticmethod
    def _module_summary(
        md: "ModuleDocumentation",
        module_summary: bool,
        about: "Optional[tuple[str, Ontology]]",
    ) -> "Optional[str]":
        """Return the summary to show below the header of module `md`."""
        if about and md.ontology is not None:
            docname, about_onto = about
            if md.ontology.base_iri == about_onto.base_iri:
                return (
                    f"See :doc:`{docname}` for the metadata of this "
                    "ontology.\n"
                )
        if module_summary and md.ontology is not None:
            return OntologyMetadataDocumentation(md.ontology).get_summary()
        return None

    def top_ontology(self) -> Ontology:
        """Return the top-level ontology.

        This is the first ontology given, even if it is excluded from
        the reference index."""
        return self._top_ontology

    def write_refdoc(  # pylint: disable=too-many-arguments
        self,
        docfile=None,
        subsections="all",
        orphan=False,
        *,
        module_summary=False,
        about=None,
    ):
        """Write reference documentation to disk.

        Arguments:
            docfile: Name of file to write to. Defaults to the name of
                the top ontology with extension `.rst`.
            subsections: Comma-separated list of subsections to include in
                the returned documentation. See ModuleDocumentation.get_refdoc()
                for more info.
            orphan: Whether to mark the generated page as orphaned in Sphinx.
            module_summary: See get_refdoc().
            about: See get_refdoc().
        """
        if not docfile:
            docfile = self.top_ontology().name + ".rst"
        content = self.get_refdoc(
            subsections=subsections,
            module_summary=module_summary,
            about=about,
        )
        if orphan:
            content = f":orphan:\n\n{content}"
        Path(docfile).write_text(content, encoding="utf8")


class OntologyDocumentation:
    """Full ontology documentation helper.

    This class orchestrates full documentation generation.

    Arguments:
        ontologies: Ontologies for the primary reference index.
        imported: Whether to include imported ontologies.
        recursive: Whether to recursively import all imported ontologies.
            Implies ``imported=True``.
        iri_regex: Optional regular expression for filtering entity IRIs.
        title: Title for the primary reference index. Default: Reference Index
        subsections: Comma-separated subsections to include in the primary
            reference index.
        module_summary: Whether to show a short summary (IRI, version and
            abstract) below the header of each module in the primary
            reference index.
        about: Whether to generate an About page with the metadata of the
            top ontology.
        about_title: Title of the About page in the navigation.
        about_order: Preferred order of the metadata properties on the
            About page, as IRIs or CURIEs.  Default: :data:`ABOUT_ORDER`.
        about_exclude: Metadata properties to leave out of the About page,
            as IRIs or CURIEs.
        exclude: Entities to leave out of the primary reference index, as
            IRIs or CURIEs.  They are still used on the About page.
        exclude_modules: Modules to leave out of the primary reference
            index, given by IRI, version IRI, base IRI or name.  They are
            still used on the About page.
        module_order: Preferred order of the modules in the primary
            reference index, given by IRI, version IRI, base IRI or name.
            Modules not listed are shown after these.

    """

    def __init__(  # pylint: disable=too-many-arguments
        self,
        ontologies: "Iterable[Ontology]",
        *,
        imported: bool = True,
        recursive: bool = False,
        iri_regex: "Optional[str]" = None,
        title: str = "Reference Index",
        subsections: str = "all",
        module_summary: bool = True,
        about: bool = True,
        about_title: str = "About",
        about_order: "Optional[Iterable[str]]" = None,
        about_exclude: "Optional[Iterable[str]]" = None,
        exclude: "Optional[Iterable[str]]" = None,
        exclude_modules: "Optional[Iterable[str]]" = None,
        module_order: "Optional[Iterable[str]]" = None,
    ) -> None:
        self.reference_documentations = []
        self._reference_docnames = []
        self._reference_subsections = []
        self._reference_module_summary = []
        self.add_reference(
            ontologies=ontologies,
            imported=imported,
            recursive=recursive,
            iri_regex=iri_regex,
            title=title,
            subsections=subsections,
            module_summary=module_summary,
            exclude=exclude,
            exclude_modules=exclude_modules,
            module_order=module_order,
        )
        self.about_title = about_title
        self.about = (
            OntologyMetadataDocumentation(
                self.top_ontology(),
                order=about_order,
                exclude=about_exclude,
            )
            if about
            else None
        )

    @property
    def about_docname(self) -> "Optional[str]":
        """Docname (without suffix) of the About page, or None if there
        is no About page."""
        if self.about is None:
            return None
        docname = "about"
        while docname in self._reference_docnames:
            docname = f"{docname}-ontology"
        return docname

    def _about_ref(self) -> "Optional[tuple[str, Ontology]]":
        """Return the `about` argument for ReferenceDocumentation."""
        if self.about is None:
            return None
        return (self.about_docname, self.about.ontology)

    def get_about_doc(self) -> str:
        """Return the About page as reStructuredText."""
        if self.about is None:
            raise ValueError("About page is disabled")
        return self.about.get_doc()

    def write_about_doc(
        self,
        outdir: "str | Path" = ".",
        overwrite: bool = False,
    ) -> None:
        """Write the About page to `outdir`, if enabled."""
        if self.about is None:
            return
        outfile = Path(outdir) / f"{self.about_docname}.rst"
        if outfile.exists() and not overwrite:
            warnings.warn(f"About file already exists: {outfile}")
            return
        outfile.parent.mkdir(parents=True, exist_ok=True)
        outfile.write_text(self.about.get_doc(), encoding="utf8")

    def add_reference_documentation(
        self,
        reference_documentation: ReferenceDocumentation,
        docfile: "Optional[str]" = None,
        subsections: str = "all",
        module_summary: bool = True,
    ) -> None:
        """Add an existing reference documentation object.

        Arguments:
            reference_documentation: Reference section to include.
            docfile: Optional output filename for this reference section.
                If omitted, the top ontology name is used.
            subsections: Comma-separated subsections to include for this
                reference section. Defaults to ``"all"``.
            module_summary: Whether to show a short summary below the
                header of each module.
        """
        self.reference_documentations.append(reference_documentation)
        if docfile:
            docname = Path(docfile).stem
        else:
            docname = reference_documentation.top_ontology().name
        self._reference_docnames.append(docname)
        self._reference_subsections.append(subsections or "all")
        self._reference_module_summary.append(module_summary)

    def add_reference(  # pylint: disable=too-many-arguments
        self,
        ontologies: "Iterable[Ontology]",
        *,
        imported: bool = True,
        recursive: bool = False,
        iri_regex: "Optional[str]" = None,
        title: str = "Reference Index",
        docfile: "Optional[str]" = None,
        subsections: str = "all",
        module_summary: bool = True,
        exclude: "Optional[Iterable[str]]" = None,
        exclude_modules: "Optional[Iterable[str]]" = None,
        module_order: "Optional[Iterable[str]]" = None,
    ) -> ReferenceDocumentation:
        """Create and add a reference documentation section.

        Arguments:
            ontologies: Ontologies for the new reference section.
            imported: Whether to include imported ontologies.
            recursive: Whether to recursively import imported ontologies.
            iri_regex: Optional regular expression for filtering entity IRIs.
            title: Title for this reference section.
            docfile: Optional output filename for this reference section.
            subsections: Comma-separated subsections to include for this
                reference section. Defaults to ``"all"``.
            module_summary: Whether to show a short summary below the
                header of each module.
            exclude: Entities to leave out, as IRIs or CURIEs.
            exclude_modules: Modules to leave out, given by IRI, version
                IRI, base IRI or name.
            module_order: Preferred order of the modules, given by IRI,
                version IRI, base IRI or name.  Modules not listed are
                shown after these.

        Returns:
            The newly created :class:`ReferenceDocumentation` instance.
        """
        refdoc = ReferenceDocumentation(
            ontologies=ontologies,
            imported=imported,
            recursive=recursive,
            iri_regex=iri_regex,
            title=title,
            exclude=exclude,
            exclude_modules=exclude_modules,
            module_order=module_order,
        )
        self.add_reference_documentation(
            refdoc,
            docfile=docfile,
            subsections=subsections,
            module_summary=module_summary,
        )
        return refdoc

    def _reference_docname(self, reference_index: int) -> str:
        """Return output docname (without suffix) for a reference section."""
        return self._reference_docnames[reference_index]

    def top_ontology(self) -> Ontology:
        """Return the top-level ontology of the primary reference section."""
        return self.reference_documentations[0].top_ontology()

    def get_header(self, reference_index: int = 0) -> str:
        """Return the RST header for one reference section."""
        return self.reference_documentations[reference_index].get_header()

    def get_refdoc(
        self,
        header: bool = True,
        subsections: "Optional[str]" = None,
        reference_index: int = 0,
    ) -> str:
        """Return one reference section as RST.

        This method keeps backward compatibility with earlier APIs by
        defaulting to the primary reference section.
        """
        if subsections is None:
            subsections = self._reference_subsections[reference_index]
        return self.reference_documentations[reference_index].get_refdoc(
            header=header,
            subsections=subsections,
            module_summary=self._reference_module_summary[reference_index],
            about=self._about_ref(),
        )

    def get_combined_refdoc(self, subsections: "Optional[str]" = None) -> str:
        """Return all reference sections combined in one RST string."""
        return "\n".join(
            self.get_refdoc(
                header=True, subsections=subsections, reference_index=idx
            )
            for idx in range(len(self.reference_documentations))
        )

    def write_refdoc(
        self,
        docfile: "Optional[str]" = None,
        subsections: "Optional[str]" = None,
        reference_index: int = 0,
        orphan: bool = False,
    ) -> None:
        """Write one reference section to disk.

        Defaults to writing the primary reference section.
        """
        if not docfile:
            docfile = self._reference_docname(reference_index) + ".rst"
        self.reference_documentations[reference_index].write_refdoc(
            docfile=docfile,
            subsections=(
                subsections
                if subsections is not None
                else self._reference_subsections[reference_index]
            ),
            orphan=orphan,
            module_summary=self._reference_module_summary[reference_index],
            about=self._about_ref(),
        )

    def write_reference_docs(
        self,
        outdir: "str | Path" = ".",
        subsections: "Optional[str]" = None,
        overwrite: bool = False,
    ) -> None:
        """Write all configured reference sections to separate RST files.

        The About page is also written, if enabled.

        Arguments:
            outdir: Output directory for generated reference files.
            subsections: Subsections to include in each reference section.
            overwrite: Whether to overwrite existing files.
        """
        outdir = Path(outdir)
        outdir.mkdir(parents=True, exist_ok=True)
        for idx, _ in enumerate(self.reference_documentations):

            outfile = outdir / f"{self._reference_docname(idx)}.rst"
            if outfile.exists() and not overwrite:
                warnings.warn(f"Reference file already exists: {outfile}")
                continue
            self.write_refdoc(
                docfile=outfile,
                subsections=subsections,
                reference_index=idx,
                orphan=(idx > 0),
            )
        self.write_about_doc(outdir=outdir, overwrite=overwrite)

    def write_reference_indices_template(
        self,
        templatefile="_templates/reference-indices.html",
        overwrite=False,
    ):
        """Write a custom sidebar template linking all reference indices."""
        pages = [
            (self._reference_docname(index), refdoc.title)
            for index, refdoc in enumerate(self.reference_documentations)
        ]
        if self.about is not None:
            pages.insert(0, (self.about_docname, self.about_title))
        links = "\n".join(
            "      <li><a href=\"{{ pathto('"
            + docname
            + "') }}\">"
            + title
            + "</a></li>"
            for docname, title in pages
        )
        content = f"""<div class=\"sidebar-secondary-item\">\n  <div class=\"sidebar-secondary-item__title\">Reference Indices</div>\n  <ul class=\"bd-sidenav\">\n{links}\n  </ul>\n</div>\n"""
        outpath = Path(templatefile)
        if not overwrite and outpath.exists():
            warnings.warn(
                f"reference-indices.html file already exists: {outpath}"
            )
            return
        outpath.parent.mkdir(parents=True, exist_ok=True)
        outpath.write_text(content, encoding="utf8")

    def write_index_template(
        self,
        indexfile="index.rst",
        docfile=None,
        overwrite=False,
        docs_dir=None,
    ):
        """Write a basic template index.rst file to disk.

        Arguments:
            indexfile: Name of index file to write.
            docfile: Name of generated documentation file.  If not given,
                the name of the top ontology will be used.
            overwrite: Whether to overwrite an existing file.
            docs_dir: Path to the source docs directory.  If given and an
                ``index.md`` exists inside it, that file is included as the
                landing page (copied to the build directory under the same
                name).  Otherwise ``../README.md`` is used.
        """
        primary_docname = (
            Path(docfile).stem if docfile else self._reference_docname(0)
        )
        entries = (
            f"   {self.reference_documentations[0].title} "
            f"<{primary_docname}.rst>"
        )
        if self.about is not None:
            entries = (
                f"   {self.about_title} <{self.about_docname}.rst>\n{entries}"
            )

        if docs_dir is not None and (Path(docs_dir) / "index.md").exists():
            rel_docs = Path(docs_dir).name
            include_line = f".. include:: {rel_docs}/index.md\n   :parser: myst_parser.sphinx_"
        else:
            include_line = (
                ".. include:: ../README.md\n   :parser: myst_parser.sphinx_"
            )

        content = f"""
.. toctree::
   :includehidden:
   :hidden:

{entries}

{include_line}

"""
        outpath = Path(indexfile)
        if not overwrite and outpath.exists():
            warnings.warn(f"index.rst file already exists: {outpath}")
            return

        outpath.write_text(content, encoding="utf8")

    def write_conf_template(
        # pylint: disable=too-many-arguments, too-many-locals
        # pylint: disable=too-many-positional-arguments
        self,
        conffile="conf.py",
        docfile=None,
        overwrite=False,
        github_repository=None,
        git_base_url="github.com",
    ):
        """Write basic template sphinx conf.py file to disk.

        Arguments:
            conffile: Name of configuration file to write.
            docfile: Name of generated documentation file.  If not given,
                the name of the top ontology will be used.
            overwrite: Whether to overwrite an existing file.
            github_repository: Optional GitHub repository in the form
                "OWNER/REPO".
            git_base_url: Base host (or URL) for the git server.
        """
        # pylint: disable=redefined-builtin
        top_onto = self.top_ontology()
        meta = OntologyMetadataDocumentation(top_onto)

        iri = str(meta.node)
        authors = meta.get_names(DCTERMS.creator)
        licenses = meta.get_names(DCTERMS.license)
        releases = meta.get_names(OWL.versionInfo)
        license = licenses[0] if licenses else None
        release = releases[0] if releases else "1.0"

        author = ", ".join(authors) if authors else "<AUTHOR>"
        copyright = license if license else f"{time.strftime('%Y')}, {author}"
        base = git_base_url.rstrip("/") if git_base_url else "github.com"
        if base.startswith("http://") or base.startswith("https://"):
            base_url = base
        else:
            base_url = f"https://{base}"

        if github_repository and "/" in github_repository:
            github_url = f"{base_url}/{github_repository}"
            if base.endswith("github.com"):
                owner, repo = github_repository.split("/", 1)
                widoco_url = (
                    f"https://{owner}.github.io/{repo}/widoco/index-en.html"
                )
            else:
                widoco_url = (
                    f"{github_url}/-/tree/gh-pages/widoco/index-en.html"
                )
        else:
            github_url = (
                "https://github.com/"
                f"emmo-repo/domain-{top_onto.name.lower()}"
            )
            widoco_url = (
                "https://emmo-repo.github.io/"
                f"domain-{top_onto.name.lower()}/widoco/index-en.html"
            )
        # pylint: disable=line-too-long
        content = f"""\
# Configuration file for the Sphinx documentation builder.
#
# For the full list of built-in configuration values, see the documentation:
# https://www.sphinx-doc.org/en/master/usage/configuration.html

# -- Project information -----------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#project-information

project = {top_onto.name!r}
copyright = {copyright!r}
author = {author!r}
release = {release!r}

# -- General configuration ---------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#general-configuration

extensions = [
    "myst_parser",
    "sphinx_design",
]

source_suffix = {{
    ".rst": "restructuredtext",
    ".md": "markdown",
}}

templates_path = ['_templates']
exclude_patterns = ['_build', 'Thumbs.db', '.DS_Store']

# Pygments styles are Sphinx settings (not theme options)
pygments_style = "friendly"
pygments_dark_style = "lightbulb"


# -- Options for HTML output -------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#options-for-html-output

html_theme = "pydata_sphinx_theme"

html_theme_options = {{
    # Remove left sidebar content (primary sidebar)
    "primary_sidebar_items": [],

    # Navigation depth (only matters if you show a nav in the sidebar)
    "show_nav_level": 2,

    # Disable right "On this page" TOC everywhere
    "show_toc_level": 0,
    "secondary_sidebar_items": ["reference-indices.html"],

    # Navbar
    "navbar_center": ["navbar-nav"],
    "navbar_end": ["navbar-icon-links", "theme-switcher", "search-button"],

    # Icon links (Font Awesome 6 classes)
    "icon_links": [
        {{
            "name": "GitHub",
            "url": "{github_url}",
            "icon": "fa-brands fa-github",
        }},
        {{
            "name": "Ontology Homepage",
            "url": "{iri}",
            "icon": "fa-solid fa-globe",
        }},
        {{
            "name": "WIDOCO Documentation",
            "url": "{widoco_url}",
            "icon": "fa-solid fa-file-lines",
        }}
    ],
    "show_prev_next": False,
    "footer_start": ["copyright"],
    "footer_center": ["sphinx-version"],
}}
html_static_path = ["_static"]
html_title = f"{top_onto.name.capitalize()} Ontology"
html_css_files = ["custom.css"]
html_js_files = ["toc-collapsible.js"]

# html_sidebars keys are docname globs. Apply everywhere unless you truly want per-page overrides.
html_sidebars = {{
    "**": ["search-field.html", "page-toc.html", "edit-this-page.html"],
}}
"""

        if not conffile:
            conffile = Path(docfile).with_name("conf.py")
        if not overwrite and conffile.exists():
            warnings.warn(f"conf.py file already exists: {conffile}")
            return

        conffile.write_text(content, encoding="utf8")
        self.write_reference_indices_template(
            templatefile=Path(conffile).with_name("_templates")
            / "reference-indices.html",
            overwrite=True,
        )

    def copy_css_file(
        self,
        source: str | Path = SETUPTEMPLATES_DIR / "css" / "custom.css",
    ) -> Path:
        """
        Copy a custom CSS file into the Sphinx HTML static directory.

        The source may be:
          - a URL (http/https),
          - an absolute local path,
          - a relative local path.

        Parameters
        ----------
        source : str or pathlib.Path, optional
            Location of the CSS file to copy.

        Returns
        -------
        pathlib.Path
            Path to the copied CSS file.
        """
        static_dir = Path("build") / "_static"
        static_dir.mkdir(parents=True, exist_ok=True)

        destination = static_dir / "custom.css"

        # URL source
        if urlparse(str(source)).scheme in ("http", "https"):
            with urlopen(source) as response, open(  # nosec
                destination, "wb"
            ) as f:  # nosec
                shutil.copyfileobj(response, f)
        # Local path source
        else:
            source_path = Path(source)
            if not source_path.exists():
                raise FileNotFoundError(f"CSS source not found: {source_path}")
            shutil.copyfile(source_path, destination)

        print(f"Copied CSS file to: {destination}")
        return destination

    def copy_js_file(
        self,
        source: str | Path = (SETUPTEMPLATES_DIR / "js" / "toc-collapsible.js"),
    ) -> Path:
        """
        Copy the collapsible-TOC JavaScript file into the Sphinx HTML
        static directory.

        The source may be:
          - a URL (http/https),
          - an absolute local path,
          - a relative local path.

        Parameters
        ----------
        source : str or pathlib.Path, optional
            Location of the JS file to copy.

        Returns
        -------
        pathlib.Path
            Path to the copied JS file.
        """
        static_dir = Path("build") / "_static"
        static_dir.mkdir(parents=True, exist_ok=True)

        destination = static_dir / "toc-collapsible.js"

        # URL source
        if urlparse(str(source)).scheme in ("http", "https"):
            with urlopen(source) as response, open(  # nosec
                destination, "wb"
            ) as f:  # nosec
                shutil.copyfileobj(response, f)
        # Local path source
        else:
            source_path = Path(source)
            if not source_path.exists():
                raise FileNotFoundError(f"JS source not found: {source_path}")
            shutil.copyfile(source_path, destination)

        print(f"Copied JS file to: {destination}")
        return destination
