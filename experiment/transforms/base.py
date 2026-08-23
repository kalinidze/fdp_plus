"""Shared extraction machinery for the symmetric B/F transforms.

Both configurations run the SAME code path; ``full`` only adds RI-AP/RICo
typing and addressable deterministic enrichment rules on top of the
baseline carry-over. No value is ever substituted: an absent or unmapped
source value yields no assertion (and later a validation failure, which
is the measured outcome, not an error of the harness).
"""

from __future__ import annotations

from typing import List, Optional, Tuple

from rdflib import Literal, Namespace, URIRef
from rdflib.namespace import DCTERMS, RDF, XSD, FOAF

from ..model import Assertion, ContentGraph, Provenance
from . import maps

DCAT = Namespace("http://www.w3.org/ns/dcat#")
RICO = Namespace("https://w3id.org/riap/ontology/rico/")

OBJECT_BASE = "https://w3id.org/riap/exp/object/"


class TransformError(Exception):
    """Intention-to-process: raised errors become error receipts + FN."""


def record_uri(object_id: str) -> str:
    return OBJECT_BASE + object_id


def get(doc: dict, pointer: str):
    """Minimal JSON-pointer getter; returns None when absent."""
    cur = doc
    for part in pointer.strip("/").split("/"):
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(cur, dict):
            if part not in cur:
                return None
            cur = cur[part]
        else:
            return None
    return cur


class Builder:
    """Accumulates assertions + triples into a ContentGraph."""

    def __init__(self, object_id: str):
        self.object_id = object_id
        self.cg = ContentGraph(object_id)
        self.ds = URIRef(record_uri(object_id))
        self.cg.add_structural((self.ds, RDF.type, DCAT.Dataset))

    def emit(self, role: str, predicate, value, value_kind: str,
             provenance: Provenance, pointer: Optional[str] = None,
             rule_id: Optional[str] = None, subject=None,
             obj_node=None, lang: Optional[str] = None,
             datatype=None) -> None:
        subj = subject if subject is not None else self.ds
        if value_kind == "iri":
            node = URIRef(value) if obj_node is None else obj_node
        else:
            node = Literal(value, lang=lang, datatype=datatype)
        assertion = Assertion(
            object_id=self.object_id, role=role, subject=str(subj),
            predicate=str(predicate), value=str(value), value_kind=value_kind,
            provenance=provenance, rule_id=rule_id, source_pointer=pointer,
        )
        self.cg.add(assertion, (subj, predicate, node))

    # -- shared emitters -------------------------------------------------

    def title(self, value: str, pointer: str):
        self.emit("title", DCTERMS.title, value, "literal",
                  Provenance.SOURCE, pointer, lang="en")

    def description(self, value: str, pointer: str):
        self.emit("description", DCTERMS.description, value, "literal",
                  Provenance.SOURCE, pointer, lang="en")

    def identifier(self, value: str, pointer: str):
        self.emit("identifier", DCTERMS.identifier, value, "literal",
                  Provenance.SOURCE, pointer)

    def creator(self, idx: int, name: str, pointer: str):
        agent = URIRef(f"{record_uri(self.object_id)}/agent/{idx}")
        self.cg.add_structural((agent, RDF.type, FOAF.Agent))
        self.emit("creator", DCTERMS.creator, str(agent), "iri",
                  Provenance.SOURCE, pointer, obj_node=agent)
        self.emit("creator-name", FOAF.name, name, "literal",
                  Provenance.SOURCE, pointer, subject=agent,
                  datatype=XSD.string)

    def issued(self, value: str, pointer: str, datatype):
        self.emit("issued", DCTERMS.issued, value, "literal",
                  Provenance.NORMALIZATION, pointer, datatype=datatype)

    def license(self, iri: str, pointer: str, provenance: Provenance):
        self.emit("license", DCTERMS.license, iri, "iri", provenance, pointer)

    def access_rights(self, iri: str, pointer: str):
        self.emit("access-rights", DCTERMS.accessRights, iri, "iri",
                  Provenance.NORMALIZATION, pointer)

    def language(self, iri: str, pointer: str):
        self.emit("language", DCTERMS.language, iri, "iri",
                  Provenance.NORMALIZATION, pointer)

    def keyword(self, value: str, pointer: str):
        self.emit("keyword", DCAT.keyword, value, "literal",
                  Provenance.SOURCE, pointer, lang="en")

    def distribution_node(self) -> URIRef:
        dist = URIRef(f"{record_uri(self.object_id)}/distribution/0")
        self.cg.add_structural((dist, RDF.type, DCAT.Distribution))
        self.cg.add_structural((self.ds, DCAT.distribution, dist))
        return dist

    def access_url(self, dist: URIRef, url: str, pointer: str):
        self.emit("distribution-accessurl", DCAT.accessURL, url, "iri",
                  Provenance.SOURCE, pointer, subject=dist)

    def dist_format(self, dist: URIRef, iri: str, pointer: str,
                    provenance: Provenance, rule_id: Optional[str] = None):
        self.emit("distribution-format", DCTERMS["format"], iri, "iri",
                  provenance, pointer, rule_id=rule_id, subject=dist)

    # -- full-only enrichment (rules) -------------------------------------

    def rico_typing(self):
        """RICo typing is structural/diagnostic; not a ledger assertion."""
        self.cg.add_structural((self.ds, RDF.type, RICO.ResearchAsset))

    def theme_from_keywords(self, text: str):
        text_l = text.lower()
        for code in sorted(maps.THEME_KEYWORDS):
            if any(kw in text_l for kw in maps.THEME_KEYWORDS[code]):
                self.emit("theme", DCAT.theme, maps.THEME + code, "iri",
                          Provenance.RULE, rule_id="rule-theme-kw-v1")
                return  # deterministic: first matching code in sorted order

    def format_from_extension(self, dist: URIRef, filename: str,
                              pointer: str):
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        iri = maps.FORMAT_MAP.get(ext)
        if iri:
            self.dist_format(dist, iri, pointer, Provenance.RULE,
                             rule_id="rule-format-ext-v1")


def creators_list(doc, base_pointer: str) -> List[Tuple[int, str, str]]:
    out = []
    creators = get(doc, base_pointer) or []
    for i, c in enumerate(creators):
        name = c.get("name") if isinstance(c, dict) else None
        if name:
            out.append((i, name, f"{base_pointer}/{i}/name"))
    return out
