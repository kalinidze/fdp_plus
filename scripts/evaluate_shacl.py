"""
Per-record SHACL conformance analysis for Phase 6 evaluation.
Validates each transformed record individually against all tiers
and produces pass-rate tables for paper Section 7.
"""

import json
import sys
from pathlib import Path

from rdflib import Graph, Namespace, URIRef
from rdflib.namespace import RDF
from pyshacl import validate

DCAT = Namespace("http://www.w3.org/ns/dcat#")

PROJECT_ROOT = Path(__file__).parent.parent
TRANSFORMED_DIR = PROJECT_ROOT / "data" / "transformed"
OUTPUT_DIR = PROJECT_ROOT / "data" / "evaluation"

SHAPES = {
    "Core": PROJECT_ROOT / "shapes" / "ri-ap-core.shacl.ttl",
    "Extended": PROJECT_ROOT / "shapes" / "ri-ap-extended.shacl.ttl",
    "FDP": PROJECT_ROOT / "shapes" / "ri-ap-fdp.shacl.ttl",
    "Community-Earth": PROJECT_ROOT / "shapes" / "community-earth.shacl.ttl",
    "Community-Bio": PROJECT_ROOT / "shapes" / "community-biomedical.shacl.ttl",
    "Community-ML": PROJECT_ROOT / "shapes" / "community-ml.shacl.ttl",
}


def extract_per_record_graphs(combined_ttl: Path, source: str) -> list:
    """Extract individual dataset subgraphs from a combined Turtle file."""
    g = Graph()
    g.parse(str(combined_ttl), format="turtle")

    records = []
    for ds_uri in g.subjects(RDF.type, DCAT.Dataset):
        rec_graph = Graph()
        # Copy namespace bindings
        for prefix, ns in g.namespaces():
            rec_graph.bind(prefix, ns)

        # Collect dataset triples
        for p, o in g.predicate_objects(ds_uri):
            rec_graph.add((ds_uri, p, o))

        # Collect linked resources (distribution, creator, catalog)
        for linked in list(g.objects(ds_uri, DCAT.distribution)) + \
                       list(g.objects(ds_uri, URIRef("http://purl.org/dc/terms/creator"))):
            for p, o in g.predicate_objects(linked):
                rec_graph.add((linked, p, o))

        # Find and include catalog that references this dataset
        for cat in g.subjects(DCAT.dataset, ds_uri):
            for p, o in g.predicate_objects(cat):
                rec_graph.add((cat, p, o))
            # Include catalog publisher
            for pub in g.objects(cat, URIRef("http://purl.org/dc/terms/publisher")):
                for p, o in g.predicate_objects(pub):
                    rec_graph.add((pub, p, o))

        ds_id = str(ds_uri).split("/")[-1]
        records.append({"id": ds_id, "uri": str(ds_uri), "graph": rec_graph})

    return records


