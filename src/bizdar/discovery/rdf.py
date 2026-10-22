"""Bounded, network-free RDF/XML provenance checks for the DCAT discovery subset.

This consumer reconstructs graph references from original captured bytes. Saved
candidate extensions cannot substitute for the publisher's metadata. Unsupported
RDF syntax stays quarantined; no schemas, contexts or entities are retrieved.
"""

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
DCAT = "http://www.w3.org/ns/dcat#"
DCT = "http://purl.org/dc/terms/"
FOAF = "http://xmlns.com/foaf/0.1/"
XML = "http://www.w3.org/XML/1998/namespace"


def tag(namespace: str, local: str) -> str:
    return "{" + namespace + "}" + local


def _iri(base: str, value: str) -> str:
    result = urljoin(base, value)
    parsed = urlsplit(result)
    if (
        len(result) > 4096
        or not parsed.scheme
        or parsed.username is not None
        or any(c.isspace() for c in value)
    ):
        raise ValueError("invalid_rdf_iri")
    return result


class _Tree(ET.TreeBuilder):
    def __init__(self):
        super().__init__()
        self.depth = 0
        self.elements = 0
        self.text_sizes = []
        self.tokens = 0
        self.namespaces = 0

    def _token(self):
        self.tokens += 1
        if self.tokens > 200_000:
            raise ValueError("rdf_xml_token_limit")

    def start_ns(self, prefix, uri):
        self.namespaces += 1
        if self.namespaces > 100:
            raise ValueError("rdf_xml_attribute_limit")

    def comment(self, text):
        self._token()

    def start(self, name, attrs):
        self._token()
        self.depth += 1
        self.elements += 1
        if self.depth > 32 or self.elements > 50_000 or len(attrs) + self.namespaces > 100:
            raise ValueError("rdf_xml_complexity_limit")
        self.namespaces = 0
        self.text_sizes.append(0)
        return super().start(name, attrs)

    def end(self, name):
        self._token()
        result = super().end(name)
        self.depth -= 1
        self.text_sizes.pop()
        return result

    def data(self, data):
        self._token()
        if self.text_sizes:
            self.text_sizes[-1] += len(data.encode("utf-8"))
            if self.text_sizes[-1] > 65_536:
                raise ValueError("rdf_literal_limit")
        return super().data(data)

    def doctype(self, name, pubid, system):
        raise ValueError("rdf_doctype_unsupported")

    def pi(self, target, text):
        raise ValueError("rdf_processing_instruction_unsupported")


@dataclass(frozen=True)
class Value:
    text: str
    resource: bool = False
    language: str = ""


