"""Package stage: build the FDPEnvelope and final publication package.

The envelope carries the CatalogRecord, navigation and service fields —
never semantic facts about the resource. Semantic facts live only in the
ContentGraph.
"""

from __future__ import annotations

from rdflib import Literal, Namespace, URIRef
from rdflib.namespace import RDF, FOAF, DCTERMS

from .model import ContentGraph, FDPEnvelope

DCAT = Namespace("http://www.w3.org/ns/dcat#")

# Predicates that state semantic facts about the resource; forbidden in
# the envelope for the resource node.
SEMANTIC_PREDICATES = {
    DCTERMS.title, DCTERMS.description, DCTERMS.license, DCTERMS.issued,
    DCTERMS.creator, DCTERMS.identifier, DCTERMS.language,
    DCTERMS.accessRights, DCAT.theme, DCAT.keyword,
}


class EnvelopeViolation(ValueError):
    pass


def build_envelope(object_id: str, record_uri: str, ns: str,
                   content_sha256: str) -> FDPEnvelope:
    env = FDPEnvelope(object_id)
    rec = URIRef(f"{record_uri}/catalog-record")
    ds = URIRef(record_uri)
    env.graph.add((rec, RDF.type, DCAT.CatalogRecord))
    env.graph.add((rec, FOAF.primaryTopic, ds))
    # Service fields only: namespace marker and content hash for navigation.
    env.graph.add((rec, DCTERMS.identifier, Literal(f"{ns}:{object_id}")))
    env.graph.add((rec, URIRef("https://w3id.org/riap/exp/vocab/contentHash"),
                   Literal(content_sha256)))
    return env


def assert_envelope_clean(env: FDPEnvelope, record_uri: str) -> None:
    """The envelope must not assert semantic facts about the resource."""
    ds = URIRef(record_uri)
    for s, p, o in env.graph:
        if s == ds:
            raise EnvelopeViolation(
                f"envelope asserts about the resource itself: {p}"
            )
        if p in SEMANTIC_PREDICATES and p != DCTERMS.identifier:
            raise EnvelopeViolation(f"semantic predicate in envelope: {p}")


def package(object_id: str, record_uri: str, ns: str,
            content: ContentGraph) -> FDPEnvelope:
    env = build_envelope(object_id, record_uri, ns, content.sha256())
    assert_envelope_clean(env, record_uri)
    return env
