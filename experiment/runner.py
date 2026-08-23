"""Single runner for both configurations (baseline | full).

Strictly symmetric six-stage chain per corpus object:

    transform -> validate (common forms) -> package -> publish
              -> resolve -> republish

Both configurations run the identical chain into two separate clean FDP
namespaces (``ns-baseline`` / ``ns-full``). RI-AP/RICo diagnostics are a
separate branch of the full configuration and never affect the common
stage statuses.

Intention-to-process: every corpus ID is attempted. A transform error
marks the object (its expected assertions become FN in metrics), a
validate/publish error fails that stage; in all cases the runner stores
an error receipt and finishes with a non-zero exit code.

Measured runs read only the hashed replay bundle while networking is
banned at the socket level.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from .bootstrap import PROJECT_ROOT, load_corpus, read_raw, verify_bundle
from .canon import jcs_bytes, json_sha256, replay_digest
from .fdp_client import FDPBackend, FDPClient, LocalFDPBackend
from .ledger import LedgerWriter
from .logging_allow import AllowlistLogger, scan_export_artifact, scan_log_text
from .model import ErrorReceipt, RunManifest, StageStatus
from .package import package
from .replay import network_ban
from .shapes import COMMON_FORMS, DIAGNOSTIC_FORMS, load_shapes, validate
from .transforms import TRANSFORMS
from .transforms.base import TransformError

PROFILE = "ri-ap"
PROFILE_VERSION = "v2"
STAGES = ("transform", "validate", "package", "publish", "resolve",
          "republish")

ERROR_CODES = {
    "transform": "ETRANSFORM",
    "validate": "EVALIDATE",
    "package": "EPACKAGE",
    "publish": "EPUBLISH",
    "resolve": "ERESOLVE",
    "republish": "EREPUBLISH",
}


@dataclass
class ObjectResult:
    """Per-object outcome of the six-stage chain (run-independent core)."""

    object_id: str
    source: str
    config: str
    stage_statuses: List[StageStatus] = field(default_factory=list)
    content_sha256: Optional[str] = None
    envelope_sha256: Optional[str] = None
    publication_key: Optional[str] = None
    record_iri: Optional[str] = None
    republish_identical: Optional[bool] = None
    core_conforms: Optional[bool] = None
    core_pairs: List[List[str]] = field(default_factory=list)
    diagnostic_pairs: List[List[str]] = field(default_factory=list)
    transform_error: bool = False

    def core_dict(self) -> dict:
        """Run-independent content for the replay digest (no alias/time)."""
        return {
            "object_id": self.object_id,
            "source": self.source,
            "config": self.config,
            "stage_statuses": [s.to_json() for s in self.stage_statuses],
            "content_sha256": self.content_sha256,
            "envelope_sha256": self.envelope_sha256,
            "publication_key": self.publication_key,
            "record_iri": self.record_iri,
            "republish_identical": self.republish_identical,
            "core_conforms": self.core_conforms,
            "core_pairs": sorted(map(list, {tuple(p) for p in self.core_pairs})),
            "diagnostic_pairs": sorted(
                map(list, {tuple(p) for p in self.diagnostic_pairs})),
            "transform_error": self.transform_error,
        }

    def to_json(self) -> dict:
        return self.core_dict()


@dataclass
class RunResult:
    run_alias: str
    config: str
    namespace: str
    objects: List[ObjectResult]
    error_receipts: List[ErrorReceipt]
    manifest: RunManifest
    out_dir: Path

    @property
    def exit_code(self) -> int:
        return self.manifest.exit_code


def _record_uri(object_id: str) -> str:
    return f"https://w3id.org/riap/exp/object/{object_id}"


def run(config: str, run_alias: str,
        bundle_dir: Path, out_dir: Path,
        backend: Optional[FDPBackend] = None,
        corpus_path: Optional[Path] = None,
        object_ids: Optional[List[str]] = None,
        offline: bool = True,
        log_stream=None) -> RunResult:
    """Execute one full run of one configuration."""
    if config not in TRANSFORMS:
        raise ValueError(f"unknown config {config!r}")
    ns = f"ns-{config}"
    out_dir = Path(out_dir) / run_alias
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / "run.log"
    logger = AllowlistLogger(run_alias, stream=log_stream or sys.stdout,
                             sink_path=log_path)

    # Bundle verification happens before the ban (hashes repo files too).
    bundle_dir = Path(bundle_dir)
    bundle_manifest = verify_bundle(bundle_dir=bundle_dir)
    corpus = load_corpus(corpus_path) if corpus_path else load_corpus()
    objects = corpus["objects"]
    if object_ids is not None:
        wanted = set(object_ids)
        objects = [o for o in objects if o["object_id"] in wanted]
        missing = wanted - {o["object_id"] for o in objects}
        if missing:
            raise ValueError(f"object ids not in corpus: {sorted(missing)}")

    common_shapes = load_shapes(COMMON_FORMS)
    diagnostic_shapes = load_shapes(DIAGNOSTIC_FORMS) if config == "full" \
        else None

    client = FDPClient(backend if backend is not None else LocalFDPBackend())
    ledger = LedgerWriter(out_dir / "ledger.jsonl", run_alias, config)

    results: List[ObjectResult] = []
    receipts: List[dict] = []
    errors: List[ErrorReceipt] = []

    def _chain() -> None:
        for obj in objects:
            res = ObjectResult(object_id=obj["object_id"],
                               source=obj["source"], config=config)
            results.append(res)
            t0 = time.monotonic()
            logger.log(stage="runner", event="object_start",
                       alias=obj["object_id"], status="start")

            # ---- transform -------------------------------------------
            try:
                raw = read_raw(
                    bundle_dir, obj["object_id"],
                    bundle_manifest["artifact_sha256"][
                        f"raw/{obj['object_id']}.json"])
                content = TRANSFORMS[config](raw, obj["object_id"],
                                             obj["source"])
                ledger.append_all(content.assertions)
                res.content_sha256 = content.sha256()
                res.stage_statuses.append(StageStatus("transform", "ok"))
                logger.log(stage="transform", alias=obj["object_id"],
                           status="ok", hash=res.content_sha256)
            except (TransformError, KeyError, ValueError) as exc:
                res.transform_error = True
                code = ERROR_CODES["transform"]
                res.stage_statuses.append(
                    StageStatus("transform", "error", error_code=code))
                errors.append(ErrorReceipt(
                    run_alias=run_alias, object_id=obj["object_id"],
                    stage="transform", error_code=code,
                    detail_hash=json_sha256({"detail": str(exc)})))
                logger.log(stage="transform", alias=obj["object_id"],
                           status="error", error_code=code)
                for stage in STAGES[1:]:
                    res.stage_statuses.append(StageStatus(stage, "skipped"))
                continue

            # ---- validate (common frozen forms) ----------------------
            try:
                outcome = validate(content.graph, common_shapes)
                res.core_conforms = outcome.conforms_core
                for r in outcome.results:
                    # Frozen common forms contain only named shapes; an
                    # anonymous pair here means the freeze is broken.
                    if not r.source_shape.startswith("http"):
                        raise ValueError(
                            "anonymous source shape in frozen common forms")
                res.core_pairs = [
                    [r.source_shape, r.source_constraint_component]
                    for r in outcome.results]
                res.stage_statuses.append(StageStatus("validate", "ok"))
                logger.log(stage="validate", alias=obj["object_id"],
                           status="ok")
                if diagnostic_shapes is not None:
                    # Diagnostic branch: never affects stage status.
                    diag = validate(content.graph, diagnostic_shapes)
                    # Legacy diagnostic forms may use anonymous property
                    # shapes; replace unstable blank-node labels with a
                    # stable path-based alias so replay digests match.
                    res.diagnostic_pairs = [
                        [r.source_shape if r.source_shape.startswith("http")
                         else f"anon:{r.result_path or 'complex-path'}",
                         r.source_constraint_component]
                        for r in diag.results]
            except Exception as exc:  # engine failure, not non-conformance
                code = ERROR_CODES["validate"]
                res.stage_statuses.append(
                    StageStatus("validate", "error", error_code=code))
                errors.append(ErrorReceipt(
                    run_alias=run_alias, object_id=obj["object_id"],
                    stage="validate", error_code=code,
                    detail_hash=json_sha256({"detail": str(exc)})))
                logger.log(stage="validate", alias=obj["object_id"],
                           status="error", error_code=code)
                for stage in STAGES[2:]:
                    res.stage_statuses.append(StageStatus(stage, "skipped"))
                continue

            # ---- package / publish / resolve / republish -------------
            record_uri = _record_uri(obj["object_id"])
            envelope = None
            failed = False
            for stage in ("package", "publish", "resolve", "republish"):
                try:
                    if stage == "package":
                        envelope = package(obj["object_id"], record_uri, ns,
                                           content)
                        res.envelope_sha256 = envelope.sha256()
                        logger.log(stage=stage, alias=obj["object_id"],
                                   status="ok", hash=res.envelope_sha256)
                    elif stage == "publish":
                        receipt = client.publish(ns, obj["object_id"],
                                                 record_uri, PROFILE,
                                                 PROFILE_VERSION, content,
                                                 envelope)
                        res.publication_key = receipt.publication_key
                        res.record_iri = receipt.record_iri
                        receipts.append(receipt.to_json())
                        logger.log(stage=stage, alias=obj["object_id"],
                                   status="ok",
                                   hash=receipt.publication_key)
                    elif stage == "resolve":
                        stored = client.resolve(ns, obj["object_id"])
                        if stored.publication_key != res.publication_key:
                            raise ValueError("resolve key mismatch")
                        logger.log(stage=stage, alias=obj["object_id"],
                                   status="ok", hash=stored.content_sha256)
                    else:  # republish (idempotency check)
                        receipt2 = client.publish(ns, obj["object_id"],
                                                  record_uri, PROFILE,
                                                  PROFILE_VERSION, content,
                                                  envelope)
                        res.republish_identical = receipt2.republish_identical
                        receipts.append(receipt2.to_json())
                        if not receipt2.republish_identical:
                            raise ValueError("republish was not idempotent")
                        if receipt2.record_iri != res.record_iri:
                            raise ValueError("republish changed record IRI")
                        logger.log(stage=stage, alias=obj["object_id"],
                                   status="ok",
                                   hash=receipt2.publication_key)
                    res.stage_statuses.append(StageStatus(stage, "ok"))
                except Exception as exc:
                    code = ERROR_CODES[stage]
                    res.stage_statuses.append(
                        StageStatus(stage, "error", error_code=code))
                    errors.append(ErrorReceipt(
                        run_alias=run_alias, object_id=obj["object_id"],
                        stage=stage, error_code=code,
                        detail_hash=json_sha256({"detail": str(exc)})))
                    logger.log(stage=stage, alias=obj["object_id"],
                               status="error", error_code=code)
                    rest = STAGES[STAGES.index(stage) + 1:]
                    for s in rest:
                        res.stage_statuses.append(StageStatus(s, "skipped"))
                    failed = True
                    break
            if failed:
                continue

            logger.log(stage="runner", event="object_end",
                       alias=obj["object_id"], status="end",
                       duration_ms=int((time.monotonic() - t0) * 1000))

    if offline:
        with network_ban():
            _chain()
    else:
        _chain()

    # ---- exports (all hashed, all scanned) ---------------------------
    exit_code = 1 if errors else 0
    replay = replay_digest({
        f"object/{r.object_id}": json_sha256(r.core_dict()) for r in results
    } | {"bundle": bundle_manifest["bundle_digest"]})

    manifest = RunManifest(
        run_alias=run_alias,
        config=config,
        commit=bundle_manifest["repo_commit"],
        bundle_digest=bundle_manifest["bundle_digest"],
        lockfile_sha256=bundle_manifest["artifact_sha256"][
            "requirements.txt"],
        image_digest=None,
        profile_versions={
            k: v for k, v in bundle_manifest["artifact_sha256"].items()
            if k.startswith("profiles/")},
        forms_versions={
            k: v for k, v in bundle_manifest["artifact_sha256"].items()
            if k.startswith("shapes/")},
        stage_statuses=[s for r in results for s in r.stage_statuses],
        exit_code=exit_code,
        input_sha256={
            k: v for k, v in bundle_manifest["artifact_sha256"].items()
            if k.startswith("raw/")},
        replay_digest=replay,
    )

    exports = {
        "objects.json": {"objects": [r.to_json() for r in results]},
        "fdp_receipts.json": {"receipts": receipts},
        "error_receipts.json": {
            "receipts": [e.to_json() for e in errors]},
    }
    for name, doc in exports.items():
        path = out_dir / name
        path.write_bytes(jcs_bytes(doc))
        manifest.output_sha256[name] = json_sha256(doc)
    manifest.output_sha256["ledger.jsonl"] = json_sha256(
        {"lines": (out_dir / "ledger.jsonl").read_text("utf-8").splitlines()
         if (out_dir / "ledger.jsonl").exists() else []})
    (out_dir / "run_manifest.json").write_bytes(manifest.canonical_bytes())

    # Logger discipline: scan our own log and every export artifact.
    problems = scan_log_text(log_path.read_text("utf-8"))
    for name in (*exports, "run_manifest.json"):
        problems += scan_export_artifact(out_dir / name)
    if problems:
        raise RuntimeError(f"export/log scan failed: {problems[:5]}")

    logger.log(stage="runner", event="run_end", status="end", hash=replay)

    return RunResult(run_alias=run_alias, config=config, namespace=ns,
                     objects=results, error_receipts=errors,
                     manifest=manifest, out_dir=out_dir)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        prog="experiment.runner",
        description="Symmetric baseline/full experiment runner")
    ap.add_argument("--config", required=True, choices=sorted(TRANSFORMS))
    ap.add_argument("--run-alias", required=True,
                    help="pseudonymous alias, e.g. run-b1")
    ap.add_argument("--bundle-dir",
                    default=str(PROJECT_ROOT / "data/private/bundle"))
    ap.add_argument("--out-dir",
                    default=str(PROJECT_ROOT / "data/private/runs"))
    ap.add_argument("--object-id", action="append", dest="object_ids",
                    help="restrict to specific corpus object ids")
    ap.add_argument("--online", action="store_true",
                    help="disable the offline network ban (not measured)")
    args = ap.parse_args(argv)

    result = run(config=args.config, run_alias=args.run_alias,
                 bundle_dir=Path(args.bundle_dir), out_dir=Path(args.out_dir),
                 object_ids=args.object_ids, offline=not args.online)
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
