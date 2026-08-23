"""Feasibility gate (RFC).

Green means the short experiment may proceed to measurement:

1. clean_build      — the environment matches the frozen lockfile hash and
                      the experiment package imports.
2. bundle           — the hashed replay bundle verifies and contains the
                      three legacy gate IDs with matching raw hashes.
3. offline_bf       — baseline and full complete the six-stage chain over
                      the gate IDs fully offline (network banned); every ID
                      ends in a result or an error receipt.
4. core_pair        — one mutation fixture triggers exactly the registered
                      (sh:sourceShape, sh:sourceConstraintComponent) pair
                      from a pre-conformant base graph.
5. logger_scan      — allowlist scan of both run logs and all exported
                      artifacts finds nothing.
6. publish_cycle    — publish/resolve/republish is symmetric in both
                      namespaces: identical republish, same IRI/hash, no
                      new resources.

The gate writes a canonical ``gate_report.json`` and returns the report.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Dict, List, Optional

from .bootstrap import build_bundle, load_corpus, verify_bundle
from .canon import file_sha256, jcs_bytes
from .fixtures import run_all_fixtures
from .logging_allow import scan_export_tree, scan_log_text
from .runner import STAGES, run

GATE_IDS = ("obj-z01", "obj-z02", "obj-d01")
GATE_FIXTURE_ID = "fx-core-dataset-license-01"


def _check_clean_build(manifest: dict, root: Path) -> Dict:
    lock_ok = file_sha256(root / "requirements.txt") == \
        manifest["artifact_sha256"]["requirements.txt"]
    try:
        import experiment  # noqa: F401
        import_ok = True
    except Exception:
        import_ok = False
    return {"passed": lock_ok and import_ok,
            "lockfile_matches": lock_ok, "package_imports": import_ok}


def feasibility_gate(out_dir: Path,
                     bundle_dir: Optional[Path] = None,
                     object_ids: List[str] = list(GATE_IDS)) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    corpus = load_corpus()
    root = Path(__file__).resolve().parents[1]

    # -- bundle ---------------------------------------------------------
    if bundle_dir is None:
        bundle_dir = out_dir / "bundle"
        build_bundle(corpus, bundle_dir=bundle_dir)
    manifest = verify_bundle(bundle_dir=bundle_dir)
    bundle_check = {
        "passed": all(f"raw/{oid}.json" in manifest["artifact_sha256"]
                      for oid in object_ids),
        "bundle_digest": manifest["bundle_digest"],
        "gate_ids": list(object_ids),
    }

    checks = {"clean_build": _check_clean_build(manifest, root),
              "bundle": bundle_check}

    # -- offline B/F ----------------------------------------------------
    runs = {}
    for config, alias in (("baseline", "run-gate-b"), ("full", "run-gate-f")):
        runs[config] = run(config=config, run_alias=alias,
                           bundle_dir=bundle_dir, out_dir=out_dir / "runs",
                           object_ids=list(object_ids), offline=True,
                           log_stream=io.StringIO())
    accounted = all(
        len(r.objects) == len(object_ids) and
        all(len(o.stage_statuses) == len(STAGES) for o in r.objects)
        for r in runs.values())
    checks["offline_bf"] = {
        "passed": accounted,
        "baseline_exit": runs["baseline"].exit_code,
        "full_exit": runs["full"].exit_code,
        "error_receipts": {c: len(r.error_receipts)
                           for c, r in runs.items()},
        "replay_digest": {c: r.manifest.replay_digest
                          for c, r in runs.items()},
    }

    # -- exact core pair --------------------------------------------------
    receipts = run_all_fixtures()
    gate_rec = next(r for r in receipts if r.fixture_id == GATE_FIXTURE_ID)
    checks["core_pair"] = {
        "passed": gate_rec.expected_pair_matched and
        gate_rec.pre_mutation_conformant,
        "fixture_id": gate_rec.fixture_id,
        "pair": [gate_rec.source_shape,
                 gate_rec.source_constraint_component],
        "all_fixtures": {r.fixture_id: r.expected_pair_matched and
                         r.pre_mutation_conformant for r in receipts},
    }

    # -- logger / export scan --------------------------------------------
    problems: List[str] = []
    for r in runs.values():
        problems += scan_log_text((r.out_dir / "run.log").read_text("utf-8"))
        problems += scan_export_tree(r.out_dir)
    checks["logger_scan"] = {"passed": not problems,
                             "problems": problems[:10]}

    # -- symmetric publish cycle ------------------------------------------
    sym = True
    detail = {}
    for config, r in runs.items():
        for o in r.objects:
            ok = (o.republish_identical is True and
                  all(s.status == "ok" for s in o.stage_statuses) and
                  o.record_iri ==
                  f"https://w3id.org/riap/exp/ns/ns-{config}/record/"
                  f"{o.object_id}")
            sym = sym and ok
            detail[f"{config}/{o.object_id}"] = ok
    checks["publish_cycle"] = {"passed": sym, "objects": detail}

    report = {
        "gate": "feasibility",
        "passed": all(c["passed"] for c in checks.values()),
        "checks": checks,
    }
    (out_dir / "gate_report.json").write_bytes(jcs_bytes(report))
    return report


def main() -> int:
    from .bootstrap import PROJECT_ROOT
    report = feasibility_gate(PROJECT_ROOT / "data" / "private" / "gate")
    print("PASS" if report["passed"] else "FAIL")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
