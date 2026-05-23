"""
RI-AP SHACL Validation Script
Validates RDF data against tiered SHACL shapes:
  Core (sh:Violation) -> Extended (sh:Warning) -> FDP (optional) -> Community (optional)
Produces tiered conformance reports in human-readable or JSON format.
"""

import sys
import json
from pathlib import Path
from dataclasses import dataclass, field, asdict

from rdflib import Graph, Namespace, URIRef, Literal
from pyshacl import validate

SH = Namespace("http://www.w3.org/ns/shacl#")

PROJECT_ROOT = Path(__file__).parent.parent
CORE_SHAPES = PROJECT_ROOT / "shapes" / "ri-ap-core.shacl.ttl"
EXTENDED_SHAPES = PROJECT_ROOT / "shapes" / "ri-ap-extended.shacl.ttl"
FDP_SHAPES = PROJECT_ROOT / "shapes" / "ri-ap-fdp.shacl.ttl"


@dataclass
class TierResult:
    tier: str
    conforms: bool
    violations: int = 0
    warnings: int = 0
    infos: int = 0
    details: list = field(default_factory=list)


def count_results_by_severity(results_graph: Graph) -> dict:
    """Count validation results by severity level."""
    counts = {"violation": 0, "warning": 0, "info": 0}
    details = []

    for result in results_graph.subjects(
        URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type"),
        SH.ValidationResult,
    ):
        severity = results_graph.value(result, SH.resultSeverity)
        focus = results_graph.value(result, SH.focusNode)
        path = results_graph.value(result, SH.resultPath)
        message = results_graph.value(result, SH.resultMessage)
        source = results_graph.value(result, SH.sourceConstraintComponent)

        sev_str = str(severity).split("#")[-1].lower() if severity else "violation"
        if sev_str in counts:
            counts[sev_str] += 1
        else:
            counts["violation"] += 1

        details.append({
            "severity": sev_str,
            "focus": str(focus) if focus else None,
            "path": str(path) if path else None,
            "message": str(message) if message else None,
        })

    return counts, details


def validate_tier(data_graph: Graph, shapes_path: Path, tier_name: str) -> TierResult:
    """Validate data against a SHACL shapes file and return tier result."""
    shapes_graph = Graph()
    shapes_graph.parse(str(shapes_path), format="turtle")

    conforms, results_graph, results_text = validate(
        data_graph,
        shacl_graph=shapes_graph,
        inference="none",
        abort_on_first=False,
        allow_infos=True,
        allow_warnings=True,
    )

    counts, details = count_results_by_severity(results_graph)

    return TierResult(
        tier=tier_name,
        conforms=conforms,
        violations=counts["violation"],
        warnings=counts["warning"],
        infos=counts["info"],
        details=details,
    )


def validate_file(
    data_path: Path,
    community_shapes: Path = None,
    fdp: bool = False,
) -> dict:
    """Run full tiered validation on a data file."""
    data_graph = Graph()
    data_graph.parse(str(data_path), format="turtle")
    triple_count = len(data_graph)

    results = {}

    # Core tier (mandatory)
    core_result = validate_tier(data_graph, CORE_SHAPES, "Core")
    results["core"] = core_result

    # Extended tier (recommended)
    extended_result = validate_tier(data_graph, EXTENDED_SHAPES, "Extended")
    results["extended"] = extended_result

    # FDP tier (optional, for FDP deployment)
    if fdp and FDP_SHAPES.exists():
        fdp_result = validate_tier(data_graph, FDP_SHAPES, "FDP")
        results["fdp"] = fdp_result

    # Community tier (optional, domain-specific)
    if community_shapes and community_shapes.exists():
        community_result = validate_tier(data_graph, community_shapes, "Community")
        results["community"] = community_result

    return {
        "file": str(data_path),
        "triples": triple_count,
        "results": results,
    }


def print_report(report: dict):
    """Print a human-readable validation report."""
    print("=" * 70)
    print(f"VALIDATION REPORT: {report['file']}")
    print(f"Triples in data graph: {report['triples']}")
    print("=" * 70)

    for tier_name, result in report["results"].items():
        status = "PASS" if result.conforms else "FAIL"
        print(f"\n--- {result.tier} Tier: {status} ---")
        print(f"  Violations: {result.violations}")
        print(f"  Warnings:   {result.warnings}")
        print(f"  Infos:      {result.infos}")

        if result.details:
            print(f"  Details:")
            for d in result.details:
                sev = d["severity"].upper()
                focus = d["focus"].split("/")[-1] if d["focus"] else "?"
                path = d["path"].split("/")[-1].split("#")[-1] if d["path"] else "?"
                msg = d["message"] or "constraint violated"
                print(f"    [{sev}] {focus} -> {path}: {msg}")

    print("\n" + "=" * 70)
    tier_summary = []
    for tier_name, result in report["results"].items():
        tier_summary.append(f"{result.tier}={'PASS' if result.conforms else 'FAIL'}")
    print(f"SUMMARY: {', '.join(tier_summary)}")
    print("=" * 70)


def report_to_json(report: dict) -> str:
    """Convert report to JSON format for machine consumption."""
    json_report = {
        "file": report["file"],
        "triples": report["triples"],
        "tiers": {},
    }
    for tier_name, result in report["results"].items():
        json_report["tiers"][tier_name] = {
            "conforms": result.conforms,
            "violations": result.violations,
            "warnings": result.warnings,
            "infos": result.infos,
            "details": result.details,
        }
    return json.dumps(json_report, indent=2)


def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="Validate RDF data against RI-AP tiered SHACL shapes."
    )
    parser.add_argument("data", help="Path to RDF/Turtle data file")
    parser.add_argument("--community", "-c", help="Path to community SHACL shapes")
    parser.add_argument("--fdp", action="store_true", help="Include FDP compatibility shapes")
    parser.add_argument("--format", choices=["text", "json"], default="text",
                        help="Output format (default: text)")

    args = parser.parse_args()
    data_path = Path(args.data)
    community = Path(args.community) if args.community else None

    if not data_path.exists():
        print(f"Error: {data_path} not found", file=sys.stderr)
        sys.exit(1)

    report = validate_file(data_path, community, fdp=args.fdp)

    if args.format == "json":
        print(report_to_json(report))
    else:
        print_report(report)


if __name__ == "__main__":
    main()
