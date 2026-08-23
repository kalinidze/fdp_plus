import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiment.bootstrap import (
    CORPUS_PATH, build_bundle, load_corpus, read_raw, verify_bundle,
)
from experiment.fdp_client import FDPClient, LocalFDPBackend
from experiment.model import ForbiddenDefaultError, Provenance
from experiment.package import EnvelopeViolation, assert_envelope_clean, package
from experiment.replay import NetworkBanned, network_ban
from experiment.transforms import TRANSFORMS

ROOT = Path(__file__).resolve().parents[1]


def _load_doc(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def _content(config="full", obj="obj-z01"):
    corpus = load_corpus()
    entry = next(o for o in corpus["objects"] if o["object_id"] == obj)
    return TRANSFORMS[config](_load_doc(entry["path"]), obj, entry["source"])


# ---------------------------------------------------------------- corpus

def test_corpus_is_20_objects_two_sources():
    corpus = load_corpus()
    assert len(corpus["objects"]) == 20
    by_src = {}
    for o in corpus["objects"]:
        by_src.setdefault(o["source"], []).append(o)
        assert (ROOT / o["path"]).is_file()
    assert sorted(by_src) == ["datacite", "zenodo"]
    assert len(by_src["zenodo"]) == 10 and len(by_src["datacite"]) == 10
    ids = [o["object_id"] for o in corpus["objects"]]
    assert len(set(ids)) == 20
    assert corpus["corpus_version"] == "c1"  # frozen by researcher 2026-08-23


# ---------------------------------------------------------------- bundle

def test_bundle_build_verify_and_tamper(tmp_path):
    corpus = load_corpus()
    bdir = tmp_path / "bundle"
    manifest = build_bundle(corpus, bundle_dir=bdir)
    assert len(manifest["bundle_digest"]) == 64
    assert manifest["repo_commit"]
    # every raw record + passports + profiles/forms/lockfile/corpus hashed
    keys = manifest["artifact_sha256"]
    assert sum(k.startswith("raw/") for k in keys) == 20
    for required in ("passports.json", "requirements.txt", "corpus.json",
                     "profiles/ri-ap.ttl", "profiles/rico.ttl",
                     "shapes/experiment/core-named.shacl.ttl",
                     "shapes/experiment/fdp-named.shacl.ttl"):
        assert required in keys

    # verify passes on the untouched bundle
    assert verify_bundle(bundle_dir=bdir)["bundle_digest"] == \
        manifest["bundle_digest"]

    # passports: legacy acquisition, no invented retrieval time
    passports = json.loads((bdir / "passports.json").read_text("utf-8"))
    for p in passports["passports"]:
        assert p["acquisition_mode"] == "legacy-repository-snapshot"
        assert p["retrieved_at"] == "unknown"
        assert p["repo_commit"] == manifest["repo_commit"]
        assert len(p["blob_sha256"]) == 64

    # tampering with a raw record must be detected
    victim = next(iter(sorted((bdir / "raw").glob("*.json"))))
    victim.write_text(victim.read_text("utf-8") + " ", encoding="utf-8")
    with pytest.raises(ValueError, match="hash mismatch"):
        verify_bundle(bundle_dir=bdir)


def test_read_raw_checks_hash(tmp_path):
    corpus = load_corpus()
    bdir = tmp_path / "bundle"
    manifest = build_bundle(corpus, bundle_dir=bdir)
    obj = corpus["objects"][0]["object_id"]
    sha = manifest["artifact_sha256"][f"raw/{obj}.json"]
    doc = read_raw(bdir, obj, sha)
    assert isinstance(doc, dict)
    with pytest.raises(ValueError):
        read_raw(bdir, obj, "0" * 64)


def test_bundle_digest_is_time_independent(tmp_path):
    corpus = load_corpus()
    m1 = build_bundle(corpus, bundle_dir=tmp_path / "b1")
    m2 = build_bundle(corpus, bundle_dir=tmp_path / "b2")
    assert m1["bundle_digest"] == m2["bundle_digest"]


# ---------------------------------------------------------------- replay

def test_network_ban_blocks_sockets_and_requests():
    import requests
    with network_ban():
        with pytest.raises(NetworkBanned):
            import socket
            socket.socket()
        with pytest.raises((NetworkBanned, requests.exceptions.RequestException)):
            requests.get("https://example.org", timeout=2)
    # restored afterwards
    import socket
    s = socket.socket()
    s.close()


def test_offline_transform_runs_under_ban(tmp_path):
    corpus = load_corpus()
    bdir = tmp_path / "bundle"
    manifest = build_bundle(corpus, bundle_dir=bdir)
    obj = corpus["objects"][0]
    with network_ban():
        doc = read_raw(bdir, obj["object_id"],
                       manifest["artifact_sha256"][f"raw/{obj['object_id']}.json"])
        cg = TRANSFORMS["full"](doc, obj["object_id"], obj["source"])
        assert cg.assertions


# ---------------------------------------------------------------- envelope

def test_envelope_is_service_only():
    cg = _content()
    record_uri = "https://w3id.org/riap/exp/object/obj-z01"
    env = package("obj-z01", record_uri, "ns-full", cg)
    # envelope never asserts about the resource node itself
    assert_envelope_clean(env, record_uri)


def test_envelope_rejects_semantic_facts():
    from rdflib import Literal, URIRef
    from rdflib.namespace import DCTERMS
    cg = _content()
    record_uri = "https://w3id.org/riap/exp/object/obj-z01"
    env = package("obj-z01", record_uri, "ns-full", cg)
    env.graph.add((URIRef(record_uri), DCTERMS.title, Literal("sneaky")))
    with pytest.raises(EnvelopeViolation):
        assert_envelope_clean(env, record_uri)


# ---------------------------------------------------------------- contract

def _publish(client, ns, obj="obj-z01", config="full", mutate=False):
    cg = _content(config, obj)
    if mutate:
        from rdflib import Literal, URIRef
        from rdflib.namespace import DCTERMS
        cg.graph.add((URIRef(f"https://w3id.org/riap/exp/object/{obj}"),
                      DCTERMS.description, Literal("revised description")))
    record_uri = f"https://w3id.org/riap/exp/object/{obj}"
    env = package(obj, record_uri, ns, cg)
    return client.publish(ns, obj, record_uri, "ri-ap", "v2", cg, env)


def test_publish_resolve_republish_idempotent():
    client = FDPClient(LocalFDPBackend())
    r1 = _publish(client, "ns-full")
    assert r1.resource_count_after == r1.resource_count_before + 1

    resolved = client.resolve("ns-full", "obj-z01")
    assert resolved.publication_key == r1.publication_key
    assert resolved.record_iri == r1.record_iri

    # identical republish: same IRI/hash, count does not grow
    r2 = _publish(client, "ns-full")
    assert r2.republish_identical
    assert r2.record_iri == r1.record_iri
    assert r2.content_sha256 == r1.content_sha256
    assert r2.publication_key == r1.publication_key
    assert r2.resource_count_after == r1.resource_count_after


def test_changed_key_creates_revision_same_uri():
    client = FDPClient(LocalFDPBackend())
    r1 = _publish(client, "ns-full")
    r2 = _publish(client, "ns-full", mutate=True)
    assert r2.publication_key != r1.publication_key
    assert r2.record_iri == r1.record_iri  # object URI unchanged
    assert r2.revision_id == "rev-2"
    assert r2.resource_count_after == r1.resource_count_after  # no new resource
    stored = client.resolve("ns-full", "obj-z01")
    assert [rev.revision_id for rev in stored.revisions] == ["rev-2"]


def test_namespaces_are_isolated():
    backend = LocalFDPBackend()
    client = FDPClient(backend)
    _publish(client, "ns-baseline", config="baseline")
    _publish(client, "ns-full", config="full")
    assert backend.namespaces() == ["ns-baseline", "ns-full"]
    assert backend.count("ns-baseline") == 1
    assert backend.count("ns-full") == 1
    b = client.resolve("ns-baseline", "obj-z01")
    f = client.resolve("ns-full", "obj-z01")
    # same object URI-derived IRI scheme, different namespaces
    assert b.record_iri != f.record_iri
    assert b.publication_key != f.publication_key  # full adds rule assertions


def test_publish_rejects_technical_default():
    from experiment.model import Assertion, ContentGraph
    from rdflib import Literal, URIRef

    client = FDPClient(LocalFDPBackend())
    cg = _content()
    record_uri = "https://w3id.org/riap/exp/object/obj-z01"
    env = package("obj-z01", record_uri, "ns-full", cg)
    # smuggle a marker literal into the content graph directly
    cg.graph.add((URIRef(record_uri),
                  URIRef("http://purl.org/dc/terms/rights"),
                  Literal("technical-default")))
    with pytest.raises(ForbiddenDefaultError):
        client.publish("ns-full", "obj-z01", record_uri, "ri-ap", "v2",
                       cg, env)
