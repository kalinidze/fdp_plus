import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiment.bootstrap import build_bundle, load_corpus
from experiment.fdp_client import LocalFDPBackend
from experiment.logging_allow import scan_export_tree, scan_log_text
from experiment.runner import STAGES, run

ROOT = Path(__file__).resolve().parents[1]
SUBSET = ["obj-z01", "obj-z02", "obj-d01"]  # feasibility-gate legacy IDs


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    bdir = tmp_path_factory.mktemp("bundle")
    manifest = build_bundle(load_corpus(), bundle_dir=bdir)
    return bdir, manifest


def _run(bundle_dir, out_dir, config, alias, ids=SUBSET, backend=None,
         stream=None):
    return run(config=config, run_alias=alias, bundle_dir=bundle_dir,
               out_dir=out_dir, backend=backend, object_ids=ids,
               offline=True, log_stream=stream or io.StringIO())


def test_runner_full_chain_subset(bundle, tmp_path):
    bdir, _ = bundle
    res = _run(bdir, tmp_path, "full", "run-f1")
    assert res.exit_code == 0
    assert not res.error_receipts
    assert res.namespace == "ns-full"
    assert len(res.objects) == 3
    for obj in res.objects:
        assert [s.stage for s in obj.stage_statuses] == list(STAGES)
        assert all(s.status == "ok" for s in obj.stage_statuses)
        assert obj.republish_identical is True
        assert obj.publication_key and obj.content_sha256
        # full config exposes the diagnostic branch separately
        assert obj.core_conforms is not None

    # exports exist, are canonical JSON and are hashed in the manifest
    out = res.out_dir
    for name in ("objects.json", "fdp_receipts.json", "error_receipts.json",
                 "run_manifest.json", "ledger.jsonl", "run.log"):
        assert (out / name).exists(), name
    manifest = json.loads((out / "run_manifest.json").read_text("utf-8"))
    assert manifest["exit_code"] == 0
    assert manifest["replay_digest"] == res.manifest.replay_digest
    for name in ("objects.json", "fdp_receipts.json", "error_receipts.json",
                 "ledger.jsonl"):
        assert name in manifest["output_sha256"]

    # allowlist log discipline over the emitted log
    assert scan_log_text((out / "run.log").read_text("utf-8")) == []
    assert scan_export_tree(out) == []


def test_runner_baseline_symmetric_chain(bundle, tmp_path):
    bdir, _ = bundle
    res = _run(bdir, tmp_path, "baseline", "run-b1")
    assert res.exit_code == 0
    assert res.namespace == "ns-baseline"
    for obj in res.objects:
        assert [s.stage for s in obj.stage_statuses] == list(STAGES)
        # baseline never runs the diagnostic branch
        assert obj.diagnostic_pairs == []


def test_replay_digest_identical_across_offline_repeats(bundle, tmp_path):
    bdir, _ = bundle
    r1 = _run(bdir, tmp_path / "a", "full", "run-f1")
    r2 = _run(bdir, tmp_path / "b", "full", "run-f2")  # different alias
    assert r1.manifest.replay_digest == r2.manifest.replay_digest
    # and differs between configurations
    rb = _run(bdir, tmp_path / "c", "baseline", "run-b1")
    assert rb.manifest.replay_digest != r1.manifest.replay_digest


def test_namespaces_shared_backend_stay_separate(bundle, tmp_path):
    bdir, _ = bundle
    backend = LocalFDPBackend()
    _run(bdir, tmp_path / "b", "baseline", "run-b1", backend=backend)
    _run(bdir, tmp_path / "f", "full", "run-f1", backend=backend)
    assert backend.namespaces() == ["ns-baseline", "ns-full"]
    assert backend.count("ns-baseline") == len(SUBSET)
    assert backend.count("ns-full") == len(SUBSET)


def test_transform_error_yields_receipt_and_nonzero_exit(bundle, tmp_path):
    bdir, manifest = bundle
    # corrupt one raw record inside a copy of the bundle
    import shutil
    bad = tmp_path / "bundle"
    shutil.copytree(bdir, bad)
    victim = bad / "raw" / "obj-z01.json"
    victim.write_text('{"no": "metadata"}', encoding="utf-8")
    # fix the manifest hashes so bundle verification still passes
    from experiment.canon import file_sha256, replay_digest as rdg
    m = json.loads((bad / "bundle_manifest.json").read_text("utf-8"))
    m["artifact_sha256"]["raw/obj-z01.json"] = file_sha256(victim)
    m["bundle_digest"] = rdg(m["artifact_sha256"])
    from experiment.canon import jcs_bytes
    (bad / "bundle_manifest.json").write_bytes(jcs_bytes(m))

    res = _run(bad, tmp_path / "out", "full", "run-f9")
    assert res.exit_code == 1
    assert len(res.error_receipts) == 1
    rec = res.error_receipts[0]
    assert rec.object_id == "obj-z01"
    assert rec.stage == "transform"
    assert rec.error_code == "ETRANSFORM"
    assert rec.detail_hash and len(rec.detail_hash) == 64

    failed = next(o for o in res.objects if o.object_id == "obj-z01")
    assert failed.transform_error
    statuses = {s.stage: s.status for s in failed.stage_statuses}
    assert statuses["transform"] == "error"
    assert all(statuses[s] == "skipped" for s in STAGES[1:])
    # intention-to-process: the other objects still completed
    ok = [o for o in res.objects if o.object_id != "obj-z01"]
    assert all(o.republish_identical for o in ok)
    # error receipt is exported
    doc = json.loads((res.out_dir / "error_receipts.json").read_text("utf-8"))
    assert doc["receipts"][0]["error_code"] == "ETRANSFORM"


def test_unknown_object_id_rejected(bundle, tmp_path):
    bdir, _ = bundle
    with pytest.raises(ValueError, match="not in corpus"):
        _run(bdir, tmp_path, "full", "run-f1", ids=["obj-nope"])


def test_cli_exit_codes(bundle, tmp_path):
    from experiment.runner import main
    bdir, _ = bundle
    code = main(["--config", "baseline", "--run-alias", "run-b1",
                 "--bundle-dir", str(bdir),
                 "--out-dir", str(tmp_path / "cli"),
                 "--object-id", "obj-z01"])
    assert code == 0
    assert (tmp_path / "cli" / "run-b1" / "run_manifest.json").exists()
