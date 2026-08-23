# T1 Protocol Report

**Decision: T1 MET.** All criteria below are evaluated conjunctively; the machine-readable decision is in `t1_protocol.json` and every artifact referenced here is hashed in `artifact_hashes.json`.

## Freeze

| item | value |
| --- | --- |
| frozen on | 2026-08-23 |
| repo commit | 9df25aa8196b42f51db191f75220e4d6bdb51f9a |
| corpus version | c1 |
| corpus sha256 | 614cac7a1de6fd41a0395ead718b55b73a02cc5a49e293f3a7722e06cdefa0f9 |
| bundle digest | 4571d4011d10e851907a93b5c168adea3ff1489ec1b9674a5c2633a785f26437 |
| lockfile sha256 | b3036825676a466d56bd607f0340d64be0b83646884547c6337dd97b8b19530c |
| universe sha256 | 5d8c4ff6bd390ab27a45939ed50a00772ef50a46682c3adcc413f5688055c97c |
| universe records | obj-d01, obj-d02, obj-d03, obj-d04, obj-z02, obj-z04, obj-z05, obj-z06 |
| mutation registry sha256 | c37a6404c42db4e62d9206c2da47b446505b718deebad6d0040fdb652dc2d48f |
| python / platform | 3.14.3 / Linux-6.1.155+-x86_64-with-glibc2.43 |

Acceptance shape IRIs: `https://w3id.org/riap/shapes/core#DatasetIdentifierPS`, `https://w3id.org/riap/shapes/core#DatasetTitlePS`, `https://w3id.org/riap/shapes/core#DatasetLicensePS`.

## Criteria

| criterion | result |
| --- | --- |
| gate_pass | pass |
| bf_symmetric_and_reproducible | pass |
| baseline_run_clean | pass |
| full_run_clean | pass |
| republish_idempotent | pass |
| no_false_positives | pass |
| scenario_a_no_defaults | pass |
| scenario_s_24_of_24 | pass |

## Feasibility gate

| check | result |
| --- | --- |
| clean_build | pass |
| bundle | pass |
| offline_bf | pass |
| core_pair | pass |
| logger_scan | pass |
| publish_cycle | pass |

## Scenarios B / F / R (measurement)

Corpus size 20; metric scope is the frozen universe of 157 expected assertions over 8 records; symmetric=True.

| config | exit | tp | fp | fn | precision | recall | f1 | replay reproducible | republish identical | warmed ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| baseline | 0 | 145 | 0 | 12 | 1.0 | 0.9236 | 0.9603 | True | True | 198/197/213 |
| full | 0 | 157 | 0 | 0 | 1.0 | 1.0 | 1.0 | True | True | 442/440/432 |

Macro (per-record average): baseline P=1.0 R=0.9031 F1=0.9485; full P=1.0 R=1.0 F1=1.0.

Provenance strata: the baseline covers normalization (18), source (129); the full configuration additionally covers rule (12). The baseline-to-full gap consists exactly of rule-attributed enrichment assertions.

## Scenario A (anti-default)

Records with genuine source gaps: obj-z01, obj-z02, obj-z03, obj-z04; roles checked: license, issued, theme, distribution-format; all_ok=True. For every missing role the baseline emits nothing, the full configuration emits only rule-attributed addressable enrichment, no default marker appears in any serialization, and publication succeeds without injected values.

## Scenario S (mutation sensitivity)

24 of 24 frozen Core value-deletion mutations produced exactly the registered shape/constraint-component pair after a conformant pre-check; receipts are in `mutation_receipts.json`.

## Researcher decisions

- 2026-08-23: Distribution-format Core shape demoted to sh:Warning (constraintId core-distribution-format-v3) before the freeze: DCAT does not mandate dct:format and the legacy snapshots lack file-format data for DataCite records.
- 2026-08-23: Universe and mutation records frozen as 4 Zenodo + 4 DataCite: obj-z02, obj-z04, obj-z05, obj-z06, obj-d01, obj-d02, obj-d03, obj-d04.
- 2026-08-23: Corpus frozen as corpus_version=c1 (20 IDs: 10 Zenodo + 10 DataCite, first sorted per source from the legacy repository snapshot).

## Deviations from the plan

- No container image digest: the run executes in a pinned Python venv; the environment fingerprint records interpreter version, platform and the lockfile hash instead of an image digest.
- Scenario R re-runs execute as fresh offline processes on the same host and interpreter, not on a separate machine.
- The assertion universe is derived from the full configuration's expected assertions (development-derived corpus); precision/recall are descriptive for this run, not an independent quality proof.
- Source passports carry retrieved_at=unknown: raw records are inherited from the legacy repository snapshot, not re-fetched.

