"""
RI-AP MCP Server
Exposes transformed DCAT metadata as Model Context Protocol tools
for AI agent consumption. Demo implementation for DAMDID 2026 paper.

Requires: pip install fastmcp rdflib
Run: python scripts/mcp_server.py
"""

import json
import os
from pathlib import Path

from rdflib import Graph, Namespace, URIRef, Literal
from rdflib.namespace import RDF, RDFS, DCTERMS, FOAF, XSD

try:
    from fastmcp import FastMCP
except ImportError:
    raise SystemExit(
        "fastmcp not installed. Install with: uv pip install fastmcp"
    )

DCAT = Namespace("http://www.w3.org/ns/dcat#")
SKOS = Namespace("http://www.w3.org/2004/02/skos/core#")
PROV = Namespace("http://www.w3.org/ns/prov#")
THEME = Namespace("http://publications.europa.eu/resource/authority/data-theme/")

PROJECT_ROOT = Path(__file__).parent.parent
TTL_PATH = Path(os.environ.get(
    "RIAP_TTL_PATH",
    str(PROJECT_ROOT / "data" / "transformed" / "all_transformed.ttl"),
))

# Load graph once at startup
_graph = Graph()
if TTL_PATH.exists():
    _graph.parse(str(TTL_PATH), format="turtle")

mcp = FastMCP("RI-AP Metadata Server")


def _dataset_summary(g: Graph, ds: URIRef) -> dict:
    """Extract key metadata fields for a dataset URI."""
    def first(pred):
        for o in g.objects(ds, pred):
            return str(o)
        return None

    themes = [str(o) for o in g.objects(ds, DCAT.theme)]
    keywords = [str(o) for o in g.objects(ds, DCAT.keyword)]
    creators = []
    for c in g.objects(ds, DCTERMS.creator):
        name = None
        for n in g.objects(c, FOAF.name):
            name = str(n)
        if name:
            creators.append(name)

    return {
        "uri": str(ds),
        "title": first(DCTERMS.title),
        "description": first(DCTERMS.description),
        "issued": first(DCTERMS.issued),
        "modified": first(DCTERMS.modified),
        "identifier": first(DCTERMS.identifier),
        "license": first(DCTERMS.license),
        "publisher": first(DCTERMS.publisher),
        "creators": creators,
        "themes": themes,
        "keywords": keywords,
    }


@mcp.tool()
def search_datasets(query: str) -> str:
    """Search datasets by keyword in title, description, or keywords.

    Args:
        query: Search term to match against dataset metadata.
    """
    query_lower = query.lower()
    results = []

    for ds in _graph.subjects(RDF.type, DCAT.Dataset):
        summary = _dataset_summary(_graph, ds)
        searchable = " ".join(
            filter(None, [
                summary["title"],
                summary["description"],
                " ".join(summary["keywords"]),
            ])
        ).lower()

        if query_lower in searchable:
            results.append({
                "uri": summary["uri"],
                "title": summary["title"],
                "keywords": summary["keywords"][:5],
            })

    return json.dumps({"query": query, "count": len(results), "results": results}, indent=2)


@mcp.tool()
def get_dataset_metadata(uri: str) -> str:
    """Get full metadata for a specific dataset by its URI.

    Args:
        uri: The dataset URI (e.g. https://w3id.org/riap/data/zenodo/dataset-123).
    """
    ds = URIRef(uri)
    if not any(_graph.triples((ds, RDF.type, DCAT.Dataset))):
        return json.dumps({"error": f"Dataset not found: {uri}"})

    summary = _dataset_summary(_graph, ds)

    # Add distributions
    distributions = []
    for dist in _graph.objects(ds, DCAT.distribution):
        d = {}
        for p, o in _graph.predicate_objects(dist):
            key = str(p).rsplit("/", 1)[-1].rsplit("#", 1)[-1]
            d[key] = str(o)
        distributions.append(d)
    summary["distributions"] = distributions

    # Add access services
    services = []
    for svc in _graph.objects(ds, DCAT.accessService):
        s = {}
        for p, o in _graph.predicate_objects(svc):
            key = str(p).rsplit("/", 1)[-1].rsplit("#", 1)[-1]
            s[key] = str(o)
        services.append(s)
    summary["access_services"] = services

    return json.dumps(summary, indent=2)


