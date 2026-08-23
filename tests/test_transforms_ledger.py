import json
import sys
from pathlib import Path

import pytest
from rdflib import Namespace, URIRef
from rdflib.namespace import DCTERMS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiment.ledger import (
    DECLARED_ROLES, LedgerWriter, compute_metrics, freeze_universe,
    load_universe, read_ledger, universe_entry,
)
from experiment.model import Provenance
from experiment.shapes import CORE_NAMED_PATH, load_shapes, validate
from experiment.transforms import TRANSFORMS
from experiment.transforms.base import TransformError

ROOT = Path(__file__).resolve().parents[1]
DCAT = Namespace("http://www.w3.org/ns/dcat#")

ZENODO = sorted((ROOT / "data/source/zenodo").glob("*.json"))
DATACITE = sorted((ROOT / "data/source/datacite").glob("*.json"))


def _load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def test_baseline_zenodo_emits_only_explicit():
    cg = TRANSFORMS["baseline"](_load(ZENODO[0]), "obj-01", "zenodo")
    assert cg.assertions
    for a in cg.assertions:
        assert a.provenance in (Provenance.SOURCE, Provenance.NORMALIZATION)
        assert a.rule_id is None


def test_full_is_superset_of_baseline():
    doc = _load(ZENODO[0])
    b = TRANSFORMS["baseline"](doc, "obj-01", "zenodo")
    f = TRANSFORMS["full"](doc, "obj-01", "zenodo")
    b_keys = {a.key() for a in b.assertions}
    f_keys = {a.key() for a in f.assertions}
    assert b_keys <= f_keys
    extra = [a for a in f.assertions if a.key() not in b_keys]
    for a in extra:
        assert a.provenance == Provenance.RULE
        assert a.rule_id


def test_full_deterministic_across_runs():
    doc = _load(DATACITE[0])
    f1 = TRANSFORMS["full"](doc, "obj-11", "datacite")
    f2 = TRANSFORMS["full"](doc, "obj-11", "datacite")
    assert f1.sha256() == f2.sha256()
    assert [a.key() for a in f1.assertions] == [a.key() for a in f2.assertions]


def test_all_corpus_records_transform_both_configs():
    shapes = load_shapes([CORE_NAMED_PATH])
    total = 0
    # Honest source gaps (no defaults allowed): the ONLY admissible Core
    # failures are missing distribution format, description or license
    # that are genuinely absent from the raw record.
    allowed_failing = {
        "https://w3id.org/riap/shapes/core/Distribution-format",
        "https://w3id.org/riap/shapes/core/Dataset-description",
        "https://w3id.org/riap/shapes/core#DatasetLicensePS",
    }
    for src, files in (("zenodo", ZENODO), ("datacite", DATACITE)):
        for i, p in enumerate(files):
            doc = _load(p)
            for config in ("baseline", "full"):
                cg = TRANSFORMS[config](doc, f"obj-{src[:1]}{i:02d}", src)
                total += 1
                assert cg.assertions, f"{p.name} {config}: no assertions"
                for a in cg.assertions:
                    assert a.role in DECLARED_ROLES
            out = validate(TRANSFORMS["full"](doc, f"obj-x{i:02d}", src).graph,
                           shapes)
            unexpected = {r.source_shape for r in out.results
                          if r.source_shape not in allowed_failing}
            assert not unexpected, f"{p.name}: {unexpected}"
    assert total == (len(ZENODO) + len(DATACITE)) * 2


def test_transform_error_on_malformed_record():
    with pytest.raises(TransformError):
        TRANSFORMS["baseline"]({"no": "metadata"}, "obj-99", "zenodo")


def test_ledger_roundtrip_and_metrics(tmp_path):
    doc_z, doc_d = _load(ZENODO[0]), _load(DATACITE[0])
    full_z = TRANSFORMS["full"](doc_z, "obj-01", "zenodo")
    full_d = TRANSFORMS["full"](doc_d, "obj-02", "datacite")

    # freeze universe from full expectations of both objects
    entries = [universe_entry(a, "zenodo") for a in full_z.assertions]
    entries += [universe_entry(a, "datacite") for a in full_d.assertions]
    upath = tmp_path / "universe.json"
    sha = freeze_universe(entries, upath)
    assert len(sha) == 64
    universe = load_universe(upath)

    # baseline ledger scores recall < 1 against full-derived universe
    base_z = TRANSFORMS["baseline"](doc_z, "obj-01", "zenodo")
    lw = LedgerWriter(tmp_path / "ledger.jsonl", "run-b1", "baseline")
    lw.append_all(base_z.assertions)
    ledger = read_ledger(tmp_path / "ledger.jsonl")
    m = compute_metrics(ledger, universe,
                        {"obj-01": "zenodo", "obj-02": "datacite"})
    assert m["overall"]["precision"] == 1.0        # subset of universe
    assert m["overall"]["fn"] > 0                  # obj-02 fully missing
    assert m["overall"]["recall"] < 1.0
    assert "zenodo" in m["strata"]["source"]
    assert m["macro"]["objects"]["obj-02"]["fn"] > 0


def test_intention_to_process_transform_error_gives_fn(tmp_path):
    doc_z = _load(ZENODO[0])
    full_z = TRANSFORMS["full"](doc_z, "obj-01", "zenodo")
    entries = [universe_entry(a, "zenodo") for a in full_z.assertions]
    upath = tmp_path / "universe.json"
    freeze_universe(entries, upath)
    universe = load_universe(upath)

    lw = LedgerWriter(tmp_path / "ledger.jsonl", "run-f1", "full")
    lw.append_all(full_z.assertions)  # emitted, but object errored later
    ledger = read_ledger(tmp_path / "ledger.jsonl")
    m = compute_metrics(ledger, universe, {"obj-01": "zenodo"},
                        transform_error_objects={"obj-01"})
    assert m["overall"]["tp"] == 0
    assert m["overall"]["fn"] == len(entries)


def test_out_of_universe_assertion_is_fp(tmp_path):
    doc_z = _load(ZENODO[0])
    full_z = TRANSFORMS["full"](doc_z, "obj-01", "zenodo")
    entries = [universe_entry(a, "zenodo") for a in full_z.assertions[:-1]]
    upath = tmp_path / "universe.json"
    freeze_universe(entries, upath)
    universe = load_universe(upath)

    lw = LedgerWriter(tmp_path / "ledger.jsonl", "run-f1", "full")
    lw.append_all(full_z.assertions)
    m = compute_metrics(read_ledger(tmp_path / "ledger.jsonl"), universe,
                        {"obj-01": "zenodo"})
    assert m["overall"]["fp"] == 1
