"""
RI-AP FDP Publication Script
Pushes transformed RDF/Turtle datasets to a FAIR Data Point instance via REST API.
Supports the 4-level FDP hierarchy: FDP -> Catalog -> Dataset -> Distribution.
"""

import sys
import json
import time
from pathlib import Path

import requests
from rdflib import Graph, Namespace, URIRef, Literal, BNode
from rdflib.namespace import RDF, RDFS, XSD, FOAF, DCTERMS

DCAT = Namespace("http://www.w3.org/ns/dcat#")

PROJECT_ROOT = Path(__file__).parent.parent
TRANSFORMED_DIR = PROJECT_ROOT / "data" / "transformed"

# FDP defaults (local Docker deployment)
# External URL is localhost:8080, but FDP internally uses localhost (port 80)
FDP_URL = "http://localhost:8080"
FDP_INTERNAL = "http://localhost"
FDP_EMAIL = "albert.einstein@example.com"
FDP_PASSWORD = "password"


def get_token(base_url: str, email: str, password: str) -> str:
    """Authenticate with FDP and return JWT token."""
    resp = requests.post(
        f"{base_url}/tokens",
        json={"email": email, "password": password},
        timeout=10,
    )
    resp.raise_for_status()
    return resp.json().get("token", "")


def post_metadata(base_url: str, path: str, turtle_content: str, token: str) -> str:
    """POST Turtle metadata to FDP endpoint, return Location URL."""
    headers = {
        "Content-Type": "text/turtle",
        "Authorization": f"Bearer {token}",
    }
    resp = requests.post(
        f"{base_url}/{path}",
        data=turtle_content.encode("utf-8"),
        headers=headers,
        timeout=30,
    )
    if resp.status_code >= 400:
        print(f"    Error body: {resp.text[:2000]}")
    resp.raise_for_status()
    location = resp.headers.get("Location", "")
    # Convert internal URL to external URL for subsequent requests
    return location.replace(FDP_INTERNAL, FDP_URL)


def put_state(url: str, state: str, token: str):
    """Set resource state (Draft -> Published)."""
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
    }
    resp = requests.put(
        f"{url}/meta/state",
        json={"current": state},
        headers=headers,
        timeout=10,
    )
    resp.raise_for_status()


def build_catalog_turtle(source: str) -> str:
    """Build a catalog Turtle document for FDP submission."""
    labels = {"zenodo": "RI-AP Zenodo Datasets", "datacite": "RI-AP DataCite Datasets"}
    desc = {
        "zenodo": "Research datasets harvested from Zenodo, transformed to DCAT v3 via RI-AP.",
        "datacite": "Research datasets harvested from DataCite, transformed to DCAT v3 via RI-AP.",
    }
    return f"""@prefix dcat: <http://www.w3.org/ns/dcat#> .
@prefix dct: <http://purl.org/dc/terms/> .
@prefix foaf: <http://xmlns.com/foaf/0.1/> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

<> a dcat:Catalog ;
  dct:title "{labels.get(source, source)}"@en ;
  dct:description "{desc.get(source, 'Research datasets.')}"@en ;
  dct:hasVersion "1.0" ;
  dct:isPartOf <{FDP_INTERNAL}> ;
  dct:publisher [ a foaf:Agent ; foaf:name "{source.title()}" ] .
"""


