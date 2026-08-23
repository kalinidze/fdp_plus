"""Data model for the short-scope experiment.

Key separations required by the RFC:

- ``ContentGraph`` holds only statements about the resource, each backed
  by an assertion with provenance ``source``, ``normalization`` or ``rule``.
- ``FDPEnvelope`` holds the CatalogRecord, navigation and service fields,
  never semantic facts about the resource.
- ``technical-default`` values are allowed only in the closed journal
  (``data/private/``); packaging rejects them and never substitutes
  license, date, format, theme or access rights.
- ``RawRecord`` is stored separately and never exported.
"""

from __future__ import annotations

import dataclasses
import enum
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from rdflib import Graph

from .canon import jcs_bytes, json_sha256, rdf_sha256


class Provenance(str, enum.Enum):
    SOURCE = "source"
    NORMALIZATION = "normalization"
    RULE = "rule"
    # Allowed ONLY in the closed journal, never in ContentGraph/export.
    TECHNICAL_DEFAULT = "technical-default"


EXPORTABLE_PROVENANCE = {
    Provenance.SOURCE,
    Provenance.NORMALIZATION,
    Provenance.RULE,
}


class ForbiddenDefaultError(ValueError):
    """Raised when a technical-default tries to enter exportable content."""


@dataclass(frozen=True)
class Assertion:
    """One atomic, checkable statement about a resource."""

    object_id: str          # stable corpus object id (pseudonym-safe)
    role: str               # declared role, e.g. "title", "license"
    subject: str            # IRI of the resource node
    predicate: str          # IRI of the property
    value: str              # lexical form or IRI
    value_kind: str         # "iri" | "literal"
    provenance: Provenance
    rule_id: Optional[str] = None       # required when provenance == RULE
    source_pointer: Optional[str] = None  # JSON pointer into the raw record

    def __post_init__(self):
        if self.provenance == Provenance.RULE and not self.rule_id:
            raise ValueError("rule-provenance assertion requires rule_id")
        if self.provenance == Provenance.SOURCE and not self.source_pointer:
            raise ValueError("source-provenance assertion requires source_pointer")

    def key(self) -> str:
        """Stable identity for universe/ledger matching."""
        return json_sha256(
            {
                "object_id": self.object_id,
                "role": self.role,
                "subject": self.subject,
                "predicate": self.predicate,
                "value": self.value,
                "value_kind": self.value_kind,
            }
        )

    def to_json(self) -> dict:
        d = dataclasses.asdict(self)
        d["provenance"] = self.provenance.value
        d["assertion_key"] = self.key()
        return d


class ContentGraph:
    """Resource statements only; every triple is backed by an assertion."""

    def __init__(self, object_id: str):
        self.object_id = object_id
        self.graph = Graph()
        self.assertions: List[Assertion] = []

    def add(self, assertion: Assertion, triple) -> None:
        if assertion.provenance not in EXPORTABLE_PROVENANCE:
            raise ForbiddenDefaultError(
                f"provenance {assertion.provenance.value!r} is not exportable "
                f"(object {assertion.object_id}, role {assertion.role})"
            )
        self.assertions.append(assertion)
        self.graph.add(triple)

    def add_structural(self, triple) -> None:
        """Structural RDF (types, nested node wiring) that carries no
        standalone checkable claim; not listed in the ledger."""
        self.graph.add(triple)

    def sha256(self) -> str:
        return rdf_sha256(self.graph)


class FDPEnvelope:
    """CatalogRecord, navigation and service fields; no semantic facts."""

    def __init__(self, object_id: str):
        self.object_id = object_id
        self.graph = Graph()

    def sha256(self) -> str:
        return rdf_sha256(self.graph)


@dataclass
class SourcePassport:
    """Provenance of one raw input record."""

    object_id: str
    source: str                      # "zenodo" | "datacite"
    acquisition_mode: str            # e.g. "legacy-repository-snapshot"
    retrieved_at: str                # ISO timestamp or literal "unknown"
    repo_commit: str                 # commit that pinned the snapshot
    blob_sha256: str                 # sha256 of raw bytes
    source_path: str                 # repo-relative path of the raw record

    def to_json(self) -> dict:
        return dataclasses.asdict(self)


@dataclass
class StageStatus:
    stage: str                       # transform|validate|package|publish|resolve|republish
    status: str                      # "ok" | "error" | "skipped"
    error_code: Optional[str] = None

    def to_json(self) -> dict:
        return dataclasses.asdict(self)


@dataclass
class RunManifest:
    """Reproducibility manifest for one run."""

    run_alias: str                   # pseudonymous run alias (no wall time)
    config: str                      # "baseline" | "full"
    commit: str
    bundle_digest: str
    lockfile_sha256: str
    image_digest: Optional[str]      # container digest or None for bare venv
    profile_versions: Dict[str, str] # profiles/*.ttl -> sha256
    forms_versions: Dict[str, str]   # shapes in the frozen common set -> sha256
    stage_statuses: List[StageStatus] = field(default_factory=list)
    exit_code: int = 0
    input_sha256: Dict[str, str] = field(default_factory=dict)
    output_sha256: Dict[str, str] = field(default_factory=dict)
    replay_digest: Optional[str] = None

    def to_json(self) -> dict:
        d = dataclasses.asdict(self)
        d["stage_statuses"] = [s.to_json() for s in self.stage_statuses]
        return d

    def canonical_bytes(self) -> bytes:
        return jcs_bytes(self.to_json())


@dataclass
class ErrorReceipt:
    run_alias: str
    object_id: Optional[str]
    stage: str
    error_code: str
    detail_hash: Optional[str] = None   # hash of closed detail, never raw text

    def to_json(self) -> dict:
        return dataclasses.asdict(self)


@dataclass
class MutationReceipt:
    """Receipt for one SHACL mutation fixture check."""

    fixture_id: str
    shape_iri: str
    constraint_id: str
    source_shape: str                # observed sh:sourceShape
    source_constraint_component: str # observed sh:sourceConstraintComponent
    expected_pair_matched: bool
    pre_mutation_conformant: bool

    def to_json(self) -> dict:
        return dataclasses.asdict(self)


@dataclass
class FDPReceipt:
    """Receipt for one publish/resolve/republish cycle."""

    object_id: str
    namespace: str
    publication_key: str
    record_iri: str
    content_sha256: str
    envelope_sha256: str
    republish_identical: bool        # same IRI/hash, no new resource
    resource_count_before: int
    resource_count_after: int
    revision_id: Optional[str] = None

    def to_json(self) -> dict:
        return dataclasses.asdict(self)


@dataclass
class RecordRevision:
    record_iri: str                  # object URI, never changes
    revision_id: str
    publication_key: str
    content_sha256: str

    def to_json(self) -> dict:
        return dataclasses.asdict(self)


def publication_key(record_uri: str, profile: str, profile_version: str,
                    content: ContentGraph) -> str:
    """SHA-256 over (record URI, profile/version, canonical ContentGraph)."""
    return json_sha256(
        {
            "record_uri": record_uri,
            "profile": profile,
            "profile_version": profile_version,
            "content_graph_sha256": content.sha256(),
        }
    )
