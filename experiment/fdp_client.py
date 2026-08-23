"""FDP publication contract with pluggable backends.

Contract (RFC):
- Publication key = SHA-256 over (record URI, profile/version, canonical
  ContentGraph).
- Republishing an identical package creates no resource, does not change
  the namespace resource count and returns the same IRI/hash.
- A changed key creates a new ``RecordRevision`` without changing the
  object URI.
- ``publish`` rejects a package containing a technical default and never
  substitutes license, date, format, theme or access rights.

Backends:
- ``LocalFDPBackend`` — deterministic in-process store used by tests,
  the feasibility gate and offline replay.
- ``HTTPFDPBackend`` — thin adapter for a real FAIR Data Point deployment
  (paths and auth as in scripts/publish.py); used only in online mode.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Protocol

from .canon import rdf_sha256
from .logging_allow import DEFAULT_MARKER
from .model import (
    ContentGraph, FDPEnvelope, FDPReceipt, ForbiddenDefaultError,
    RecordRevision, publication_key,
)

FORBIDDEN_SUBSTITUTION_NOTE = (
    "publish never substitutes license, issued date, format, theme or "
    "access rights; absent values stay absent"
)


@dataclass
class StoredRecord:
    record_iri: str
    object_id: str
    publication_key: str
    content_sha256: str
    envelope_sha256: str
    content_nquads: str
    revisions: List[RecordRevision] = field(default_factory=list)


class FDPBackend(Protocol):
    def ensure_namespace(self, ns: str) -> None: ...
    def get(self, ns: str, record_iri: str) -> Optional[StoredRecord]: ...
    def put(self, ns: str, record: StoredRecord) -> None: ...
    def count(self, ns: str) -> int: ...


class LocalFDPBackend:
    """Deterministic in-process FDP namespace store."""

    def __init__(self):
        self._ns: Dict[str, Dict[str, StoredRecord]] = {}

    def ensure_namespace(self, ns: str) -> None:
        self._ns.setdefault(ns, {})

    def namespaces(self):
        return sorted(self._ns)

    def get(self, ns: str, record_iri: str) -> Optional[StoredRecord]:
        return self._ns.get(ns, {}).get(record_iri)

    def put(self, ns: str, record: StoredRecord) -> None:
        self._ns.setdefault(ns, {})[record.record_iri] = record

    def count(self, ns: str) -> int:
        return len(self._ns.get(ns, {}))


class FDPClient:
    """Implements the publication contract on top of any backend."""

    def __init__(self, backend: FDPBackend, ns_base: str = "https://w3id.org/riap/exp/ns"):
        self.backend = backend
        self.ns_base = ns_base.rstrip("/")

    def record_iri(self, ns: str, object_id: str) -> str:
        return f"{self.ns_base}/{ns}/record/{object_id}"

    @staticmethod
    def _reject_defaults(content: ContentGraph, envelope: FDPEnvelope) -> None:
        content_text = content.graph.serialize(format="nt11")
        envelope_text = envelope.graph.serialize(format="nt11")
        if DEFAULT_MARKER in content_text or DEFAULT_MARKER in envelope_text:
            raise ForbiddenDefaultError(
                f"package contains '{DEFAULT_MARKER}'; {FORBIDDEN_SUBSTITUTION_NOTE}"
            )

    def publish(self, ns: str, object_id: str, record_uri: str,
                profile: str, profile_version: str,
                content: ContentGraph, envelope: FDPEnvelope) -> FDPReceipt:
        self._reject_defaults(content, envelope)
        self.backend.ensure_namespace(ns)

        key = publication_key(record_uri, profile, profile_version, content)
        iri = self.record_iri(ns, object_id)
        content_sha = content.sha256()
        envelope_sha = envelope.sha256()
        before = self.backend.count(ns)
        existing = self.backend.get(ns, iri)

        if existing is None:
            record = StoredRecord(
                record_iri=iri, object_id=object_id, publication_key=key,
                content_sha256=content_sha, envelope_sha256=envelope_sha,
                content_nquads=content.graph.serialize(format="nt11"),
            )
            self.backend.put(ns, record)
            return FDPReceipt(
                object_id=object_id, namespace=ns, publication_key=key,
                record_iri=iri, content_sha256=content_sha,
                envelope_sha256=envelope_sha, republish_identical=False,
                resource_count_before=before,
                resource_count_after=self.backend.count(ns),
            )

        if existing.publication_key == key:
            # Idempotent republish: same IRI/hash, no new resource.
            return FDPReceipt(
                object_id=object_id, namespace=ns, publication_key=key,
                record_iri=existing.record_iri,
                content_sha256=existing.content_sha256,
                envelope_sha256=existing.envelope_sha256,
                republish_identical=True,
                resource_count_before=before,
                resource_count_after=self.backend.count(ns),
            )

        # Changed key: new revision, object URI unchanged.
        revision = RecordRevision(
            record_iri=existing.record_iri,
            revision_id=f"rev-{len(existing.revisions) + 2}",
            publication_key=key,
            content_sha256=content_sha,
        )
        existing.revisions.append(revision)
        existing.publication_key = key
        existing.content_sha256 = content_sha
        existing.envelope_sha256 = envelope_sha
        existing.content_nquads = content.graph.serialize(format="nt11")
        self.backend.put(ns, existing)
        return FDPReceipt(
            object_id=object_id, namespace=ns, publication_key=key,
            record_iri=existing.record_iri, content_sha256=content_sha,
            envelope_sha256=envelope_sha, republish_identical=False,
            resource_count_before=before,
            resource_count_after=self.backend.count(ns),
            revision_id=revision.revision_id,
        )

    def resolve(self, ns: str, object_id: str) -> StoredRecord:
        rec = self.backend.get(ns, self.record_iri(ns, object_id))
        if rec is None:
            raise KeyError(f"record {object_id} not found in namespace {ns}")
        return rec


class HTTPFDPBackend:
    """Adapter for a real FAIR Data Point (online mode only).

    Not used in measured offline runs; kept minimal on purpose. The
    contract logic stays in FDPClient; this backend maps records onto
    FDP REST resources (as in scripts/publish.py).
    """

    def __init__(self, base_url: str, email: str, password: str):
        self.base_url = base_url.rstrip("/")
        self.email = email
        self.password = password
        self._token: Optional[str] = None
        self._cache: Dict[str, Dict[str, StoredRecord]] = {}

    def _auth(self):
        import requests
        resp = requests.post(f"{self.base_url}/tokens",
                             json={"email": self.email,
                                   "password": self.password}, timeout=10)
        resp.raise_for_status()
        self._token = resp.json().get("token", "")

    def ensure_namespace(self, ns: str) -> None:
        if self._token is None:
            self._auth()
        self._cache.setdefault(ns, {})

    def get(self, ns: str, record_iri: str) -> Optional[StoredRecord]:
        return self._cache.get(ns, {}).get(record_iri)

    def put(self, ns: str, record: StoredRecord) -> None:
        import requests
        headers = {"Content-Type": "text/turtle",
                   "Authorization": f"Bearer {self._token}"}
        resp = requests.post(f"{self.base_url}/dataset",
                             data=record.content_nquads.encode("utf-8"),
                             headers=headers, timeout=30)
        resp.raise_for_status()
        self._cache.setdefault(ns, {})[record.record_iri] = record

    def count(self, ns: str) -> int:
        return len(self._cache.get(ns, {}))
