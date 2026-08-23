"""Canonicalization and hashing primitives.

- JSON is canonicalized with JCS (RFC 8785) via the ``rfc8785`` package.
- RDF is canonicalized to URDNA2015 canonical N-Quads (UTF-8, LF) via pyld.
- SHA-256 digests are computed over canonical bytes only.
- ``replay_digest`` folds a set of named canonical artifacts into one
  digest, sorted by name, independent of wall time and run id.
"""

from __future__ import annotations

import hashlib
from typing import Dict, Iterable, Mapping, Union

import rfc8785
from pyld import jsonld
from rdflib import Graph

JsonValue = Union[None, bool, int, float, str, list, dict]


def jcs_bytes(value: JsonValue) -> bytes:
    """RFC 8785 canonical JSON bytes."""
    return rfc8785.dumps(value)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def json_sha256(value: JsonValue) -> str:
    """SHA-256 over JCS canonical bytes."""
    return sha256_hex(jcs_bytes(value))


def urdna2015_nquads(graph: Graph) -> str:
    """URDNA2015 canonical N-Quads (UTF-8 text, LF line endings).

    An empty graph canonicalizes to the empty string.
    """
    # N-Triples 1.1 (UTF-8) is a valid subset of N-Quads for the default graph.
    nquads = graph.serialize(format="nt11")
    if not nquads.strip():
        return ""
    normalized = jsonld.normalize(
        nquads,
        {
            "algorithm": "URDNA2015",
            "inputFormat": "application/n-quads",
            "format": "application/n-quads",
        },
    )
    # pyld returns LF-separated sorted canonical quads already.
    return normalized


def rdf_canonical_bytes(graph: Graph) -> bytes:
    return urdna2015_nquads(graph).encode("utf-8")


def rdf_sha256(graph: Graph) -> str:
    return sha256_hex(rdf_canonical_bytes(graph))


def file_sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def replay_digest(named_digests: Mapping[str, str]) -> str:
    """Fold named artifact digests into a single replay digest.

    Input: mapping of stable artifact name -> sha256 hex digest.
    Names are sorted; wall time and run identifiers must not appear
    in either names or digests. The result is deterministic for
    identical canonical artifact content.
    """
    h = hashlib.sha256()
    for name in sorted(named_digests):
        h.update(name.encode("utf-8"))
        h.update(b"\x00")
        h.update(named_digests[name].encode("ascii"))
        h.update(b"\n")
    return h.hexdigest()


def merge_digests(parts: Iterable[bytes]) -> str:
    """SHA-256 over concatenation of already-canonical byte parts."""
    h = hashlib.sha256()
    for part in parts:
        h.update(part)
    return h.hexdigest()
