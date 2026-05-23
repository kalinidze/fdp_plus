# RI-AP: Reference Architecture for Semantic Layers in FAIR Research Infrastructures

Prototype implementation for the paper submitted to DAMDID/RCDL 2026.

## What This Is

A complete pipeline that takes research metadata from Zenodo and DataCite, transforms it into FAIR-compliant RDF, validates it with tiered SHACL shapes, publishes it to a FAIR Data Point, and measures FAIR improvement.

**Key artifacts:**
- **RI-AP** — a domain-agnostic application profile based on DCAT v3
- **RICo** — a lightweight ontology bridging DCAT, CERIF, and OIL-E
- **Tiered SHACL** — Core / Extended / FDP / Community conformance levels
- **Domain enrichment** — ENVO, EDAM, AGROVOC via SKOS concept mappings

## Project Structure

```
scripts/           Pipeline scripts
  transform.py       Transform 40 records to RI-AP RDF (1,802 triples)
  validate.py        Tiered SHACL validation
  evaluate.py        RDA FDMM before/after scoring (14 indicators)
  evaluate_shacl.py  Per-record SHACL conformance
  publish.py         Publish to FAIR Data Point
  evaluate_fdp.py    Verify FDP accessibility
  fetch_zenodo.py    Harvest from Zenodo REST API
  fetch_datacite.py  Harvest from DataCite REST API
  mcp_server.py      MCP server (5 tools via FastMCP)
  seed_fdp.py        Auto-seed FDP on first Docker launch

shapes/            Tiered SHACL shape files
  ri-ap-core.shacl.ttl          Core (sh:Violation) — all RI nodes
  ri-ap-extended.shacl.ttl      Extended (sh:Warning) — mature nodes
  ri-ap-fdp.shacl.ttl           FDP-specific (sh:Warning)
  community-earth.shacl.ttl     Earth science (sh:Info)
  community-biomedical.shacl.ttl  Biomedical (sh:Info)
  community-ml.shacl.ttl        Machine learning (sh:Info)

profiles/          Ontology and profile definitions
  ri-ap.ttl                RI-AP profile description
  rico.ttl                 RICo ontology (10 classes, 5 properties)
  rico-dcat-alignment.ttl  RICo–CERIF–FRAPO alignment

data/source/       Raw JSON metadata (20 Zenodo + 20 DataCite records)

services/          Docker services
  dashboard/         FastAPI dashboard (dark theme, dataset browser)
  riap/              MCP server + init container image

config/            FDP configuration (RDF4J Native Store)
paper/             LaTeX source (LLNCS format) + BibTeX references
```

## Quick Start (Local)

```bash
# Create virtual environment and install dependencies
uv venv && uv pip install -r requirements.txt

# Run the full pipeline
uv run python scripts/transform.py        # Transform → data/transformed/
uv run python scripts/validate.py data/transformed/all_transformed.ttl
uv run python scripts/evaluate.py         # FAIR evaluation
uv run python scripts/evaluate_shacl.py   # Per-record SHACL conformance
```

Or with Make:
```bash
make all
```

## Quick Start (Docker)

```bash
docker compose up -d
```

Starts 6 services:
| Port | Service |
|------|---------|
| 3000 | Dashboard — browse datasets, FAIR scores |
| 8080 | FDP REST API (Turtle / JSON-LD / RDF+XML) |
| 8088 | FDP Browser UI |
| 8090 | MCP Server (SSE transport for AI agents) |

The init container seeds the FDP with transformed data on first launch.

Default FDP login: `albert.einstein@example.com` / `password`

## Results

| Metric | Value |
|--------|-------|
| Records processed | 40 (20 Zenodo + 20 DataCite) |
| RDF triples | 1,802 |
| Core SHACL pass rate | 100% |
| FAIR improvement (overall) | +37% (1.46 → 2.00) |
| Interoperability gain | +153% (0.79 → 2.00) |
| FDP endpoints verified | 43/43 |

## Dependencies

- Python 3.12+
- rdflib >= 7.0, pyshacl >= 0.26, requests
- fastmcp (MCP server)
- fastapi, uvicorn, jinja2 (dashboard)
- Docker & Docker Compose (for FDP deployment)

## License

MIT
