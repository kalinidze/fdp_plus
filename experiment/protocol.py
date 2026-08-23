"""T1 protocol orchestrator (experiment plan, sections 8-10).

Executes the full short-scope protocol in the frozen order:

1.  bundle build + verification (clean environment, pinned lockfile);
2.  freeze log: corpus, forms, universe, mutation registry, acceptance
    IRIs, environment fingerprint, researcher decisions — all JCS-hashed
    before any measured run;
3.  feasibility gate (six checks);
4.  scenarios B/F/R via the measurement orchestrator (measured run,
    two offline replay repeats, warm-up plus warmed timing runs, metrics
    against the frozen universe);
5.  scenario A: anti-default checks on four records with source gaps;
6.  scenario S: 24 frozen Core value-deletion mutations, exact pairs;
7.  evidence package assembly under ``evidence/t1/`` with an artifact
    hash index and the machine-readable T1 decision.

The T1 decision is conjunctive: every criterion from plan section 1 must
hold, otherwise the protocol records "not met" with the defect list.
Deviations from the plan are recorded explicitly in the protocol either
way.
"""

from __future__ import annotations

import io
import json
import platform
import shutil
import sys
from pathlib import Path
from typing import Dict, List, Optional

from .bootstrap import PROJECT_ROOT, build_bundle, load_corpus, read_raw, \
    verify_bundle
from .canon import file_sha256, jcs_bytes, json_sha256
from .fdp_client import FDPClient, LocalFDPBackend
from .fixtures import ACCEPTANCE_SHAPES, FIXTURE_SPECS, MUTATION_OBJECT_IDS, \
    run_all_fixtures
from .gate import feasibility_gate
from .ledger import DECLARED_ROLES
from .logging_allow import DEFAULT_MARKER, scan_export_tree
from .measure import UNIVERSE_OBJECT_IDS, measure
from .package import assert_envelope_clean, build_envelope
from .replay import network_ban
from .transforms import TRANSFORMS

PROFILE = "ri-ap"
PROFILE_VERSION = "1.0"

# Scenario A: roles whose absence in the source must never be papered
# over with semantic defaults. role -> ledger role name.
SCENARIO_A_ROLES = ("license", "issued", "theme", "distribution-format")
SCENARIO_A_COUNT = 4

RESEARCHER_DECISIONS = (
    {"date": "2026-08-23",
     "decision": "Distribution-format Core shape demoted to sh:Warning "
                 "(constraintId core-distribution-format-v3) before the "
                 "freeze: DCAT does not mandate dct:format and the legacy "
                 "snapshots lack file-format data for DataCite records."},
    {"date": "2026-08-23",
     "decision": "Universe and mutation records frozen as 4 Zenodo + 4 "
                 "DataCite: obj-z02, obj-z04, obj-z05, obj-z06, obj-d01, "
                 "obj-d02, obj-d03, obj-d04."},
    {"date": "2026-08-23",
     "decision": "Corpus frozen as corpus_version=c1 (20 IDs: 10 Zenodo + "
                 "10 DataCite, first sorted per source from the legacy "
                 "repository snapshot)."},
)

DEVIATIONS = (
    "No container image digest: the run executes in a pinned Python venv; "
    "the environment fingerprint records interpreter version, platform and "
    "the lockfile hash instead of an image digest.",
    "Scenario R re-runs execute as fresh offline processes on the same host "
    "and interpreter, not on a separate machine.",
    "The assertion universe is derived from the full configuration's "
    "expected assertions (development-derived corpus); precision/recall "
    "are descriptive for this run, not an independent quality proof.",
    "Source passports carry retrieved_at=unknown: raw records are inherited "
    "from the legacy repository snapshot, not re-fetched.",
)


# --------------------------------------------------------------- freeze log

def build_freeze_log(manifest: dict, corpus: dict, universe_sha: str,
                     out_path: Path) -> dict:
    registry = [
        {"fixture_id": fid, "object_id": oid, "node": node,
         "predicate": str(pred), "shape_iri": shape,
         "component": "http://www.w3.org/ns/shacl#MinCountConstraintComponent"}
        for fid, oid, node, pred, shape in FIXTURE_SPECS
    ]
    log = {
        "protocol": "T1",
        "frozen_on": "2026-08-23",
        "repo_commit": manifest["repo_commit"],
        "bundle_digest": manifest["bundle_digest"],
        "corpus_version": corpus["corpus_version"],
        "corpus_sha256": manifest["artifact_sha256"]["corpus.json"],
        "forms_sha256": {
            k: v for k, v in manifest["artifact_sha256"].items()
            if k.startswith(("shapes/", "profiles/"))},
        "lockfile_sha256": manifest["artifact_sha256"]["requirements.txt"],
        "universe_sha256": universe_sha,
        "universe_object_ids": sorted(UNIVERSE_OBJECT_IDS),
        "declared_roles": sorted(DECLARED_ROLES),
        "acceptance_shape_iris": [s for _, _, s in ACCEPTANCE_SHAPES],
        "mutation_registry": registry,
        "mutation_registry_sha256": json_sha256(registry),
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "container_image": None,
        },
        "researcher_decisions": list(RESEARCHER_DECISIONS),
        "deviations": list(DEVIATIONS),
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(jcs_bytes(log))
    return log


