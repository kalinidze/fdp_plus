"""Full (F): baseline carry-over + RI-AP/RICo typing + addressable
deterministic enrichment. Every enrichment assertion carries a rule_id
and provenance ``rule``. The diagnostic RI-AP/RICo branch never affects
the B/F comparison, publication or the pass criterion.
"""

from __future__ import annotations

from rdflib import URIRef
from rdflib.namespace import DCTERMS

from ..model import ContentGraph
from .base import Builder, get, record_uri
from .baseline import transform_baseline

DIST0 = "/distribution/0"


def _text_corpus(doc: dict, source: str) -> str:
    parts = []
    if source == "zenodo":
        parts.append(str(get(doc, "/metadata/title") or ""))
        parts.append(str(get(doc, "/metadata/description") or ""))
        for kw in get(doc, "/metadata/keywords") or []:
            parts.append(str(kw))
    else:
        parts.append(str(get(doc, "/attributes/titles/0/title") or ""))
        parts.append(str(get(doc, "/attributes/descriptions/0/description")
                         or ""))
        for s in get(doc, "/attributes/subjects") or []:
            if isinstance(s, dict):
                parts.append(str(s.get("subject") or ""))
    return " ".join(parts)


def transform_full(doc: dict, object_id: str, source: str) -> ContentGraph:
    cg = transform_baseline(doc, object_id, source)

    # Re-wrap into a Builder bound to the same ContentGraph.
    b = Builder.__new__(Builder)
    b.object_id = object_id
    b.cg = cg
    b.ds = URIRef(record_uri(object_id))

    # RICo typing: structural, diagnostic branch only.
    b.rico_typing()

    # rule-theme-kw-v1: deterministic theme classification.
    b.theme_from_keywords(_text_corpus(doc, source))

    # rule-format-ext-v1: zenodo file extension -> EU File Type.
    if source == "zenodo":
        dist = URIRef(record_uri(object_id) + DIST0)
        has_dist = (b.ds, None, dist) in cg.graph
        has_format = (dist, DCTERMS["format"], None) in cg.graph
        fname = get(doc, "/files/0/key")
        if has_dist and not has_format and isinstance(fname, str):
            b.format_from_extension(dist, fname, "/files/0/key")

    return cg