@mcp.tool()
def list_by_theme(theme: str) -> str:
    """List datasets matching an EU Data Theme code.

    Args:
        theme: EU Data Theme code (ENVI, HEAL, TECH, ENER, AGRI, ECON, SOCI).
    """
    theme_uri = THEME[theme.upper()]
    results = []

    for ds in _graph.subjects(DCAT.theme, theme_uri):
        if any(_graph.triples((ds, RDF.type, DCAT.Dataset))):
            title = None
            for o in _graph.objects(ds, DCTERMS.title):
                title = str(o)
            results.append({"uri": str(ds), "title": title})

    return json.dumps(
        {"theme": theme.upper(), "theme_uri": str(theme_uri), "count": len(results), "datasets": results},
        indent=2,
    )


@mcp.tool()
def get_fair_score(uri: str) -> str:
    """Compute a basic FAIR indicator summary for a dataset.

    Args:
        uri: The dataset URI.
    """
    ds = URIRef(uri)
    if not any(_graph.triples((ds, RDF.type, DCAT.Dataset))):
        return json.dumps({"error": f"Dataset not found: {uri}"})

    indicators = {}

    # F1: Persistent identifier
    pid = None
    for o in _graph.objects(ds, DCTERMS.identifier):
        pid = str(o)
    indicators["F1_persistent_id"] = pid is not None and ("doi" in (pid or "").lower() or pid.startswith("http"))

    # F2: Rich metadata
    props = set()
    for p, o in _graph.predicate_objects(ds):
        props.add(str(p))
    indicators["F2_rich_metadata"] = len(props) >= 8

    # F3: Identifier in metadata
    indicators["F3_id_in_metadata"] = pid is not None

    # A1: Standard protocol
    indicators["A1_standard_protocol"] = any(_graph.objects(ds, DCAT.accessURL)) or any(
        _graph.objects(ds, DCAT.distribution)
    )

    # I1: Formal language (RDF)
    indicators["I1_formal_language"] = True  # It's in RDF

    # I2: FAIR vocabularies (DCAT, DCT)
    indicators["I2_fair_vocabularies"] = True

    # R1: License
    indicators["R1_license"] = any(_graph.objects(ds, DCTERMS.license))

    score = sum(1 for v in indicators.values() if v)
    total = len(indicators)

    return json.dumps(
        {"uri": uri, "score": f"{score}/{total}", "percentage": round(score / total * 100, 1), "indicators": indicators},
        indent=2,
    )


@mcp.tool()
def list_services() -> str:
    """List all registered dcat:DataService instances and their endpoints."""
    results = []
    for svc in _graph.subjects(RDF.type, DCAT.DataService):
        info = {"uri": str(svc)}
        for p, o in _graph.predicate_objects(svc):
            key = str(p).rsplit("/", 1)[-1].rsplit("#", 1)[-1]
            if key in ("title", "description", "endpointURL", "endpointDescription"):
                info[key] = str(o)
        # Count served datasets
        served = list(_graph.objects(svc, DCAT.servesDataset))
        info["serves_datasets"] = len(served)
        results.append(info)

    return json.dumps({"count": len(results), "services": results}, indent=2)


if __name__ == "__main__":
    port = int(os.environ.get("FASTMCP_PORT", "0"))
    if port:
        # Docker mode: run as SSE server on specified port
        mcp.run(transport="sse", host="0.0.0.0", port=port)
    else:
        # Local mode: stdio transport (default for Claude Desktop)
        mcp.run()