def build_dataset_turtle(ds_graph: Graph, ds_uri: str, catalog_internal_url: str) -> str:
    """Build a dataset Turtle document for FDP submission.

    Rewrites the dataset subject to <> (relative) and adds isPartOf
    pointing to the catalog.
    """
    g = Graph()
    g.bind("dcat", DCAT)
    g.bind("dct", DCTERMS)
    g.bind("foaf", FOAF)
    g.bind("xsd", XSD)
    g.bind("prov", Namespace("http://www.w3.org/ns/prov#"))

    ds_ref = URIRef(ds_uri)
    blank = URIRef("")  # relative URI <> for FDP

    # FDP requires dates as xsd:dateTime, not xsd:date or xsd:gYear
    date_props = {DCTERMS.issued, DCTERMS.modified, DCTERMS.created}

    for p, o in ds_graph.predicate_objects(ds_ref):
        if p in date_props and hasattr(o, 'datatype') and o.datatype != XSD.dateTime:
            # Convert to dateTime
            val = str(o)
            if len(val) == 4:  # gYear
                val = f"{val}-01-01"
            if len(val) == 10:  # date
                val = f"{val}T00:00:00"
            g.add((blank, p, Literal(val, datatype=XSD.dateTime)))
        else:
            g.add((blank, p, o))

    # Add required FDP fields
    g.add((blank, DCTERMS.isPartOf, URIRef(catalog_internal_url)))

    # FDP requires dct:hasVersion
    if not any(g.objects(blank, DCTERMS.hasVersion)):
        g.add((blank, DCTERMS.hasVersion, Literal("1.0")))

    # FDP requires dcat:contactPoint as IRI (not blank node)
    # Remove any blank node contactPoints and add a mailto IRI
    for cp in list(g.objects(blank, DCAT.contactPoint)):
        if isinstance(cp, BNode):
            g.remove((blank, DCAT.contactPoint, cp))
    if not any(g.objects(blank, DCAT.contactPoint)):
        g.add((blank, DCAT.contactPoint, URIRef("mailto:ri-ap@example.org")))

    # Ensure publisher exists
    if not any(g.objects(blank, DCTERMS.publisher)):
        pub = BNode()
        g.add((pub, RDF.type, FOAF.Agent))
        g.add((pub, FOAF.name, Literal("Unknown")))
        g.add((blank, DCTERMS.publisher, pub))

    # Fix hasVersion: FDP requires it as Literal, not URI
    for hv in list(g.objects(blank, DCTERMS.hasVersion)):
        if isinstance(hv, URIRef):
            g.remove((blank, DCTERMS.hasVersion, hv))
            g.add((blank, DCTERMS.hasVersion, Literal("1.0")))

    # Copy related nodes (distributions, creators, etc.)
    for s, p, o in ds_graph:
        if s != ds_ref:
            g.add((s, p, o))

    # FDP requires dcat:mediaType as Literal, not IRI
    for dist in g.objects(blank, DCAT.distribution):
        existing = list(g.objects(dist, DCAT.mediaType))
        if existing:
            for mt in existing:
                g.remove((dist, DCAT.mediaType, mt))
                # Convert IRI to literal string
                mt_str = str(mt)
                if "/" in mt_str:
                    # Extract just the MIME type from IANA URI or keep as-is
                    mt_str = mt_str.rsplit("/", 2)[-2] + "/" + mt_str.rsplit("/", 1)[-1] if "iana.org" in mt_str else mt_str
                g.add((dist, DCAT.mediaType, Literal(mt_str)))
        else:
            g.add((dist, DCAT.mediaType, Literal("application/octet-stream")))

    return g.serialize(format="turtle")


def extract_datasets_from_graph(ttl_path: Path) -> list:
    """Extract dataset URIs and their subgraphs from a transformed file."""
    g = Graph()
    g.parse(str(ttl_path), format="turtle")

    datasets = []
    for ds in g.subjects(RDF.type, DCAT.Dataset):
        ds_graph = Graph()
        for ns_prefix, ns_uri in g.namespaces():
            ds_graph.bind(ns_prefix, ns_uri)

        # Collect all triples about this dataset
        for p, o in g.predicate_objects(ds):
            ds_graph.add((ds, p, o))

        # Collect distribution triples
        for dist in g.objects(ds, DCAT.distribution):
            for p, o in g.predicate_objects(dist):
                ds_graph.add((dist, p, o))

        # Collect creator/agent triples
        for creator in g.objects(ds, DCTERMS.creator):
            for p, o in g.predicate_objects(creator):
                ds_graph.add((creator, p, o))

        # Collect publisher triples
        for pub in g.objects(ds, DCTERMS.publisher):
            for p, o in g.predicate_objects(pub):
                ds_graph.add((pub, p, o))

        datasets.append({
            "uri": str(ds),
            "graph": ds_graph,
        })

    return datasets


