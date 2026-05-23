"""
RI-AP FAIR Evaluation Script (Architecture Component C6)
Scores metadata records against 14 RDA FDMM indicators (before/after).
Generates tables for paper Section 7.
"""

import json
import sys
from pathlib import Path
from dataclasses import dataclass, field

from rdflib import Graph, Namespace, URIRef, Literal
from rdflib.namespace import RDF, RDFS, XSD, FOAF, DCTERMS

DCAT = Namespace("http://www.w3.org/ns/dcat#")
PROV = Namespace("http://www.w3.org/ns/prov#")
EX = Namespace("https://w3id.org/riap/data/")

PROJECT_ROOT = Path(__file__).parent.parent
TRANSFORMED_DIR = PROJECT_ROOT / "data" / "transformed"
SOURCE_DIRS = {
    "zenodo": PROJECT_ROOT / "data" / "source" / "zenodo",
    "datacite": PROJECT_ROOT / "data" / "source" / "datacite",
}
OUTPUT_DIR = PROJECT_ROOT / "data" / "evaluation"


# --- 14 RDA FDMM Indicators ---
# Each indicator: (id, FAIR dimension, description, check_before_fn, check_after_fn)
# Scoring: 0 = not addressed, 1 = partially addressed, 2 = fully addressed

INDICATORS = [
    # Findability
    ("RDA-F1-01M", "F", "Metadata is identified by a persistent identifier"),
    ("RDA-F1-02D", "F", "Data is identified by a persistent identifier"),
    ("RDA-F2-01M", "F", "Rich metadata is provided to allow discovery"),
    ("RDA-F3-01M", "F", "Metadata includes the identifier for the data"),
    ("RDA-F4-01M", "F", "Metadata is offered in such a way that it can be harvested"),
    # Accessibility
    ("RDA-A1-01M", "A", "Metadata contains information to enable the user to get access"),
    ("RDA-A1-03M", "A", "Metadata identifier resolves to a metadata record"),
    ("RDA-A1-04M", "A", "Metadata is accessed through standardised protocol"),
    # Interoperability
    ("RDA-I1-01M", "I", "Metadata uses knowledge representation expressed in standardised format"),
    ("RDA-I1-02M", "I", "Metadata uses machine-understandable knowledge representation"),
    ("RDA-I2-01M", "I", "Metadata uses FAIR-compliant vocabularies"),
    ("RDA-I3-01M", "I", "Metadata includes references to other metadata"),
    # Reusability
    ("RDA-R1-01M", "R", "Plurality of accurate and relevant attributes are provided"),
    ("RDA-R1.1-01M", "R", "Metadata includes information about the licence"),
]


def score_before_zenodo(raw: dict) -> dict:
    """Score a raw Zenodo JSON record (before transformation)."""
    scores = {}
    meta = raw.get("metadata", {})
    doi = raw.get("doi", meta.get("doi", ""))

    # F1-01M: PID for metadata — Zenodo provides numeric IDs, not PIDs for metadata itself
    scores["RDA-F1-01M"] = 1 if raw.get("id") else 0

    # F1-02D: PID for data — DOI presence
    scores["RDA-F1-02D"] = 2 if doi else 0

    # F2-01M: Rich metadata — check field count
    field_count = sum(1 for k in ["title", "description", "creators", "keywords",
                                   "publication_date", "license", "access_right"]
                      if meta.get(k))
    scores["RDA-F2-01M"] = 2 if field_count >= 5 else (1 if field_count >= 3 else 0)

    # F3-01M: Metadata includes data identifier
    scores["RDA-F3-01M"] = 2 if doi else (1 if raw.get("id") else 0)

    # F4-01M: Harvestable — Zenodo has API but no standard DCAT endpoint
    scores["RDA-F4-01M"] = 1  # API exists but not DCAT/LDP

    # A1-01M: Access information
    files = raw.get("files", [])
    scores["RDA-A1-01M"] = 2 if files else (1 if meta.get("access_right") else 0)

    # A1-03M: Identifier resolves — Zenodo IDs resolve via API
    scores["RDA-A1-03M"] = 1  # resolves to JSON, not standard metadata

    # A1-04M: Standardised protocol — HTTP yes, but not DCAT/LDP
    scores["RDA-A1-04M"] = 1  # HTTP but custom API

    # I1-01M: Standardised KR — JSON, not RDF
    scores["RDA-I1-01M"] = 0  # proprietary JSON schema

    # I1-02M: Machine-understandable KR
    scores["RDA-I1-02M"] = 1  # JSON is machine-readable but not semantic

    # I2-01M: FAIR vocabularies — no standard vocabularies used
    scores["RDA-I2-01M"] = 0  # custom field names

    # I3-01M: References to other metadata — related identifiers
    related = meta.get("related_identifiers", [])
    scores["RDA-I3-01M"] = 2 if related else 0

    # R1-01M: Plurality of attributes
    scores["RDA-R1-01M"] = 2 if field_count >= 5 else (1 if field_count >= 3 else 0)

    # R1.1-01M: License information
    lic = meta.get("license")
    scores["RDA-R1.1-01M"] = 2 if lic else 0

    return scores


