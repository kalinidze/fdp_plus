import sys
from pathlib import Path

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import DCTERMS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiment.canon import (
    jcs_bytes, json_sha256, rdf_sha256, replay_digest, urdna2015_nquads,
)
from experiment.logging_allow import (
    AllowlistLogger, LoggingViolation, scan_export_artifact, scan_log_text,
)
from experiment.model import (
    Assertion, ContentGraph, ForbiddenDefaultError, Provenance,
    RunManifest, StageStatus, publication_key,
)


def _graph(title: str) -> Graph:
    g = Graph()
    g.add((URIRef("https://example.org/ds/1"), DCTERMS.title, Literal(title)))
    return g


# --- canon ---

def test_jcs_is_key_order_independent():
    assert jcs_bytes({"b": 1, "a": [1, 2]}) == jcs_bytes({"a": [1, 2], "b": 1})


def test_urdna2015_stable_across_bnode_labels():
    g1 = Graph()
    g2 = Graph()
    from rdflib import BNode
    b1, b2 = BNode("x1"), BNode("zzz")
    s = URIRef("https://example.org/ds/1")
    g1.add((s, DCTERMS.creator, b1))
    g1.add((b1, DCTERMS.title, Literal("A")))
    g2.add((s, DCTERMS.creator, b2))
    g2.add((b2, DCTERMS.title, Literal("A")))
    assert urdna2015_nquads(g1) == urdna2015_nquads(g2)
    assert rdf_sha256(g1) == rdf_sha256(g2)


def test_replay_digest_order_independent_and_sensitive():
    a = {"x": "0" * 64, "y": "1" * 64}
    b = {"y": "1" * 64, "x": "0" * 64}
    assert replay_digest(a) == replay_digest(b)
    assert replay_digest(a) != replay_digest({"x": "0" * 64, "y": "2" * 64})


# --- model ---

def _assertion(prov=Provenance.SOURCE, **kw):
    base = dict(
        object_id="obj-01", role="title",
        subject="https://example.org/ds/1",
        predicate=str(DCTERMS.title), value="A", value_kind="literal",
        provenance=prov,
        source_pointer="/metadata/title" if prov == Provenance.SOURCE else None,
        rule_id="rule-theme-v1" if prov == Provenance.RULE else None,
    )
    base.update(kw)
    return Assertion(**base)


def test_content_graph_rejects_technical_default():
    cg = ContentGraph("obj-01")
    bad = _assertion(prov=Provenance.TECHNICAL_DEFAULT,
                     source_pointer=None, rule_id=None)
    with pytest.raises(ForbiddenDefaultError):
        cg.add(bad, (URIRef("https://example.org/ds/1"),
                     DCTERMS.title, Literal("A")))


def test_rule_assertion_requires_rule_id():
    with pytest.raises(ValueError):
        _assertion(prov=Provenance.RULE, rule_id=None)


def test_source_assertion_requires_pointer():
    with pytest.raises(ValueError):
        _assertion(prov=Provenance.SOURCE, source_pointer=None)


def test_assertion_key_stable():
    assert _assertion().key() == _assertion().key()


def test_publication_key_depends_on_content_only():
    cg1, cg2 = ContentGraph("obj-01"), ContentGraph("obj-01")
    a = _assertion()
    t = (URIRef("https://example.org/ds/1"), DCTERMS.title, Literal("A"))
    cg1.add(a, t)
    cg2.add(a, t)
    k1 = publication_key("https://example.org/ds/1", "ri-ap", "1.0", cg1)
    k2 = publication_key("https://example.org/ds/1", "ri-ap", "1.0", cg2)
    assert k1 == k2
    cg2.add(_assertion(role="description", predicate=str(DCTERMS.description),
                       value="B", source_pointer="/metadata/description"),
            (URIRef("https://example.org/ds/1"), DCTERMS.description, Literal("B")))
    assert publication_key("https://example.org/ds/1", "ri-ap", "1.0", cg2) != k1


def test_manifest_canonical_bytes_no_time():
    m = RunManifest(
        run_alias="run-b1", config="baseline", commit="c" * 40,
        bundle_digest="0" * 64, lockfile_sha256="1" * 64, image_digest=None,
        profile_versions={}, forms_versions={},
        stage_statuses=[StageStatus("transform", "ok")],
    )
    assert m.canonical_bytes() == m.canonical_bytes()
    assert b"time" not in m.canonical_bytes().lower()


# --- logging ---

def test_logger_allows_allowlisted_fields(capsys):
    log = AllowlistLogger("run-b1")
    log.log(stage="transform", event="stage_end", status="ok",
            alias="obj-01", duration_ms=12, hash="a" * 64)
    out = capsys.readouterr().out
    assert scan_log_text(out) == []


def test_logger_rejects_extra_keys():
    log = AllowlistLogger("run-b1")
    with pytest.raises(LoggingViolation):
        log.log(stage="transform", title="Real dataset title")


def test_logger_rejects_raw_alias():
    log = AllowlistLogger("run-b1")
    with pytest.raises(LoggingViolation):
        log.log(alias="10.5281/zenodo.20191677")


def test_scanner_flags_secrets_and_freeform(tmp_path):
    assert scan_log_text('{"stage":"publish","note":"x"}')  # extra key
    assert scan_log_text("plain text line")
    assert scan_secrets_found("Authorization: Bearer abc.def.ghi")
    p = tmp_path / "artifact.json"
    p.write_text('{"license":"technical-default"}', encoding="utf-8")
    assert scan_export_artifact(p)


def scan_secrets_found(text):
    from experiment.logging_allow import scan_secrets
    return scan_secrets(text, "t")
