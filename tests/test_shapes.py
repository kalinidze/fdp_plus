import sys
from pathlib import Path

import pytest
from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import DCTERMS, RDF, XSD

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiment.shapes import (
    CORE_NAMED_PATH, COMMON_FORMS, MutationFixture, ShapeFreezeError,
    assert_no_anonymous_property_shapes, constraint_registry, load_shapes,
    run_mutation_fixture, validate,
)

DCAT = Namespace("http://www.w3.org/ns/dcat#")
SH = Namespace("http://www.w3.org/ns/shacl#")

DS = URIRef("https://example.org/ds/1")
DIST = URIRef("https://example.org/ds/1/dist/1")


@pytest.fixture(scope="module")
def core_shapes():
    return load_shapes([CORE_NAMED_PATH])


def conformant_dataset() -> Graph:
    g = Graph()
    g.add((DS, RDF.type, DCAT.Dataset))
    g.add((DS, DCTERMS.title, Literal("Test dataset", lang="en")))
    g.add((DS, DCTERMS.description, Literal("Description", lang="en")))
    g.add((DS, DCTERMS.identifier, Literal("10.5281/zenodo.1")))
    g.add((DS, DCTERMS.creator, URIRef("https://example.org/agent/1")))
    g.add((DS, DCTERMS.issued, Literal("2024-01-01", datatype=XSD.date)))
    g.add((DS, DCTERMS.license,
           URIRef("https://spdx.org/licenses/CC-BY-4.0")))
    g.add((DS, DCAT.distribution, DIST))
    g.add((DIST, RDF.type, DCAT.Distribution))
    g.add((DIST, DCAT.accessURL, URIRef("https://example.org/file")))
    g.add((DIST, DCTERMS["format"],
           URIRef("http://publications.europa.eu/resource/authority/file-type/CSV")))
    return g


def test_no_anonymous_property_shapes(core_shapes):
    assert_no_anonymous_property_shapes(core_shapes)


def test_legacy_core_would_fail_freeze():
    legacy = load_shapes([Path(CORE_NAMED_PATH).parents[1] / "ri-ap-core.shacl.ttl"])
    with pytest.raises(ShapeFreezeError):
        assert_no_anonymous_property_shapes(legacy)


def test_registry_complete_and_unique(core_shapes):
    reg = constraint_registry(core_shapes)
    assert len(reg) == 20  # 5 catalog + 2 record + 7 dataset + 2 dist + 3 svc + 1 agent
    assert all(cid.startswith("core-") for cid in reg)


def test_conformant_graph_passes(core_shapes):
    out = validate(conformant_dataset(), core_shapes)
    assert out.conforms_core, [r.__dict__ for r in out.results]


def test_missing_license_yields_exact_pair(core_shapes):
    g = conformant_dataset()
    g.remove((DS, DCTERMS.license, None))
    out = validate(g, core_shapes)
    assert not out.conforms_core
    assert ("https://w3id.org/riap/shapes/core#DatasetLicensePS",
            str(SH.MinCountConstraintComponent)) in out.pairs()


def test_mutation_fixture_receipt(core_shapes):
    reg = constraint_registry(core_shapes)
    fx = MutationFixture(
        fixture_id="fx-dataset-license",
        base_graph=conformant_dataset(),
        remove_predicate=DCTERMS.license,
        target_subject=DS,
        expected_shape="https://w3id.org/riap/shapes/core#DatasetLicensePS",
        expected_component=str(SH.MinCountConstraintComponent),
    )
    receipt = run_mutation_fixture(fx, core_shapes, reg)
    assert receipt["expected_pair_matched"] is True
    assert receipt["pre_mutation_conformant"] is True
    assert receipt["constraint_id"] == "core-dataset-license-v2"


def test_common_forms_parse():
    g = load_shapes(COMMON_FORMS)
    assert len(g) > 0


def test_fdp_named_forms_fully_named_and_registered():
    from experiment.shapes import (
        COMMON_FORMS, FDP_NAMED_PATH, assert_no_anonymous_property_shapes,
        constraint_registry, load_shapes,
    )
    fdp = load_shapes([FDP_NAMED_PATH])
    assert_no_anonymous_property_shapes(fdp)
    # the whole frozen common set is named and ids are globally unique
    common = load_shapes(COMMON_FORMS)
    assert_no_anonymous_property_shapes(common)
    reg = constraint_registry(common)
    assert len(reg) >= 20 + 19
    assert all(cid.startswith(("core-", "fdp-")) for cid in reg)
