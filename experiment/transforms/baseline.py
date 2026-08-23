"""Baseline (B): carry over only explicitly present values into DCAT 3.

Provenance is ``source`` for direct carry-over and ``normalization`` for
deterministic reshaping of an explicitly present value (date typing,
license id -> SPDX IRI, ISO language -> EU vocabulary). Absent or
unmapped values produce nothing.
"""

from __future__ import annotations

from rdflib.namespace import XSD

from ..model import ContentGraph, Provenance
from . import maps
from .base import Builder, TransformError, creators_list, get

_DATE_RE_FULL = 10  # YYYY-MM-DD


def _issued(b: Builder, value: str, pointer: str):
    v = str(value)
    if len(v) >= _DATE_RE_FULL and v[4] == "-" and v[7] == "-":
        b.issued(v[:10], pointer, XSD.date)
    elif len(v) == 4 and v.isdigit():
        b.issued(v, pointer, XSD.gYear)
    # otherwise: no assertion (never a default)


def transform_zenodo(doc: dict, object_id: str) -> ContentGraph:
    b = Builder(object_id)
    md = doc.get("metadata")
    if not isinstance(md, dict):
        raise TransformError("zenodo record lacks metadata object")

    if get(doc, "/metadata/title"):
        b.title(get(doc, "/metadata/title"), "/metadata/title")
    if get(doc, "/metadata/description"):
        b.description(get(doc, "/metadata/description"),
                      "/metadata/description")
    if doc.get("doi"):
        b.identifier(doc["doi"], "/doi")
    for i, name, ptr in creators_list(doc, "/metadata/creators"):
        b.creator(i, name, ptr)
    if get(doc, "/metadata/publication_date"):
        _issued(b, get(doc, "/metadata/publication_date"),
                "/metadata/publication_date")
    lic = get(doc, "/metadata/license/id")
    if lic and str(lic).lower() in maps.LICENSE_MAP:
        b.license(maps.LICENSE_MAP[str(lic).lower()], "/metadata/license/id",
                  Provenance.NORMALIZATION)
    acc = get(doc, "/metadata/access_right")
    if acc and str(acc).lower() in maps.ACCESS_MAP:
        b.access_rights(maps.ACCESS_MAP[str(acc).lower()],
                        "/metadata/access_right")
    lang = get(doc, "/metadata/language")
    if lang and str(lang).lower() in maps.LANGUAGE_MAP:
        b.language(maps.LANGUAGE_MAP[str(lang).lower()], "/metadata/language")
    for i, kw in enumerate(get(doc, "/metadata/keywords") or []):
        if isinstance(kw, str) and kw.strip():
            b.keyword(kw, f"/metadata/keywords/{i}")

    url = doc.get("doi_url") or get(doc, "/links/self_html")
    if url:
        dist = b.distribution_node()
        b.access_url(dist, url, "/doi_url" if doc.get("doi_url")
                     else "/links/self_html")
    return b.cg


def transform_datacite(doc: dict, object_id: str) -> ContentGraph:
    b = Builder(object_id)
    attrs = get(doc, "/attributes")
    if not isinstance(attrs, dict):
        raise TransformError("datacite record lacks attributes object")

    if get(doc, "/attributes/titles/0/title"):
        b.title(get(doc, "/attributes/titles/0/title"),
                "/attributes/titles/0/title")
    if get(doc, "/attributes/descriptions/0/description"):
        b.description(get(doc, "/attributes/descriptions/0/description"),
                      "/attributes/descriptions/0/description")
    if attrs.get("doi"):
        b.identifier(attrs["doi"], "/attributes/doi")
    for i, name, ptr in creators_list(doc, "/attributes/creators"):
        b.creator(i, name, ptr)

    issued_done = False
    for i, d in enumerate(attrs.get("dates") or []):
        if isinstance(d, dict) and d.get("dateType") == "Issued" and d.get("date"):
            _issued(b, d["date"], f"/attributes/dates/{i}/date")
            issued_done = True
            break
    if not issued_done and attrs.get("publicationYear"):
        _issued(b, str(attrs["publicationYear"]),
                "/attributes/publicationYear")

    lic_done = False
    for i, r in enumerate(attrs.get("rightsList") or []):
        if not isinstance(r, dict):
            continue
        if r.get("rightsUri"):
            uri = str(r["rightsUri"]).replace(
                "http://creativecommons.org", "https://creativecommons.org")
            b.license(uri, f"/attributes/rightsList/{i}/rightsUri",
                      Provenance.SOURCE)
            lic_done = True
            break
        rid = str(r.get("rightsIdentifier") or "").lower()
        if rid in maps.LICENSE_MAP:
            b.license(maps.LICENSE_MAP[rid],
                      f"/attributes/rightsList/{i}/rightsIdentifier",
                      Provenance.NORMALIZATION)
            lic_done = True
            break

    lang = attrs.get("language")
    if lang and str(lang).lower() in maps.LANGUAGE_MAP:
        b.language(maps.LANGUAGE_MAP[str(lang).lower()],
                   "/attributes/language")
    for i, s in enumerate(attrs.get("subjects") or []):
        if isinstance(s, dict) and s.get("subject"):
            b.keyword(s["subject"], f"/attributes/subjects/{i}/subject")

    if attrs.get("url"):
        dist = b.distribution_node()
        b.access_url(dist, attrs["url"], "/attributes/url")
        fmt = None
        fmts = attrs.get("formats") or []
        if fmts and isinstance(fmts[0], str):
            key = fmts[0].split("/")[-1].lower()
            fmt = maps.FORMAT_MAP.get(key)
        if fmt:
            b.dist_format(dist, fmt, "/attributes/formats/0",
                          Provenance.NORMALIZATION)
    return b.cg


def transform_baseline(doc: dict, object_id: str, source: str) -> ContentGraph:
    if source == "zenodo":
        return transform_zenodo(doc, object_id)
    if source == "datacite":
        return transform_datacite(doc, object_id)
    raise TransformError(f"unknown source {source!r}")
