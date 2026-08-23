# Short-Scope Reproducible Experiment (`experiment/`)

This document describes the `experiment/` package: a self-contained, reproducible
short-scope pipeline for the baseline/full (B/F) comparison described in the RFC
"Preparing fdp_plus for a short reproducible experiment". It is independent of the
legacy `scripts/` pipeline, which is left untouched.

The short-scope run is a **technical check on a development-derived corpus**. It is
not an independent evaluation: the assertion universe is frozen from the full
configuration's expectations, so `full` recall is 1.0 by construction. The
meaningful figure is the baseline gap — the addressable, rule-attributed
enrichment delta.

## Pipeline

A single runner executes both configurations through a strictly symmetric
six-stage chain, each in its own clean namespace (`ns-baseline`, `ns-full`):

```
transform -> validate (common frozen forms) -> package -> publish -> resolve -> republish
```

- `baseline` transfers only explicitly present source values into DCAT 3
  ([experiment/transforms/baseline.py](experiment/transforms/baseline.py)).
- `full` adds RICo structural typing plus deterministic, addressable enrichment;
  every enriched assertion carries a `rule_id`
  ([experiment/transforms/full.py](experiment/transforms/full.py)).
- B/F comparison uses only the common frozen form set: fully named Core shapes
  ([shapes/experiment/core-named.shacl.ttl](shapes/experiment/core-named.shacl.ttl))
  and named FDP shapes
  ([shapes/experiment/fdp-named.shacl.ttl](shapes/experiment/fdp-named.shacl.ttl)).
  RI-AP/RICo extended and community forms run only as a diagnostic branch of
  `full` and never affect the comparative result
  ([experiment/shapes.py](experiment/shapes.py)).
- Distributions are sub-nodes of the object's single content graph
  (`.../object/{id}/distribution/0`); they are published inside the record and
  have no separate publication API call or receipt.

## Module map

| Module | Responsibility |
| --- | --- |
| [experiment/canon.py](experiment/canon.py) | JCS (RFC 8785), URDNA2015 N-Quads, SHA-256, time-free replay digest |
| [experiment/model.py](experiment/model.py) | Assertions, content graphs, envelopes, manifests, passports, receipts, revisions |
| [experiment/logging_allow.py](experiment/logging_allow.py) | Allowlist logger and secret/default scanners for logs and export artifacts |
| [experiment/shapes.py](experiment/shapes.py) | Frozen common/diagnostic form sets, constraint registry, exact violation pairs, mutation fixtures |
| [experiment/transforms/](experiment/transforms/) | Symmetric baseline/full transforms, no defaults, rule-attributed enrichment |
| [experiment/ledger.py](experiment/ledger.py) | JSONL assertion ledger, frozen universe, TP/FP/FN with strata and macro aggregation |
| [experiment/fdp_client.py](experiment/fdp_client.py) | Publication contract: content-keyed idempotent republish, revisions without URI change, local and HTTP backends |
| [experiment/package.py](experiment/package.py) | Service-only envelope construction and cleanliness assertion |
| [experiment/bootstrap.py](experiment/bootstrap.py) | One-time hashed replay bundle (raw records, source passports, profiles, forms, lockfile, corpus) |
| [experiment/replay.py](experiment/replay.py) | Socket-level network ban for offline replay |
| [experiment/runner.py](experiment/runner.py) | Six-stage CLI runner, error receipts, run manifest, hashed and scanned exports |
| [experiment/fixtures.py](experiment/fixtures.py) | Eight frozen pre-conformant, source-supported Core mutation fixtures |
| [experiment/gate.py](experiment/gate.py) | Six-check feasibility gate with a canonical report |
| [experiment/measure.py](experiment/measure.py) | Full measurement: universe freeze, measured B/F run, offline replay repeats, warmed timing, canonical report |

## How to run

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest tests/ -q          # unit and integration tests
.venv/bin/python -m experiment.gate           # feasibility gate (6 checks)
.venv/bin/python -m experiment.measure        # full measurement pipeline
.venv/bin/python -m experiment.runner --config baseline --out data/private/run-b  # single run
```

`bootstrap` builds `data/private/bundle` once from the repository snapshot in
`data/source`; measured runs and replay repeats read only the bundle under a
socket-level network ban. Each of the 20 corpus IDs is processed under
intention-to-process: a transform error yields FN for the object's expected
assertions, a validate/publish error fails that stage; the runner exits non-zero
and stores an error receipt with a hashed detail.

## Acceptance criteria mapping

| RFC criterion | Where enforced / verified |
| --- | --- |
| B/F run the identical six-stage chain in separate clean namespaces | [runner.py](experiment/runner.py); `tests/test_runner.py` |
| Every ID gets a result or an error receipt | runner error receipts (E-codes, detail hash); `tests/test_runner.py` |
| All exported artifacts are hashed | export hashing in [runner.py](experiment/runner.py), [gate.py](experiment/gate.py), [measure.py](experiment/measure.py) |
| No defaults or secrets in exports/logs | `technical-default` marker confined to `data/private/`; scanners in [logging_allow.py](experiment/logging_allow.py); publish-side rejection in [fdp_client.py](experiment/fdp_client.py) |
| Replay digest identical across repeats | time/alias-free digest in [canon.py](experiment/canon.py); two offline repeats in [measure.py](experiment/measure.py) |
| Only pre-conformant, source-supported Core fixtures yield claimed pairs | [fixtures.py](experiment/fixtures.py) (source-support and pre-conformance are enforced, not assumed) |
| Republish creates no duplicates | content-keyed idempotent republish in [fdp_client.py](experiment/fdp_client.py); revision without URI change on content change |
| Distributions have no separate API/receipt | distributions are content-graph sub-nodes ([transforms/base.py](experiment/transforms/base.py)); publication is one record per object |
| TP/FP/FN, strata, macro; warmed repeats | [ledger.py](experiment/ledger.py) metrics (overall, source/role/provenance strata, macro); [measure.py](experiment/measure.py): 2 offline replay repeats plus 1 warm-up and 3 warmed timed runs per configuration |

## Researcher decisions (defaults proposed, to be confirmed)

These are marked as researcher decisions in the RFC and are shipped here as
explicit, changeable defaults:

1. **Corpus freeze.** `experiment/config/corpus.json` holds 20 IDs (first 10
   sorted Zenodo + first 10 sorted DataCite records present in the repository
   snapshot) with `corpus_version = "c1-DRAFT"`. The researcher freezes the
   final corpus and version before the measured run.
2. **Acceptance pair set.** Suggested Core shape IRIs for the fixture-backed
   acceptance set: `Dataset-identifier`, `Dataset-title`, `Dataset-license`
   (all eight frozen fixtures are provided; the gate checks one canonical pair).
3. **RawRecord retention.** Raw records and passports live only under
   `data/private/` (gitignored); retention period is the researcher's call.

## Known caveats

- Source passports record `retrieved_at = "unknown"` and
  `acquisition_mode = "legacy-repository-snapshot"`: the raw records were
  inherited from the repository snapshot, not re-fetched.
- The publication contract is verified against the local FDP emulator
  ([fdp_client.py](experiment/fdp_client.py)); the HTTP backend is
  API-compatible with the real FAIR Data Point but was not exercised against a
  live instance in this scope.
- `full` recall = 1.0 is by construction (universe frozen from full-config
  expectations on a development-derived corpus); only the baseline gap is
  informative.