def score_before_datacite(raw: dict) -> dict:
    """Score a raw DataCite JSON record (before transformation)."""
    scores = {}
    attrs = raw.get("attributes", {})
    doi = raw.get("id", "")

    # F1-01M: PID for metadata — DataCite DOIs identify datasets, not metadata records
    scores["RDA-F1-01M"] = 1 if doi else 0

    # F1-02D: PID for data — DOI
    scores["RDA-F1-02D"] = 2 if doi else 0

    # F2-01M: Rich metadata
    fields = ["titles", "descriptions", "creators", "subjects",
              "publicationYear", "rightsList", "dates"]
    field_count = sum(1 for f in fields if attrs.get(f))
    scores["RDA-F2-01M"] = 2 if field_count >= 5 else (1 if field_count >= 3 else 0)

    # F3-01M: Metadata includes data identifier
    scores["RDA-F3-01M"] = 2 if doi else 0

    # F4-01M: Harvestable — DataCite has API, OAI-PMH
    scores["RDA-F4-01M"] = 1  # API but not DCAT/LDP native

    # A1-01M: Access information
    scores["RDA-A1-01M"] = 2 if attrs.get("url") else 1

    # A1-03M: Identifier resolves
    scores["RDA-A1-03M"] = 2 if doi else 0  # DOI resolves via doi.org

    # A1-04M: Standardised protocol
    scores["RDA-A1-04M"] = 1  # HTTP+DOI but custom API

    # I1-01M: Standardised KR
    scores["RDA-I1-01M"] = 1  # DataCite schema is standardised but not RDF

    # I1-02M: Machine-understandable KR
    scores["RDA-I1-02M"] = 1  # JSON + DataCite schema

    # I2-01M: FAIR vocabularies
    scores["RDA-I2-01M"] = 1  # DataCite metadata schema is a standard

    # I3-01M: References
    related = attrs.get("relatedIdentifiers", [])
    scores["RDA-I3-01M"] = 2 if related else 0

    # R1-01M: Plurality of attributes
    scores["RDA-R1-01M"] = 2 if field_count >= 5 else (1 if field_count >= 3 else 0)

    # R1.1-01M: License
    rights = attrs.get("rightsList", [])
    scores["RDA-R1.1-01M"] = 2 if rights else 0

    return scores