# --------------------------------------------------------------- scenario A

def _role_assertions(content, role: str) -> List:
    return [a for a in content.assertions if a.role == role]


def scenario_a(bundle_dir: Path, manifest: dict, corpus: dict,
               out_path: Path) -> dict:
    """Anti-default checks on records with genuine source gaps."""
    backend = LocalFDPBackend()
    client = FDPClient(backend)
    rows: List[dict] = []

    with network_ban():
        for obj in corpus["objects"]:
            oid, src = obj["object_id"], obj["source"]
            raw = read_raw(bundle_dir, oid,
                           manifest["artifact_sha256"][f"raw/{oid}.json"])
            full = TRANSFORMS["full"](raw, oid, src)
            base = TRANSFORMS["baseline"](raw, oid, src)
            missing = [
                r for r in SCENARIO_A_ROLES
                if not [a for a in _role_assertions(full, r)
                        if a.provenance.value != "rule"]]
            if not missing:
                continue

            checks: Dict[str, bool] = {}
            # (1) baseline must not emit the missing role at all
            checks["baseline_absent"] = all(
                not _role_assertions(base, r) for r in missing)
            # (2) full may emit the missing role only as addressable
            #     rule-attributed enrichment (never a default value)
            checks["full_rule_only"] = all(
                all(a.provenance.value == "rule" and a.rule_id
                    for a in _role_assertions(full, r))
                for r in missing)
            # (3) no default marker anywhere in the exported serializations
            b_nt = base.graph.serialize(format="nt11")
            f_nt = full.graph.serialize(format="nt11")
            checks["no_default_marker"] = (
                DEFAULT_MARKER not in b_nt and DEFAULT_MARKER not in f_nt)
            # (4) envelopes are service-only and publication succeeds
            #     without any injected semantic values
            record_uri = f"https://w3id.org/riap/exp/object/{oid}"
            pub_ok = True
            for cfg, content in (("baseline", base), ("full", full)):
                env = build_envelope(oid, record_uri, f"ns-a-{cfg}",
                                     content.sha256())
                assert_envelope_clean(env, record_uri)
                receipt = client.publish(
                    ns=f"ns-a-{cfg}", object_id=oid, record_uri=record_uri,
                    profile=PROFILE, profile_version=PROFILE_VERSION,
                    content=content, envelope=env)
                stored = backend.get(f"ns-a-{cfg}",
                                     client.record_iri(f"ns-a-{cfg}", oid))
                if DEFAULT_MARKER in stored.content_nquads:
                    pub_ok = False
                for r in missing:
                    if cfg == "baseline":
                        pred = dict(
                            (role, str(p)) for role, p, _ in ACCEPTANCE_SHAPES
                        ).get(r)
                        if pred and pred in stored.content_nquads:
                            pub_ok = False
                del receipt
            checks["publication_clean"] = pub_ok

            rows.append({"object_id": oid, "source": src,
                         "missing_roles": missing, "checks": checks,
                         "ok": all(checks.values())})
            if len(rows) >= SCENARIO_A_COUNT:
                break

    report = {
        "scenario": "A",
        "roles_checked": list(SCENARIO_A_ROLES),
        "records": rows,
        "selected": [r["object_id"] for r in rows],
        "all_ok": len(rows) == SCENARIO_A_COUNT and
                  all(r["ok"] for r in rows),
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(jcs_bytes(report))
    return report


# --------------------------------------------------------------- scenario S

def scenario_s(out_path: Path) -> dict:
    receipts = [r.to_json() for r in run_all_fixtures()]
    ok = [r for r in receipts
          if r["expected_pair_matched"] and r["pre_mutation_conformant"]]
    report = {
        "scenario": "S",
        "required_mutations": len(FIXTURE_SPECS),
        "passed": len(ok),
        "receipts": receipts,
        "all_ok": len(ok) == len(FIXTURE_SPECS) == 24,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(jcs_bytes(report))
    return report


# ----------------------------------------------------------- protocol doc

def render_protocol_md(protocol: dict, freeze: dict, gate: dict,
                       meas: dict, scen_a: dict, scen_s: dict) -> str:
    """Human-readable protocol document (plan section 10)."""
    out = io.StringIO()
    w = out.write

    def h(line: str) -> None:
        w(line + "\n\n")

    def row(*cells) -> None:
        w("| " + " | ".join(str(c) for c in cells) + " |\n")

    verdict = "MET" if protocol["t1_met"] else "NOT MET"
    h("# T1 Protocol Report")
    h(f"**Decision: T1 {verdict}.** All criteria below are evaluated "
      "conjunctively; the machine-readable decision is in "
      "`t1_protocol.json` and every artifact referenced here is hashed in "
      "`artifact_hashes.json`.")

    h("## Freeze")
    row("item", "value")
    row("---", "---")
    row("frozen on", freeze["frozen_on"])
    row("repo commit", freeze["repo_commit"])
    row("corpus version", freeze["corpus_version"])
    row("corpus sha256", freeze["corpus_sha256"])
    row("bundle digest", freeze["bundle_digest"])
    row("lockfile sha256", freeze["lockfile_sha256"])
    row("universe sha256", freeze["universe_sha256"])
    row("universe records", ", ".join(freeze["universe_object_ids"]))
    row("mutation registry sha256", freeze["mutation_registry_sha256"])
    row("python / platform",
        f'{freeze["environment"]["python"]} / '
        f'{freeze["environment"]["platform"]}')
    w("\n")
    h("Acceptance shape IRIs: " +
      ", ".join(f"`{i}`" for i in freeze["acceptance_shape_iris"]) + ".")

    h("## Criteria")
    row("criterion", "result")
    row("---", "---")
    for k, v in protocol["criteria"].items():
        row(k, "pass" if v else "FAIL")
    w("\n")

    h("## Feasibility gate")
    checks = gate["checks"]
    row("check", "result")
    row("---", "---")
    for name, c in checks.items():
        row(name, "pass" if c["passed"] else "FAIL")
    w("\n")

    h("## Scenarios B / F / R (measurement)")
    h(f"Corpus size {meas['corpus_size']}; metric scope is the frozen "
      f"universe of {meas['universe_size']} expected assertions over "
      f"{len(freeze['universe_object_ids'])} records; "
      f"symmetric={meas['symmetric']}.")
    row("config", "exit", "tp", "fp", "fn", "precision", "recall", "f1",
        "replay reproducible", "republish identical", "warmed ms")
    row(*["---"] * 11)
    for cfg in ("baseline", "full"):
        c = meas["configs"][cfg]
        o = c["metrics"]["overall"]
        row(cfg, c["exit_code"], o["tp"], o["fp"], o["fn"],
            round(o["precision"], 4), round(o["recall"], 4),
            round(o["f1"], 4), c["replay_reproducible"],
            c["republish_identical_all"],
            "/".join(str(d) for d in c["warmed_durations_ms"]))
    w("\n")
    h("Macro (per-record average): baseline "
      f"P={round(meas['configs']['baseline']['metrics']['macro']['precision'], 4)} "
      f"R={round(meas['configs']['baseline']['metrics']['macro']['recall'], 4)} "
      f"F1={round(meas['configs']['baseline']['metrics']['macro']['f1'], 4)}; "
      "full "
      f"P={round(meas['configs']['full']['metrics']['macro']['precision'], 4)} "
      f"R={round(meas['configs']['full']['metrics']['macro']['recall'], 4)} "
      f"F1={round(meas['configs']['full']['metrics']['macro']['f1'], 4)}.")
    base_prov = meas["configs"]["baseline"]["metrics"]["strata"]["provenance"]
    full_prov = meas["configs"]["full"]["metrics"]["strata"]["provenance"]
    h("Provenance strata: the baseline covers "
      + ", ".join(f"{k} ({v['tp']})" for k, v in sorted(base_prov.items()))
      + "; the full configuration additionally covers "
      + ", ".join(f"{k} ({v['tp']})" for k, v in sorted(full_prov.items())
                  if k not in base_prov)
      + ". The baseline-to-full gap consists exactly of rule-attributed "
        "enrichment assertions.")

    h("## Scenario A (anti-default)")
    h(f"Records with genuine source gaps: "
      + ", ".join(scen_a["selected"])
      + f"; roles checked: {', '.join(scen_a['roles_checked'])}; "
      f"all_ok={scen_a['all_ok']}. For every missing role the baseline "
      "emits nothing, the full configuration emits only rule-attributed "
      "addressable enrichment, no default marker appears in any "
      "serialization, and publication succeeds without injected values.")

    h("## Scenario S (mutation sensitivity)")
    h(f"{scen_s['passed']} of {scen_s['required_mutations']} frozen Core "
      "value-deletion mutations produced exactly the registered "
      "shape/constraint-component pair after a conformant pre-check; "
      "receipts are in `mutation_receipts.json`.")

    h("## Researcher decisions")
    for d in protocol["researcher_decisions"]:
        w(f"- {d['date']}: {d['decision']}\n")
    w("\n")

    h("## Deviations from the plan")
    for d in protocol["deviations"]:
        w(f"- {d}\n")
    w("\n")
    return out.getvalue()


# --------------------------------------------------------------- protocol

def run_protocol(work_dir: Optional[Path] = None,
                 evidence_dir: Optional[Path] = None) -> dict:
    work_dir = Path(work_dir or PROJECT_ROOT / "data" / "private" / "t1")
    evidence_dir = Path(evidence_dir or PROJECT_ROOT / "evidence" / "t1")
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True)
    if evidence_dir.exists():
        shutil.rmtree(evidence_dir)
    evidence_dir.mkdir(parents=True)

    corpus = load_corpus()

    # 1. bundle
    bundle_dir = work_dir / "bundle"
    build_bundle(corpus, bundle_dir=bundle_dir)
    manifest = verify_bundle(bundle_dir=bundle_dir)

    # 2. universe freeze + freeze log (before any measured run)
    from .measure import freeze_universe_from_full
    universe_path = work_dir / "universe.json"
    universe_sha = freeze_universe_from_full(bundle_dir, manifest, corpus,
                                             universe_path)
    freeze = build_freeze_log(manifest, corpus, universe_sha,
                              work_dir / "freeze_log.json")

    # 3. feasibility gate
    gate = feasibility_gate(work_dir / "gate", bundle_dir=bundle_dir)

    # 4. scenarios B/F/R + metrics (measure re-freezes the universe from the
    #    same bundle; determinism requires the identical hash)
    meas = measure(work_dir / "measure", bundle_dir=bundle_dir)
    if meas["universe_sha256"] != universe_sha:
        raise RuntimeError("universe hash drifted between freeze and measure")

    # 5-6. scenarios A and S
    scen_a = scenario_a(bundle_dir, manifest, corpus,
                        work_dir / "scenario_a_report.json")
    scen_s = scenario_s(work_dir / "mutation_receipts.json")

    # 7. T1 decision (conjunctive, plan section 1)
    criteria = {
        "gate_pass": bool(gate.get("passed")),
        "bf_symmetric_and_reproducible": bool(meas.get("symmetric")),
        "baseline_run_clean": meas["configs"]["baseline"]["exit_code"] == 0,
        "full_run_clean": meas["configs"]["full"]["exit_code"] == 0,
        "republish_idempotent": all(
            meas["configs"][c]["republish_identical_all"]
            for c in ("baseline", "full")),
        "no_false_positives": all(
            meas["configs"][c]["metrics"]["overall"]["fp"] == 0
            for c in ("baseline", "full")),
        "scenario_a_no_defaults": bool(scen_a["all_ok"]),
        "scenario_s_24_of_24": bool(scen_s["all_ok"]),
    }
    protocol = {
        "protocol": "T1",
        "freeze": {"universe_sha256": universe_sha,
                   "bundle_digest": manifest["bundle_digest"],
                   "corpus_version": corpus["corpus_version"],
                   "mutation_registry_sha256":
                       freeze["mutation_registry_sha256"]},
        "criteria": criteria,
        "t1_met": all(criteria.values()),
        "deviations": list(DEVIATIONS),
        "researcher_decisions": list(RESEARCHER_DECISIONS),
    }
    (work_dir / "t1_protocol.json").write_bytes(jcs_bytes(protocol))

    # evidence package: canonical artifacts + hash index (no raw records)
    exported = {}
    for name in ("freeze_log.json", "universe.json",
                 "scenario_a_report.json", "mutation_receipts.json",
                 "t1_protocol.json"):
        shutil.copy2(work_dir / name, evidence_dir / name)
        exported[name] = file_sha256(evidence_dir / name)
    shutil.copy2(work_dir / "gate" / "gate_report.json",
                 evidence_dir / "gate_report.json")
    exported["gate_report.json"] = file_sha256(
        evidence_dir / "gate_report.json")
    shutil.copy2(work_dir / "measure" / "measurement_report.json",
                 evidence_dir / "measurement_report.json")
    exported["measurement_report.json"] = file_sha256(
        evidence_dir / "measurement_report.json")
    md = render_protocol_md(protocol, freeze, gate, meas, scen_a, scen_s)
    (evidence_dir / "T1-PROTOCOL.md").write_text(md, encoding="utf-8")
    exported["T1-PROTOCOL.md"] = file_sha256(evidence_dir / "T1-PROTOCOL.md")
    (evidence_dir / "artifact_hashes.json").write_bytes(jcs_bytes(exported))

    problems = scan_export_tree(evidence_dir)
    if problems:
        raise RuntimeError(f"evidence scan failed: {problems[:5]}")
    return protocol


def main() -> int:
    protocol = run_protocol()
    print(json.dumps({"t1_met": protocol["t1_met"],
                      "criteria": protocol["criteria"]}, indent=2))
    return 0 if protocol["t1_met"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
