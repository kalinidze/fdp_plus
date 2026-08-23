import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiment.fixtures import FIXTURE_SPECS, build_core_fixtures, \
    run_all_fixtures
from experiment.gate import GATE_IDS, feasibility_gate
from experiment.shapes import ShapeFreezeError


# ---------------------------------------------------------------- fixtures

def test_eight_fixtures_built_and_preconformant():
    fixtures = build_core_fixtures()
    assert len(fixtures) == 24
    assert len({f.fixture_id for f in fixtures}) == 24
    # spec sanity: only the eight frozen source-supported universe records
    assert {s[1] for s in FIXTURE_SPECS} == {
        "obj-z02", "obj-z04", "obj-z05", "obj-z06",
        "obj-d01", "obj-d02", "obj-d03", "obj-d04"}


def test_all_fixtures_trigger_exact_registered_pair():
    receipts = run_all_fixtures()
    assert len(receipts) == 24
    for r in receipts:
        assert r.pre_mutation_conformant, r.fixture_id
        assert r.expected_pair_matched, r.fixture_id
        assert r.source_shape.startswith("https://w3id.org/riap/shapes/core#")
        assert r.source_constraint_component.endswith(
            "MinCountConstraintComponent")
        assert r.constraint_id and r.constraint_id.startswith("core-")


def test_fixture_source_support_is_enforced():
    from experiment.fixtures import _assert_source_supported
    with pytest.raises(ShapeFreezeError, match="does not support"):
        _assert_source_supported({"metadata": {"title": "t"}}, "obj-x")


# ---------------------------------------------------------------- gate

def test_feasibility_gate_green(tmp_path):
    report = feasibility_gate(tmp_path)
    assert report["passed"], json.dumps(report, indent=2)[:2000]

    checks = report["checks"]
    assert set(checks) == {"clean_build", "bundle", "offline_bf",
                           "core_pair", "logger_scan", "publish_cycle"}
    assert checks["bundle"]["gate_ids"] == list(GATE_IDS)
    assert checks["offline_bf"]["baseline_exit"] == 0
    assert checks["offline_bf"]["full_exit"] == 0
    assert checks["core_pair"]["pair"][0] == \
        "https://w3id.org/riap/shapes/core#DatasetLicensePS"
    assert all(checks["core_pair"]["all_fixtures"].values())
    assert checks["logger_scan"]["problems"] == []
    # report is exported canonically
    doc = json.loads((tmp_path / "gate_report.json").read_text("utf-8"))
    assert doc["passed"] is True
