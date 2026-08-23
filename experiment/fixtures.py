"""Eight frozen Core mutation fixtures (RFC).

Constraints enforced at build time:
- fixtures are built only from corpus records whose raw source explicitly
  supports PID, title and license (source-supported check);
- the pre-mutation full-transform graph must be Core-conformant;
- each fixture removes exactly one predicate and must trigger exactly the
  registered (sh:sourceShape, sh:sourceConstraintComponent) pair.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

from rdflib import Namespace, URIRef

from .bootstrap import PROJECT_ROOT, load_corpus
from .model import MutationReceipt
from .shapes import (
    COMMON_FORMS, MutationFixture, ShapeFreezeError, constraint_registry,
    load_shapes, run_mutation_fixture, validate,
)
from .transforms import TRANSFORMS

DCT = Namespace("http://purl.org/dc/terms/")
DCAT = Namespace("http://www.w3.org/ns/dcat#")
RI_SHC = "https://w3id.org/riap/shapes/core#"
MIN_COUNT = "http://www.w3.org/ns/shacl#MinCountConstraintComponent"

# Frozen by the researcher (2026-08-23) for the T1 run: eight pre-conformant,
# source-supported graphs (4 Zenodo + 4 DataCite) used both as the assertion
# universe records and as the Core mutation base graphs.
MUTATION_OBJECT_IDS = (
    "obj-z02", "obj-z04", "obj-z05", "obj-z06",
    "obj-d01", "obj-d02", "obj-d03", "obj-d04",
)

# Acceptance set: exact shape IRIs fixed by the experiment plan.
# role -> (predicate, shape IRI)
ACCEPTANCE_SHAPES = (
    ("identifier", DCT.identifier, f"{RI_SHC}DatasetIdentifierPS"),
    ("title", DCT.title, f"{RI_SHC}DatasetTitlePS"),
    ("license", DCT.license, f"{RI_SHC}DatasetLicensePS"),
)

# fixture_id, object_id, node ("dataset"|"distribution"), predicate, shape:
# 8 frozen graphs x 3 acceptance shapes = 24 Core value-deletion mutations.
FIXTURE_SPECS = tuple(
    (f"fx-core-{role}-{object_id}", object_id, "dataset", predicate, shape)
    for object_id in MUTATION_OBJECT_IDS
    for role, predicate, shape in ACCEPTANCE_SHAPES
)


def _assert_source_supported(raw: dict, object_id: str) -> None:
    """The raw record must explicitly carry PID, title and license.

    Supports both source structures present in the frozen corpus:
    Zenodo (metadata.{title,license,doi}) and DataCite
    (attributes.{doi,titles,rightsList}).
    """
    if "attributes" in raw:  # DataCite
        attrs = raw.get("attributes") or {}
        pid = attrs.get("doi") or raw.get("id")
        titles = attrs.get("titles") or []
        title = titles[0].get("title") if titles else None
        license_ = next(
            (r.get("rightsUri") or r.get("rightsIdentifier")
             for r in (attrs.get("rightsList") or [])
             if r.get("rightsUri") or r.get("rightsIdentifier")), None)
    else:  # Zenodo
        meta = raw.get("metadata") or {}
        pid = raw.get("doi") or meta.get("doi")
        title = meta.get("title")
        license_ = (meta.get("license") or {}).get("id") if \
            isinstance(meta.get("license"), dict) else meta.get("license")
    missing = [n for n, v in
               (("PID", pid), ("title", title), ("license", license_))
               if not v]
    if missing:
        raise ShapeFreezeError(
            f"{object_id}: source does not support {missing}; "
            "fixture may not be built from this record")


def build_core_fixtures(corpus_path: Path = None) -> List[MutationFixture]:
    corpus = load_corpus(corpus_path) if corpus_path else load_corpus()
    by_id = {o["object_id"]: o for o in corpus["objects"]}
    shapes = load_shapes(COMMON_FORMS)

    fixtures: List[MutationFixture] = []
    for fixture_id, object_id, node, predicate, shape_iri in FIXTURE_SPECS:
        obj = by_id[object_id]
        raw = json.loads((PROJECT_ROOT / obj["path"]).read_text("utf-8"))
        _assert_source_supported(raw, object_id)

        content = TRANSFORMS["full"](raw, object_id, obj["source"])
        pre = validate(content.graph, shapes)
        if not pre.conforms_core:
            raise ShapeFreezeError(
                f"{fixture_id}: base graph is not pre-conformant")

        dataset = URIRef(f"https://w3id.org/riap/exp/object/{object_id}")
        if node == "dataset":
            subject = dataset
        else:
            dist = content.graph.value(dataset, DCAT.distribution)
            if dist is None:
                raise ShapeFreezeError(
                    f"{fixture_id}: object has no distribution node")
            subject = dist

        fixtures.append(MutationFixture(
            fixture_id=fixture_id,
            base_graph=content.graph,
            remove_predicate=predicate,
            target_subject=subject,
            expected_shape=shape_iri,
            expected_component=MIN_COUNT,
        ))
    return fixtures


def run_all_fixtures() -> List[MutationReceipt]:
    shapes = load_shapes(COMMON_FORMS)
    registry = constraint_registry(shapes)
    receipts = []
    for fx in build_core_fixtures():
        d = run_mutation_fixture(fx, shapes, registry)
        receipts.append(MutationReceipt(**d))
    return receipts
