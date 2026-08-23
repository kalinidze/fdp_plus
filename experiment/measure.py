"""Measurement orchestrator (RFC step 3).

Runs the full corpus through both configurations with the frozen bundle
and universe, then:

- 1 measured run per configuration (offline, network banned);
- 2 additional offline repeats per configuration — their run-independent
  ``replay_digest`` must match the measured run exactly;
- 3 warmed timing runs per configuration (after one warm-up), recording
  wall-clock durations (durations are reported, never part of digests);
- TP/FP/FN, precision/recall with source/role/provenance strata and
  macro aggregation per object, scored against the frozen universe.

The assertion universe is frozen once from the full configuration's
expected assertions over the bundle (before any scoring), and its hash
is recorded in the report.

Everything is written under a private measurement directory; the
canonical ``measurement_report.json`` is scanned by the allowlist
scanner before the orchestrator returns.
"""

from __future__ import annotations

import io
import json
import time
from pathlib import Path
from typing import Dict, List, Optional

from .bootstrap import build_bundle, load_corpus, read_raw, verify_bundle
from .canon import jcs_bytes, json_sha256
from .ledger import compute_metrics, freeze_universe, load_universe, \
    read_ledger, universe_entry
from .logging_allow import scan_export_artifact
from .fixtures import MUTATION_OBJECT_IDS
from .replay import network_ban
from .runner import run
from .transforms import TRANSFORMS

REPEATS = 2
WARMED = 3

# The frozen assertion-universe records (4 Zenodo + 4 DataCite), fixed by the
# researcher before the measured run. Metrics are scoped to these records;
# the remaining corpus IDs stay in the operational denominator only.
UNIVERSE_OBJECT_IDS = MUTATION_OBJECT_IDS


def freeze_universe_from_full(bundle_dir: Path, manifest: dict,
                              corpus: dict, path: Path) -> str:
    """Universe = expected declared-role assertions of the full config,
    derived deterministically from the bundle, offline."""
    entries: List[dict] = []
    with network_ban():
        for obj in corpus["objects"]:
            if obj["object_id"] not in UNIVERSE_OBJECT_IDS:
                continue
            raw = read_raw(bundle_dir, obj["object_id"],
                           manifest["artifact_sha256"][
                               f"raw/{obj['object_id']}.json"])
            content = TRANSFORMS["full"](raw, obj["object_id"],
                                         obj["source"])
            entries += [universe_entry(a, obj["source"])
                        for a in content.assertions]
    return freeze_universe(entries, path)


def measure(out_dir: Path, bundle_dir: Optional[Path] = None,
            repeats: int = REPEATS, warmed: int = WARMED) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    corpus = load_corpus()
    object_sources = {o["object_id"]: o["source"]
                      for o in corpus["objects"]}

    # -- freeze phase (bundle + universe), before any measurement --------
    if bundle_dir is None:
        bundle_dir = out_dir / "bundle"
        build_bundle(corpus, bundle_dir=bundle_dir)
    manifest = verify_bundle(bundle_dir=bundle_dir)
    universe_path = out_dir / "universe.json"
    universe_sha = freeze_universe_from_full(bundle_dir, manifest, corpus,
                                             universe_path)
    universe = load_universe(universe_path)

    report: dict = {
        "bundle_digest": manifest["bundle_digest"],
        "repo_commit": manifest["repo_commit"],
        "universe_sha256": universe_sha,
        "universe_size": len(universe["entries"]),
        "universe_object_ids": sorted(UNIVERSE_OBJECT_IDS),
        "corpus_size": len(corpus["objects"]),
        "configs": {},
    }

    for config, tag in (("baseline", "b"), ("full", "f")):
        cfg: dict = {}

        # measured run
        measured = run(config=config, run_alias=f"run-{tag}1",
                       bundle_dir=bundle_dir, out_dir=out_dir / "runs",
                       offline=True, log_stream=io.StringIO())
        cfg["exit_code"] = measured.exit_code
        cfg["replay_digest"] = measured.manifest.replay_digest
        cfg["error_receipts"] = len(measured.error_receipts)
        cfg["objects_ok"] = sum(
            1 for o in measured.objects
            if all(s.status == "ok" for s in o.stage_statuses))
        cfg["republish_identical_all"] = all(
            o.republish_identical for o in measured.objects
            if not o.transform_error)

        # offline repeats: replay digest must match exactly
        digests = []
        for i in range(repeats):
            rep = run(config=config, run_alias=f"run-{tag}{i + 2}",
                      bundle_dir=bundle_dir, out_dir=out_dir / "runs",
                      offline=True, log_stream=io.StringIO())
            digests.append(rep.manifest.replay_digest)
        cfg["repeat_digests"] = digests
        cfg["replay_reproducible"] = all(
            d == cfg["replay_digest"] for d in digests)

        # warmed timing runs (1 warm-up + `warmed` measured)
        durations = []
        for i in range(warmed + 1):
            t0 = time.monotonic()
            run(config=config, run_alias=f"run-{tag}t{i + 1}",
                bundle_dir=bundle_dir, out_dir=out_dir / "timing",
                offline=True, log_stream=io.StringIO())
            if i > 0:  # skip the warm-up
                durations.append(int((time.monotonic() - t0) * 1000))
        cfg["warmed_durations_ms"] = durations

        # metrics against the frozen universe
        ledger_entries = read_ledger(
            out_dir / "runs" / f"run-{tag}1" / "ledger.jsonl")
        errored = {o.object_id for o in measured.objects
                   if o.transform_error}
        cfg["metrics"] = compute_metrics(ledger_entries, universe,
                                         object_sources,
                                         transform_error_objects=errored)
        report["configs"][config] = cfg

    report["symmetric"] = (
        report["configs"]["baseline"]["exit_code"] ==
        report["configs"]["full"]["exit_code"] == 0 and
        report["configs"]["baseline"]["replay_reproducible"] and
        report["configs"]["full"]["replay_reproducible"])

    path = out_dir / "measurement_report.json"
    path.write_bytes(jcs_bytes(report))
    problems = scan_export_artifact(path)
    if problems:
        raise RuntimeError(f"measurement report scan failed: {problems[:5]}")
    return report


def main() -> int:
    from .bootstrap import PROJECT_ROOT
    report = measure(PROJECT_ROOT / "data" / "private" / "measurement")
    b = report["configs"]["baseline"]["metrics"]["overall"]
    f = report["configs"]["full"]["metrics"]["overall"]
    print(json.dumps({
        "symmetric": report["symmetric"],
        "baseline": {k: b[k] for k in ("tp", "fp", "fn",
                                       "precision", "recall")},
        "full": {k: f[k] for k in ("tp", "fp", "fn",
                                   "precision", "recall")},
    }, indent=2))
    return 0 if report["symmetric"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