def publish_to_fdp(base_url: str = FDP_URL, dry_run: bool = False):
    """Publish all transformed data to FDP."""
    print(f"FDP target: {base_url}")
    print(f"FDP internal URI: {FDP_INTERNAL}")

    if dry_run:
        print("DRY RUN — generating payloads without sending\n")
        out_dir = PROJECT_ROOT / "data" / "fdp_payloads"
        out_dir.mkdir(parents=True, exist_ok=True)

        for source in ["zenodo", "datacite"]:
            ttl_path = TRANSFORMED_DIR / f"{source}_transformed.ttl"
            if not ttl_path.exists():
                continue
            datasets = extract_datasets_from_graph(ttl_path)

            cat_turtle = build_catalog_turtle(source)
            cat_path = out_dir / f"{source}_catalog.ttl"
            with open(cat_path, "w") as f:
                f.write(cat_turtle)
            print(f"  Catalog: {cat_path} ({len(datasets)} datasets)")

            for i, ds in enumerate(datasets):
                ds_turtle = build_dataset_turtle(
                    ds["graph"], ds["uri"],
                    f"{FDP_INTERNAL}/catalog/{source}"
                )
                ds_path = out_dir / f"{source}_dataset_{i+1}.ttl"
                with open(ds_path, "w") as f:
                    f.write(ds_turtle)

            print(f"  Datasets: {len(datasets)} payloads saved")

        print(f"\nPayloads saved to {out_dir}")
        print("To publish: python publish.py --publish")
        return

    # Live publish
    print("Authenticating...")
    try:
        token = get_token(base_url, FDP_EMAIL, FDP_PASSWORD)
    except requests.RequestException as e:
        print(f"Authentication failed: {e}")
        print("Is the FDP running? Start with: docker compose up -d")
        sys.exit(1)

    print(f"Authenticated. Token: {token[:20]}...\n")

    results = {"catalogs": [], "datasets": [], "errors": []}

    for source in ["zenodo", "datacite"]:
        ttl_path = TRANSFORMED_DIR / f"{source}_transformed.ttl"
        if not ttl_path.exists():
            print(f"Skipping {source}: no transformed data")
            continue

        datasets = extract_datasets_from_graph(ttl_path)

        # Create catalog
        print(f"Creating {source} catalog ({len(datasets)} datasets)...")
        cat_turtle = build_catalog_turtle(source)

        try:
            cat_url = post_metadata(base_url, "catalog", cat_turtle, token)
            print(f"  Catalog created: {cat_url}")
            put_state(cat_url, "PUBLISHED", token)
            print(f"  Catalog published.")
            # Get the internal URL for isPartOf references
            cat_internal = cat_url.replace(FDP_URL, FDP_INTERNAL)
            results["catalogs"].append({"source": source, "url": cat_url})
        except requests.RequestException as e:
            print(f"  Catalog error: {e}")
            results["errors"].append({"source": source, "type": "catalog", "error": str(e)})
            continue

        # Create datasets
        published = 0
        for i, ds in enumerate(datasets):
            try:
                ds_turtle = build_dataset_turtle(
                    ds["graph"], ds["uri"], cat_internal
                )
                ds_url = post_metadata(base_url, "dataset", ds_turtle, token)
                put_state(ds_url, "PUBLISHED", token)
                published += 1
                print(f"  [{i+1}/{len(datasets)}] Published: {ds_url}")
                results["datasets"].append({"uri": ds["uri"], "fdp_url": ds_url})
            except requests.RequestException as e:
                print(f"  [{i+1}/{len(datasets)}] Error: {e}")
                results["errors"].append({"uri": ds["uri"], "error": str(e)})
            time.sleep(0.3)  # rate limiting

        print(f"  {published}/{len(datasets)} datasets published.\n")

    # Save results
    results_path = PROJECT_ROOT / "data" / "evaluation" / "fdp_publish_results.json"
    results_path.parent.mkdir(parents=True, exist_ok=True)
    with open(results_path, "w") as f:
        json.dump(results, f, indent=2)

    print(f"Publication complete. Results saved to {results_path}")
    print(f"  Catalogs: {len(results['catalogs'])}")
    print(f"  Datasets: {len(results['datasets'])}")
    print(f"  Errors: {len(results['errors'])}")


def main():
    import argparse

    parser = argparse.ArgumentParser(
        description="Publish RI-AP transformed data to FAIR Data Point."
    )
    parser.add_argument("--url", default=FDP_URL, help="FDP base URL")
    parser.add_argument("--publish", action="store_true",
                        help="Actually publish (default is dry-run)")
    parser.add_argument("--email", default=FDP_EMAIL, help="FDP admin email")
    parser.add_argument("--password", default=FDP_PASSWORD, help="FDP admin password")

    args = parser.parse_args()

    publish_to_fdp(
        base_url=args.url,
        dry_run=not args.publish,
    )


if __name__ == "__main__":
    main()
