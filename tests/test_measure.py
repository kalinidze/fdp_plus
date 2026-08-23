import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiment.measure import measure


def test_measurement_pipeline_end_to_end(tmp_path):
    report = measure(tmp_path, repeats=1, warmed=1)

    assert report["symmetric"] is True
    assert report["corpus_size"] == 20
    assert report["universe_size"] > 0
    assert len(report["universe_sha256"]) == 64

    for config in ("baseline", "full"):
        cfg = report["configs"][config]
        assert cfg["exit_code"] == 0
        assert cfg["error_receipts"] == 0
        assert cfg["replay_reproducible"], config
        assert cfg["republish_identical_all"], config
        assert len(cfg["warmed_durations_ms"]) == 1
        assert all(d > 0 for d in cfg["warmed_durations_ms"])

        m = cfg["metrics"]
        # no defaults means no out-of-universe declared assertions
        assert m["overall"]["fp"] == 0
        assert m["overall"]["precision"] == 1.0
        assert set(m["strata"]) == {"source", "role", "provenance"}
        assert set(m["strata"]["source"]) == {"datacite", "zenodo"}
        assert len(m["macro"]["objects"]) == 20

    b = report["configs"]["baseline"]["metrics"]["overall"]
    f = report["configs"]["full"]["metrics"]["overall"]
    # universe is frozen from full expectations: full recall is 1.0 by
    # construction (technical check, not an independent evaluation);
    # the baseline gap equals the addressable rule enrichment delta.
    assert f["recall"] == 1.0 and f["fn"] == 0
    assert b["recall"] < 1.0 and b["fn"] > 0
    assert b["tp"] + b["fn"] == f["tp"]

    # baseline emits no rule-provenance assertions at all
    assert "rule" not in report["configs"]["baseline"][
        "metrics"]["strata"]["provenance"]
    assert "rule" in report["configs"]["full"][
        "metrics"]["strata"]["provenance"]

    # canonical report exists and is valid JSON
    doc = json.loads((tmp_path / "measurement_report.json")
                     .read_text("utf-8"))
    assert doc["symmetric"] is True