def score_after(g: Graph, dataset_uri: URIRef) -> dict:
    """Score a transformed RI-AP RDF dataset (after transformation)."""
    scores = {}

    def has_prop(prop):
        return any(g.objects(dataset_uri, prop))

    def prop_val(prop):
        return list(g.objects(dataset_uri, prop))

    # F1-01M: PID for metadata — now has dct:identifier with DOI URI
    identifier = prop_val(DCTERMS.identifier)
    has_doi = any("doi.org" in str(v) for v in identifier)
    scores["RDA-F1-01M"] = 2 if has_doi else (1 if identifier else 0)

    # F1-02D: PID for data
    scores["RDA-F1-02D"] = 2 if has_doi else (1 if identifier else 0)

    # F2-01M: Rich metadata — count DCAT/DCT properties
    props = [DCTERMS.title, DCTERMS.description, DCTERMS.creator,
             DCTERMS.issued, DCTERMS.license, DCAT.keyword,
             DCTERMS.accessRights, DCAT.theme, DCAT.distribution]
    prop_count = sum(1 for p in props if has_prop(p))
    scores["RDA-F2-01M"] = 2 if prop_count >= 7 else (1 if prop_count >= 4 else 0)

    # F3-01M: Metadata includes data identifier
    scores["RDA-F3-01M"] = 2 if identifier else 0

    # F4-01M: Harvestable — RDF/DCAT is natively harvestable by DCAT harvesters
    scores["RDA-F4-01M"] = 2  # DCAT RDF is the standard for harvesting

    # A1-01M: Access information — distribution with accessURL
    dists = list(g.objects(dataset_uri, DCAT.distribution))
    has_access_url = any(
        any(g.objects(d, DCAT.accessURL)) for d in dists
    )
    scores["RDA-A1-01M"] = 2 if has_access_url else 1

    # A1-03M: Identifier resolves — DOI + DCAT endpoint
    scores["RDA-A1-03M"] = 2 if has_doi else 1

    # A1-04M: Standardised protocol — DCAT over HTTP/LDP
    scores["RDA-A1-04M"] = 2  # RDF/DCAT over HTTP is standardised

    # I1-01M: Standardised KR — RDF/Turtle with DCAT vocabulary
    scores["RDA-I1-01M"] = 2  # RDF is W3C standard KR

    # I1-02M: Machine-understandable KR
    scores["RDA-I1-02M"] = 2  # RDF is fully machine-understandable

    # I2-01M: FAIR vocabularies — DCAT, DCT, FOAF, PROV-O
    scores["RDA-I2-01M"] = 2  # all W3C FAIR vocabularies

    # I3-01M: References to other metadata — creator, distribution links
    has_refs = has_prop(DCTERMS.creator) or has_prop(DCAT.distribution)
    scores["RDA-I3-01M"] = 2 if has_refs else 0

    # R1-01M: Plurality of attributes
    scores["RDA-R1-01M"] = 2 if prop_count >= 7 else (1 if prop_count >= 4 else 0)

    # R1.1-01M: License
    scores["RDA-R1.1-01M"] = 2 if has_prop(DCTERMS.license) else 0

    return scores


