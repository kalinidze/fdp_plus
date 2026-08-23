"""Named Core SHACL shapes: registry, validation, mutation receipts.

The experiment uses shapes/experiment/core-named.shacl.ttl, where every
property shape has a stable IRI and a ri-shv:constraintId. Anonymous
property shapes are forbidden; ``assert_no_anonymous_property_shapes``
enforces this at freeze time.

The mutation registry verifies the exact pair
``(sh:sourceShape, sh:sourceConstraintComponent)`` — never a violation
counter.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import pyshacl
from rdflib import BNode, Graph, Namespace, URIRef
from rdflib.namespace import RDF

SH = Namespace("http://www.w3.org/ns/shacl#")
RI_SHV = Namespace("https://w3id.org/riap/shapes/vocab/")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CORE_NAMED_PATH = PROJECT_ROOT / "shapes" / "experiment" / "core-named.shacl.ttl"
FDP_NAMED_PATH = PROJECT_ROOT / "shapes" / "experiment" / "fdp-named.shacl.ttl"
FDP_SHAPES_PATH = PROJECT_ROOT / "shapes" / "ri-ap-fdp.shacl.ttl"  # legacy, unused in the frozen set

# Frozen common forms set for B/F comparison (DCAT core + FDP envelope forms).
# Both files contain only named property shapes with constraintIds, so every
# validation result pair is addressable and stable across runs.
# RI-AP/RICo forms run only as the diagnostic branch of `full`.
COMMON_FORMS = (CORE_NAMED_PATH, FDP_NAMED_PATH)
DIAGNOSTIC_FORMS = (
    PROJECT_ROOT / "shapes" / "ri-ap-extended.shacl.ttl",
    PROJECT_ROOT / "shapes" / "community-earth.shacl.ttl",
    PROJECT_ROOT / "shapes" / "community-biomedical.shacl.ttl",
    PROJECT_ROOT / "shapes" / "community-ml.shacl.ttl",
)


class ShapeFreezeError(ValueError):
    pass


def load_shapes(paths) -> Graph:
    g = Graph()
    for p in paths:
        g.parse(str(p), format="turtle")
    return g


def assert_no_anonymous_property_shapes(shapes: Graph) -> None:
    """Every sh:property value must be a named IRI with a constraintId."""
    for node_shape, prop in shapes.subject_objects(SH.property):
        if isinstance(prop, BNode):
            raise ShapeFreezeError(
                f"anonymous property shape under {node_shape}"
            )
        if (prop, RI_SHV.constraintId, None) not in shapes:
            raise ShapeFreezeError(f"{prop} lacks ri-shv:constraintId")


def constraint_registry(shapes: Graph) -> Dict[str, str]:
    """constraintId -> property shape IRI."""
    reg: Dict[str, str] = {}
    for shape, cid in shapes.subject_objects(RI_SHV.constraintId):
        cid_s = str(cid)
        if cid_s in reg:
            raise ShapeFreezeError(f"duplicate constraintId {cid_s}")
        reg[cid_s] = str(shape)
    return reg


@dataclass(frozen=True)
class ViolationPair:
    source_shape: str
    source_constraint_component: str
    focus_node: str
    severity: str
    result_path: str = ""


@dataclass
class ValidationOutcome:
    conforms_core: bool            # no sh:Violation-severity results
    results: List[ViolationPair]

    def pairs(self) -> Set[Tuple[str, str]]:
        return {(r.source_shape, r.source_constraint_component)
                for r in self.results}


def validate(data: Graph, shapes: Graph) -> ValidationOutcome:
    """Run pySHACL and extract exact (sourceShape, sourceConstraintComponent)
    pairs. Stage pass criterion: no results with severity sh:Violation."""
    _, report_graph, _ = pyshacl.validate(
        data_graph=data,
        shacl_graph=shapes,
        inference="none",
        abort_on_first=False,
        allow_warnings=True,
        advanced=False,
    )
    results: List[ViolationPair] = []
    for res in report_graph.subjects(RDF.type, SH.ValidationResult):
        src_shape = report_graph.value(res, SH.sourceShape)
        component = report_graph.value(res, SH.sourceConstraintComponent)
        focus = report_graph.value(res, SH.focusNode)
        severity = report_graph.value(res, SH.resultSeverity)
        path = report_graph.value(res, SH.resultPath)
        # A complex path serializes as a blank node; keep only stable IRIs.
        path_s = str(path) if isinstance(path, URIRef) else ""
        results.append(
            ViolationPair(
                source_shape=str(src_shape),
                source_constraint_component=str(component),
                focus_node=str(focus),
                severity=str(severity),
                result_path=path_s,
            )
        )
    conforms_core = not any(
        r.severity == str(SH.Violation) for r in results
    )
    return ValidationOutcome(conforms_core=conforms_core, results=results)


# --- mutation fixtures -------------------------------------------------------

@dataclass
class MutationFixture:
    """One frozen mutation: a conformant base graph plus a single removal,
    expected to trigger exactly one registered (shape, component) pair."""

    fixture_id: str
    base_graph: Graph
    remove_predicate: URIRef
    target_subject: URIRef
    expected_shape: str
    expected_component: str

    def mutate(self) -> Graph:
        g = Graph()
        for t in self.base_graph:
            g.add(t)
        removed = list(g.triples((self.target_subject, self.remove_predicate, None)))
        if not removed:
            raise ShapeFreezeError(
                f"fixture {self.fixture_id}: nothing to remove for "
                f"{self.remove_predicate}"
            )
        for t in removed:
            g.remove(t)
        return g


def run_mutation_fixture(fixture: MutationFixture, shapes: Graph,
                         registry: Dict[str, str]):
    """Returns a MutationReceipt-shaped dict.

    Preconditions per RFC: the fixture must be Core-conformant before
    mutation; source-supported PID/title/license checks are enforced by
    the fixture builder at freeze time.
    """
    pre = validate(fixture.base_graph, shapes)
    mutated = fixture.mutate()
    post = validate(mutated, shapes)
    expected_pair = (fixture.expected_shape, fixture.expected_component)
    matched = expected_pair in post.pairs()
    if fixture.expected_shape not in registry.values():
        raise ShapeFreezeError(
            f"fixture {fixture.fixture_id}: expected shape not in registry"
        )
    return {
        "fixture_id": fixture.fixture_id,
        "shape_iri": fixture.expected_shape,
        "constraint_id": _cid_for(registry, fixture.expected_shape),
        "source_shape": fixture.expected_shape if matched else _observed(post),
        "source_constraint_component": fixture.expected_component if matched
        else _observed_component(post),
        "expected_pair_matched": matched,
        "pre_mutation_conformant": pre.conforms_core,
    }


def _cid_for(registry: Dict[str, str], shape_iri: str) -> Optional[str]:
    for cid, iri in registry.items():
        if iri == shape_iri:
            return cid
    return None


def _observed(outcome: ValidationOutcome) -> str:
    return ";".join(sorted({r.source_shape for r in outcome.results})) or "none"


def _observed_component(outcome: ValidationOutcome) -> str:
    return ";".join(sorted({r.source_constraint_component
                            for r in outcome.results})) or "none"
