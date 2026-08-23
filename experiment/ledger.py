"""JSONL assertion ledger, frozen assertion universe and B/F metrics.

- The ledger lists ALL emitted checkable assertions of declared roles,
  including those absent from the universe (they count as FP).
- The universe is frozen BEFORE measurement: the complete set of atomic
  checkable assertions for the declared roles of each corpus object.
- Intention-to-process: a transform error on an object turns all its
  expected (universe) assertions into FN; validate/publish errors fail
  the corresponding stage but do not silently drop the object.
- Metrics: precision = TP/(TP+FP), recall = TP/(TP+FN); TP/FP/FN are
  published together with strata by configuration, source, role and
  provenance, plus macro aggregation over objects.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set

from .canon import jcs_bytes
from .model import Assertion

DECLARED_ROLES = {
    "title", "description", "identifier", "creator", "creator-name",
    "issued", "license", "access-rights", "language", "keyword",
    "theme", "distribution-accessurl", "distribution-format",
}


class LedgerWriter:
    """Append-only JSONL ledger; one canonical JSON object per line."""

    def __init__(self, path: Path, run_alias: str, config: str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.run_alias = run_alias
        self.config = config

    def append(self, assertion: Assertion) -> None:
        entry = assertion.to_json()
        entry["run"] = self.run_alias
        entry["config"] = self.config
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(jcs_bytes(entry).decode("utf-8") + "\n")

    def append_all(self, assertions: Iterable[Assertion]) -> int:
        n = 0
        for a in assertions:
            self.append(a)
            n += 1
        return n


def read_ledger(path: Path) -> List[dict]:
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                out.append(json.loads(line))
    return out


# --- universe ----------------------------------------------------------------

def universe_entry(assertion: Assertion, source: str) -> dict:
    return {
        "assertion_key": assertion.key(),
        "object_id": assertion.object_id,
        "role": assertion.role,
        "source": source,
    }


def freeze_universe(entries: List[dict], path: Path) -> str:
    """Write the frozen universe as canonical JSON; returns its sha256."""
    from .canon import json_sha256
    # Deduplicate identical expected assertions (a source record may carry
    # repeated values, e.g. duplicate keywords, which canonicalise to the
    # same assertion key); the universe is a set of expected assertions.
    seen: set = set()
    unique: List[dict] = []
    for e in entries:
        if e["assertion_key"] in seen:
            continue
        seen.add(e["assertion_key"])
        unique.append(e)
    entries_sorted = sorted(unique, key=lambda e: (e["object_id"],
                                                   e["role"],
                                                   e["assertion_key"]))
    doc = {"universe_version": "u1", "entries": entries_sorted}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(jcs_bytes(doc))
    return json_sha256(doc)


def load_universe(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


# --- metrics -----------------------------------------------------------------

def _rates(tp: int, fp: int, fn: int) -> dict:
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    f1 = None
    if precision is not None and recall is not None and (precision + recall):
        f1 = 2 * precision * recall / (precision + recall)
    return {"tp": tp, "fp": fp, "fn": fn,
            "precision": precision, "recall": recall, "f1": f1}


def compute_metrics(ledger_entries: List[dict], universe: dict,
                    object_sources: Dict[str, str],
                    transform_error_objects: Optional[Set[str]] = None) -> dict:
    """Score one configuration's ledger against the frozen universe."""
    errors = transform_error_objects or set()
    uni = {e["assertion_key"]: e for e in universe["entries"]}
    # Metrics are scoped to the universe records only: ledger entries for
    # objects outside the frozen universe stay in the operational denominator
    # of the run but are excluded from TP/FP/FN by design (plan section 4).
    scope_ids = {e["object_id"] for e in universe["entries"]}

    emitted_keys: Set[str] = set()
    tp_keys: Set[str] = set()
    fp_entries: List[dict] = []

    for e in ledger_entries:
        if e["role"] not in DECLARED_ROLES:
            continue  # not a checkable declared-role assertion
        if e["object_id"] not in scope_ids:
            continue  # outside the frozen universe scope
        if e["object_id"] in errors:
            # intention-to-process: an errored object emits nothing valid
            continue
        emitted_keys.add(e["assertion_key"])
        if e["assertion_key"] in uni:
            tp_keys.add(e["assertion_key"])
        else:
            fp_entries.append(e)  # declared role but outside universe -> FP

    fn_entries = [u for k, u in uni.items()
                  if k not in tp_keys and (u["object_id"] in errors
                                           or k not in emitted_keys)]

    overall = _rates(len(tp_keys), len(fp_entries), len(fn_entries))

    # strata
    def bucket():
        return {"tp": 0, "fp": 0, "fn": 0}

    strata = {"source": defaultdict(bucket), "role": defaultdict(bucket),
              "provenance": defaultdict(bucket)}

    for e in ledger_entries:
        if e["role"] not in DECLARED_ROLES or e["object_id"] in errors \
                or e["object_id"] not in scope_ids:
            continue
        kind = "tp" if e["assertion_key"] in uni else "fp"
        strata["source"][object_sources.get(e["object_id"], "?")][kind] += 1
        strata["role"][e["role"]][kind] += 1
        strata["provenance"][e["provenance"]][kind] += 1
    for u in fn_entries:
        strata["source"][u["source"]]["fn"] += 1
        strata["role"][u["role"]]["fn"] += 1
        # FN has no emitted provenance stratum by construction.

    strata_out = {
        dim: {k: _rates(v["tp"], v["fp"], v["fn"])
              for k, v in sorted(vals.items())}
        for dim, vals in strata.items()
    }

    # macro aggregation over objects
    per_object = defaultdict(bucket)
    for oid in scope_ids:
        per_object[oid]  # zero case: universe object with no emissions
    for e in ledger_entries:
        if e["role"] not in DECLARED_ROLES or e["object_id"] in errors \
                or e["object_id"] not in scope_ids:
            continue
        per_object[e["object_id"]]["tp" if e["assertion_key"] in uni
                                   else "fp"] += 1
    for u in fn_entries:
        per_object[u["object_id"]]["fn"] += 1

    precisions, recalls = [], []
    per_object_rates = {}
    for oid, c in sorted(per_object.items()):
        r = _rates(c["tp"], c["fp"], c["fn"])
        per_object_rates[oid] = r
        if r["precision"] is not None:
            precisions.append(r["precision"])
        if r["recall"] is not None:
            recalls.append(r["recall"])

    f1s = [v["f1"] for v in per_object_rates.values() if v["f1"] is not None]
    macro = {
        "precision": sum(precisions) / len(precisions) if precisions else None,
        "recall": sum(recalls) / len(recalls) if recalls else None,
        "f1": sum(f1s) / len(f1s) if f1s else None,
        "objects": per_object_rates,
    }

    return {"overall": overall, "strata": strata_out, "macro": macro}