class Graph:
    def __init__(self, data: bytes, base: str):
        if len(data) > 8 << 20:
            raise ValueError("rdf_body_limit")
        try:
            root = ET.fromstring(data, parser=ET.XMLParser(target=_Tree()))
        except ET.ParseError as error:
            raise ValueError("malformed_rdf_xml") from error
        self.nodes: dict[str, dict[str, list[Value]]] = {}
        self.blank = 0
        self.triples = 0
        if root.tag == tag(RDF, "RDF"):
            base, language = self._scope(root, base, "")
            self._attributes(root, set())
            self._no_text(root)
            for child in root:
                self._node(child, base, language)
        else:
            self._node(root, base, "")

    @staticmethod
    def _scope(element, base, language):
        return (
            _iri(base, element.get(tag(XML, "base"), "")),
            element.get(tag(XML, "lang"), language).lower(),
        )

    @staticmethod
    def _attributes(element, allowed):
        if set(element.attrib) - allowed - {tag(XML, "base"), tag(XML, "lang")}:
            raise ValueError("unsupported_rdf_attribute")

    @staticmethod
    def _no_text(element):
        if (element.text or "").strip() or any((child.tail or "").strip() for child in element):
            raise ValueError("unsupported_rdf_mixed_content")

    def _anonymous(self):
        self.blank += 1
        return f"_:generated:{self.blank}"

    def _ensure(self, key):
        if key not in self.nodes:
            if len(self.nodes) >= 10_000:
                raise ValueError("rdf_node_limit")
            self.nodes[key] = {}
        return key

    def _add(self, key, predicate, value):
        self.triples += 1
        if self.triples > 30_000:
            raise ValueError("rdf_triple_limit")
        self.nodes[key].setdefault(predicate, []).append(value)

    @staticmethod
    def _name(value):
        # Match the producer's deliberately restricted nodeID/ID syntax.
        if (
            not value
            or len(value) > 200
            or value[0] not in "_ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
            or any(
                c not in "_-.ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
                for c in value
            )
        ):
            raise ValueError("unsupported_rdf_node_identifier")
        return value

    def _node(self, element, base, language):
        base, language = self._scope(element, base, language)
        self._no_text(element)
        identities = [
            name for name in ("about", "ID", "nodeID") if tag(RDF, name) in element.attrib
        ]
        if len(identities) > 1:
            raise ValueError("conflicting_rdf_identity")
        if not identities:
            key = self._anonymous()
        else:
            name = identities[0]
            value = element.attrib[tag(RDF, name)]
            if name == "about":
                key = _iri(base, value)
            elif name == "ID":
                key = _iri(base, "#" + self._name(value))
            else:
                key = "_:named:" + self._name(value)
        self._ensure(key)
        if not element.tag.startswith("{") or (
            element.tag.startswith("{" + RDF + "}") and element.tag != tag(RDF, "Description")
        ):
            raise ValueError("unsupported_rdf_node")
        if element.tag != tag(RDF, "Description"):
            self._add(key, tag(RDF, "type"), Value(element.tag[1:].replace("}", "", 1), True))
        for name, value in element.attrib.items():
            if name in {tag(XML, "base"), tag(XML, "lang"), *(tag(RDF, n) for n in identities)}:
                continue
            if not name.startswith("{") or name.startswith(("{" + RDF + "}", "{" + XML + "}")):
                raise ValueError("unsupported_rdf_node_attribute")
            self._add(key, name, Value(value, language=language))
        self._properties(key, element, base, language)
        return key

    def _properties(self, key, element, base, language):
        for prop in element:
            child_base, child_language = self._scope(prop, base, language)
            if not prop.tag.startswith("{") or (
                prop.tag.startswith("{" + RDF + "}") and prop.tag != tag(RDF, "type")
            ):
                raise ValueError("unsupported_rdf_property")
            forms = [
                name
                for name in ("resource", "nodeID", "parseType", "datatype")
                if tag(RDF, name) in prop.attrib
            ]
            if len(forms) > 1:
                raise ValueError("conflicting_rdf_property")
            self._attributes(prop, {tag(RDF, name) for name in forms})
            form = forms[0] if forms else ""
            if form in {"resource", "nodeID"}:
                self._no_text(prop)
                if len(prop):
                    raise ValueError("rdf_reference_contains_children")
                text = prop.attrib[tag(RDF, form)]
                text = (
                    _iri(child_base, text) if form == "resource" else "_:named:" + self._name(text)
                )
                value = Value(text, True)
            elif form == "parseType":
                if prop.attrib[tag(RDF, form)] != "Resource":
                    raise ValueError("unsupported_rdf_parse_type")
                self._no_text(prop)
                text = self._ensure(self._anonymous())
                self._properties(text, prop, child_base, child_language)
                value = Value(text, True)
            elif len(prop):
                self._no_text(prop)
                if len(prop) != 1 or form:
                    raise ValueError("unsupported_rdf_property_contents")
                value = Value(self._node(prop[0], child_base, child_language), True)
            else:
                value = Value((prop.text or "").strip(), language=child_language)
            self._add(key, prop.tag, value)

    def values(self, key, predicate):
        return self.nodes.get(key, {}).get(predicate, [])

    def one(self, key, predicate, *, resource_only=False):
        values = {
            v.text
            for v in self.values(key, predicate)
            if v.text and (v.resource or not resource_only)
        }
        return next(iter(values)) if len(values) == 1 else ""

    def literal(self, key, predicate):
        values = [v for v in self.values(key, predicate) if v.text and not v.resource]
        priority = lambda v: (  # noqa: E731
            0 if v.language == "en" or v.language.startswith("en-") else 1 if not v.language else 2,
            v.language,
            v.text,
        )
        return min(values, key=priority).text if values else ""

    def license_for(self, candidate):
        ext = candidate.extensions
        matches = []
        for key in self.nodes:
            if Value(DCAT + "Dataset", True) not in self.values(key, tag(RDF, "type")):
                continue
            dataset_id = self.one(key, tag(DCT, "identifier"))
            if not dataset_id and not key.startswith("_:"):
                dataset_id = key
            if dataset_id != ext.get("acquisition.dataset_id"):
                continue
            publisher_key = self.one(key, tag(DCT, "publisher"), resource_only=True)
            publisher = self.literal(publisher_key, tag(FOAF, "name"))
            license_id = self.one(key, tag(DCT, "license"))
            for distribution in self.values(key, tag(DCAT, "distribution")):
                if not distribution.resource:
                    raise ValueError("rdf_distribution_is_not_resource")
                downloads = self.values(distribution.text, tag(DCAT, "downloadURL"))
                for download in downloads:
                    if not download.resource:
                        raise ValueError("rdf_download_is_not_resource")
                    if download.text != str(candidate.distribution_url):
                        continue
                    if self.literal(key, tag(DCT, "title")) != candidate.title:
                        raise ValueError("metadata_title_mismatch")
                    if publisher and publisher != candidate.publisher:
                        raise ValueError("metadata_publisher_mismatch")
                    matches.append(
                        self.one(distribution.text, tag(DCT, "license"))
                        if self.values(distribution.text, tag(DCT, "license"))
                        else license_id
                    )
        licenses = set(matches)
        if (
            len(licenses) != 1
            or not next(iter(licenses))
            or next(iter(licenses)) != ext.get("acquisition.declared_license")
        ):
            raise ValueError("license_or_distribution_not_supported_by_metadata")
        return next(iter(licenses))