def validate_record(rec_graph: Graph, shapes_path: Path) -> dict:
    """Validate a single record graph against a shapes file."""
    shapes_graph = Graph()
    shapes_graph.parse(str(shapes_path), format="turtle")

    conforms, results_graph, _ = validate(
        rec_graph,
        shacl_graph=shapes_graph,
        inference="none",
        abort_on_first=False,
        allow_infos=True,
        allow_warnings=True,
    )

    # Count by severity
    SH = Namespace("http://www.w3.org/ns/shacl#")
    violations = 0
    warnings = 0
    infos = 0
    for result in results_graph.subjects(RDF.type, SH.ValidationResult):
        severity = results_graph.value(result, SH.resultSeverity)
        sev = str(severity).split("#")[-1].lower() if severity else "violation"
        if sev == "violation":
            violations += 1
        elif sev == "warning":
            warnings += 1
        elif sev == "info":
            infos += 1

    return {
        "conforms": conforms,
        "violations": violations,
        "warnings": warnings,
        "infos": infos,
    }


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    all_results = {}

    for source in ["zenodo", "datacite"]:
        ttl_path = TRANSFORMED_DIR / f"{source}_transformed.ttl"
        if not ttl_path.exists():
            print(f"Skipping {source}: no transformed data")
            continue

        print(f"\nExtracting {source} records...")
        records = extract_per_record_graphs(ttl_path, source)
        print(f"  Found {len(records)} dataset records")

        for rec in records:
            rec_id = f"{source}/{rec['id']}"
            rec_results = {"source": source, "id": rec["id"]}

            for tier_name, shapes_path in SHAPES.items():
                if not shapes_path.exists():
                    continue
                result = validate_record(rec["graph"], shapes_path)
                rec_results[tier_name] = result

            all_results[rec_id] = rec_results
            status = "PASS" if rec_results.get("Core", {}).get("conforms", False) else "FAIL"
            print(f"  {rec['id']}: Core={status}")

    # Compute pass rates per tier
    print("\n" + "=" * 70)
    print("SHACL CONFORMANCE RATES")
    print("=" * 70)

    tier_stats = {}
    for tier_name in SHAPES:
        total = 0
        passed = 0
        total_violations = 0
        total_warnings = 0
        total_infos = 0

        for rec_id, rec_data in all_results.items():
            if tier_name in rec_data:
                total += 1
                r = rec_data[tier_name]
                if r["conforms"]:
                    passed += 1
                total_violations += r["violations"]
                total_warnings += r["warnings"]
                total_infos += r["infos"]

        rate = (passed / total * 100) if total > 0 else 0
        tier_stats[tier_name] = {
            "total": total,
            "passed": passed,
            "failed": total - passed,
            "pass_rate": round(rate, 1),
            "total_violations": total_violations,
            "total_warnings": total_warnings,
            "total_infos": total_infos,
        }

        print(f"\n{tier_name}:")
        print(f"  Records: {total}, Pass: {passed}, Fail: {total - passed}")
        print(f"  Pass rate: {rate:.1f}%")
        print(f"  Violations: {total_violations}, Warnings: {total_warnings}, Infos: {total_infos}")

    # Per-source breakdown
    print("\n" + "-" * 70)
    print("PER-SOURCE CORE PASS RATES")
    for source in ["zenodo", "datacite"]:
        source_records = {k: v for k, v in all_results.items() if v["source"] == source}
        total = len(source_records)
        passed = sum(1 for v in source_records.values()
                     if v.get("Core", {}).get("conforms", False))
        print(f"  {source}: {passed}/{total} ({passed/total*100:.1f}%)")

    # Save results
    output = {
        "tier_stats": tier_stats,
        "per_record": {k: {tier: v[tier] for tier in v if tier not in ("source", "id")}
                       for k, v in all_results.items()},
    }
    out_path = OUTPUT_DIR / "shacl_conformance.json"
    with open(out_path, "w") as f:
        json.dump(output, f, indent=2)
    print(f"\nDetailed results: {out_path}")

    # Save markdown table
    md_path = OUTPUT_DIR / "shacl_conformance_table.md"
    with open(md_path, "w") as f:
        f.write("# SHACL Conformance Rates\n\n")
        f.write("## Per-Tier Pass Rates (After Transformation)\n\n")
        f.write("| Tier | Records | Pass | Fail | Pass Rate | Violations | Warnings |\n")
        f.write("|------|---------|------|------|-----------|------------|----------|\n")
        for tier_name, stats in tier_stats.items():
            f.write(f"| {tier_name} | {stats['total']} | {stats['passed']} | "
                    f"{stats['failed']} | {stats['pass_rate']}% | "
                    f"{stats['total_violations']} | {stats['total_warnings']} |\n")

        f.write("\n## Per-Source Core Pass Rates\n\n")
        f.write("| Source | Records | Pass | Pass Rate |\n")
        f.write("|--------|---------|------|-----------|\n")
        for source in ["zenodo", "datacite"]:
            source_recs = {k: v for k, v in all_results.items() if v["source"] == source}
            total = len(source_recs)
            passed = sum(1 for v in source_recs.values()
                         if v.get("Core", {}).get("conforms", False))
            f.write(f"| {source.title()} | {total} | {passed} | {passed/total*100:.1f}% |\n")

    print(f"Markdown table: {md_path}")


if __name__ == "__main__":
    main()