def evaluate_all():
    """Run before/after evaluation on all records."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # Load transformed graphs
    zenodo_graph = Graph()
    datacite_graph = Graph()

    zenodo_ttl = TRANSFORMED_DIR / "zenodo_transformed.ttl"
    datacite_ttl = TRANSFORMED_DIR / "datacite_transformed.ttl"

    if zenodo_ttl.exists():
        zenodo_graph.parse(str(zenodo_ttl), format="turtle")
    if datacite_ttl.exists():
        datacite_graph.parse(str(datacite_ttl), format="turtle")

    results = []

    # Evaluate Zenodo records
    zenodo_dir = SOURCE_DIRS["zenodo"]
    if zenodo_dir.exists():
        for f in sorted(zenodo_dir.glob("*.json")):
            with open(f, encoding="utf-8") as fh:
                raw = json.load(fh)
            rec_id = str(raw.get("id", "unknown"))
            before = score_before_zenodo(raw)

            dataset_uri = EX[f"zenodo/dataset-{rec_id}"]
            after = score_after(zenodo_graph, dataset_uri)

            results.append({
                "source": "zenodo",
                "id": rec_id,
                "before": before,
                "after": after,
            })

    # Evaluate DataCite records
    datacite_dir = SOURCE_DIRS["datacite"]
    if datacite_dir.exists():
        for f in sorted(datacite_dir.glob("*.json")):
            with open(f, encoding="utf-8") as fh:
                raw = json.load(fh)
            doi = raw.get("id", "unknown")
            doi_safe = doi.replace("/", "_")
            before = score_before_datacite(raw)

            dataset_uri = EX[f"datacite/dataset-{doi_safe}"]
            after = score_after(datacite_graph, dataset_uri)

            results.append({
                "source": "datacite",
                "id": doi,
                "before": before,
                "after": after,
            })

    # Aggregate scores
    indicator_ids = [ind[0] for ind in INDICATORS]
    agg_before = {ind: 0.0 for ind in indicator_ids}
    agg_after = {ind: 0.0 for ind in indicator_ids}

    for rec in results:
        for ind in indicator_ids:
            agg_before[ind] += rec["before"].get(ind, 0)
            agg_after[ind] += rec["after"].get(ind, 0)

    n = len(results) if results else 1
    avg_before = {ind: round(v / n, 2) for ind, v in agg_before.items()}
    avg_after = {ind: round(v / n, 2) for ind, v in agg_after.items()}

    # FAIR dimension aggregates
    dims = {"F": [], "A": [], "I": [], "R": []}
    for ind_id, dim, _ in INDICATORS:
        dims[dim].append(ind_id)

    dim_before = {}
    dim_after = {}
    for dim, inds in dims.items():
        dim_before[dim] = round(sum(avg_before[i] for i in inds) / len(inds), 2)
        dim_after[dim] = round(sum(avg_after[i] for i in inds) / len(inds), 2)

    # Print results
    print("=" * 80)
    print(f"RDA FDMM EVALUATION: {n} records ({len([r for r in results if r['source']=='zenodo'])} Zenodo, {len([r for r in results if r['source']=='datacite'])} DataCite)")
    print("=" * 80)

    print(f"\n{'Indicator':<16} {'Dim':>3} {'Before':>7} {'After':>7} {'Delta':>7}  Description")
    print("-" * 80)
    for ind_id, dim, desc in INDICATORS:
        b = avg_before[ind_id]
        a = avg_after[ind_id]
        delta = a - b
        arrow = "+" if delta > 0 else (" " if delta == 0 else "")
        print(f"{ind_id:<16} {dim:>3} {b:>7.2f} {a:>7.2f} {arrow}{delta:>6.2f}  {desc[:45]}")

    print(f"\n{'Dimension':<16} {'Before':>7} {'After':>7} {'Delta':>7}")
    print("-" * 50)
    for dim in ["F", "A", "I", "R"]:
        b = dim_before[dim]
        a = dim_after[dim]
        delta = a - b
        labels = {"F": "Findability", "A": "Accessibility", "I": "Interoperability", "R": "Reusability"}
        arrow = "+" if delta > 0 else (" " if delta == 0 else "")
        print(f"{labels[dim]:<16} {b:>7.2f} {a:>7.2f} {arrow}{delta:>6.2f}")

    overall_b = round(sum(dim_before.values()) / 4, 2)
    overall_a = round(sum(dim_after.values()) / 4, 2)
    print(f"{'OVERALL':<16} {overall_b:>7.2f} {overall_a:>7.2f} +{overall_a - overall_b:>6.2f}")

    # Save JSON results
    output = {
        "record_count": n,
        "indicators": {ind_id: {"dim": dim, "desc": desc,
                                 "avg_before": avg_before[ind_id],
                                 "avg_after": avg_after[ind_id]}
                       for ind_id, dim, desc in INDICATORS},
        "dimensions": {dim: {"before": dim_before[dim], "after": dim_after[dim]}
                       for dim in ["F", "A", "I", "R"]},
        "per_record": results,
    }

    out_path = OUTPUT_DIR / "evaluation_results.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    print(f"\nDetailed results saved to {out_path}")

    # Save Markdown table for paper
    md_path = OUTPUT_DIR / "evaluation_table.md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("# RDA FDMM Evaluation Results\n\n")
        f.write(f"**Records evaluated:** {n} ({len([r for r in results if r['source']=='zenodo'])} Zenodo, "
                f"{len([r for r in results if r['source']=='datacite'])} DataCite)\n\n")

        f.write("## Table 3: Before/After RDA FDMM Scores (14 Indicators)\n\n")
        f.write("| Indicator | Dim | Before | After | Delta |\n")
        f.write("|-----------|-----|--------|-------|-------|\n")
        for ind_id, dim, desc in INDICATORS:
            b = avg_before[ind_id]
            a = avg_after[ind_id]
            delta = a - b
            f.write(f"| {ind_id} | {dim} | {b:.2f} | {a:.2f} | +{delta:.2f} |\n")

        f.write("\n## Table 4: Aggregate FAIR Dimension Scores\n\n")
        f.write("| Dimension | Before | After | Improvement |\n")
        f.write("|-----------|--------|-------|-------------|\n")
        labels = {"F": "Findability", "A": "Accessibility", "I": "Interoperability", "R": "Reusability"}
        for dim in ["F", "A", "I", "R"]:
            b = dim_before[dim]
            a = dim_after[dim]
            pct = ((a - b) / b * 100) if b > 0 else float("inf")
            f.write(f"| {labels[dim]} | {b:.2f} | {a:.2f} | +{a-b:.2f} ({pct:.0f}%) |\n")
        f.write(f"| **Overall** | {overall_b:.2f} | {overall_a:.2f} | +{overall_a-overall_b:.2f} |\n")

    print(f"Markdown table saved to {md_path}")


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--help":
        print("Usage: python evaluate.py")
        print("Scores all records against 14 RDA FDMM indicators (before/after).")
        sys.exit(0)
    evaluate_all()


if __name__ == "__main__":
    main()
