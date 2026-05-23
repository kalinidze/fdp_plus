"""
RI-AP Demo Dashboard
Lightweight FastAPI app that reads the transformed TTL and presents
a browsable overview of datasets, FAIR scores, and services.
"""

import os
from pathlib import Path

from fastapi import FastAPI, Request, Query
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from rdflib import Graph, Namespace, URIRef
from rdflib.namespace import RDF, DCTERMS, FOAF, XSD

DCAT = Namespace("http://www.w3.org/ns/dcat#")
SKOS = Namespace("http://www.w3.org/2004/02/skos/core#")
THEME = Namespace("http://publications.europa.eu/resource/authority/data-theme/")

THEME_LABELS = {
    "ENVI": "Environment",
    "HEAL": "Health",
    "TECH": "Technology",
    "ENER": "Energy",
    "AGRI": "Agriculture",
    "ECON": "Economy",
    "SOCI": "Society",
}

TTL_PATH = Path(os.environ.get(
    "RIAP_TTL_PATH",
    "/app/data/transformed/all_transformed.ttl",
))
FDP_URL = os.environ.get("FDP_PUBLIC_URL", "http://localhost:8080")
FDP_CLIENT_URL = os.environ.get("FDP_CLIENT_URL", "http://localhost:8088")

app = FastAPI(title="RI-AP Dashboard")
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")

# Load graph
g = Graph()
if TTL_PATH.exists():
    g.parse(str(TTL_PATH), format="turtle")


def _first(subj, pred):
    for o in g.objects(subj, pred):
        return str(o)
    return None


def _get_datasets():
    datasets = []
    for ds in g.subjects(RDF.type, DCAT.Dataset):
        title = _first(ds, DCTERMS.title)
        desc = _first(ds, DCTERMS.description)
        issued = _first(ds, DCTERMS.issued)
        identifier = _first(ds, DCTERMS.identifier)
        license_uri = _first(ds, DCTERMS.license)

        themes = []
        for t in g.objects(ds, DCAT.theme):
            t_str = str(t)
            for code, label in THEME_LABELS.items():
                if t_str.endswith(code):
                    themes.append({"code": code, "label": label})
                    break

        keywords = [str(k) for k in g.objects(ds, DCAT.keyword)]

        # FAIR quick score
        props = set(str(p) for p, _ in g.predicate_objects(ds))
        has_pid = identifier and ("doi" in (identifier or "").lower() or identifier.startswith("http"))
        has_license = license_uri is not None
        fair_score = sum([
            has_pid,                    # F1
            len(props) >= 8,            # F2
            identifier is not None,     # F3
            any(g.objects(ds, DCAT.distribution)),  # A1
            True,                       # I1 (RDF)
            True,                       # I2 (FAIR vocab)
            has_license,                # R1
        ])

        # Source detection
        uri_str = str(ds)
        source = "zenodo" if "zenodo" in uri_str else "datacite" if "datacite" in uri_str else "unknown"

        datasets.append({
            "uri": str(ds),
            "title": title or "Untitled",
            "description": (desc or "")[:200],
            "issued": issued,
            "identifier": identifier,
            "license": license_uri,
            "themes": themes,
            "keywords": keywords[:6],
            "fair_score": fair_score,
            "fair_max": 7,
            "source": source,
        })

    datasets.sort(key=lambda d: d["title"])
    return datasets


def _get_services():
    services = []
    for svc in g.subjects(RDF.type, DCAT.DataService):
        services.append({
            "uri": str(svc),
            "title": _first(svc, DCTERMS.title),
            "description": _first(svc, DCTERMS.description),
            "endpoint": _first(svc, DCAT.endpointURL),
        })
    return services


def _get_stats(datasets):
    themes_count = {}
    sources_count = {}
    for d in datasets:
        for t in d["themes"]:
            themes_count[t["label"]] = themes_count.get(t["label"], 0) + 1
        sources_count[d["source"]] = sources_count.get(d["source"], 0) + 1

    avg_fair = sum(d["fair_score"] for d in datasets) / len(datasets) if datasets else 0

    return {
        "total_datasets": len(datasets),
        "total_triples": len(g),
        "total_services": len(_get_services()),
        "avg_fair_score": round(avg_fair, 1),
        "themes": dict(sorted(themes_count.items(), key=lambda x: -x[1])),
        "sources": sources_count,
    }


@app.get("/", response_class=HTMLResponse)
async def index(request: Request, q: str = "", theme: str = ""):
    datasets = _get_datasets()
    services = _get_services()
    stats = _get_stats(datasets)

    # Filter
    if q:
        q_lower = q.lower()
        datasets = [d for d in datasets if q_lower in (d["title"] + " " + d["description"] + " " + " ".join(d["keywords"])).lower()]
    if theme:
        datasets = [d for d in datasets if any(t["code"] == theme for t in d["themes"])]

    return templates.TemplateResponse(request, "index.html", {
        "datasets": datasets,
        "services": services,
        "stats": stats,
        "q": q,
        "theme": theme,
        "themes": THEME_LABELS,
        "fdp_url": FDP_URL,
        "fdp_client_url": FDP_CLIENT_URL,
    })


@app.get("/api/datasets", response_class=JSONResponse)
async def api_datasets(q: str = "", theme: str = ""):
    datasets = _get_datasets()
    if q:
        q_lower = q.lower()
        datasets = [d for d in datasets if q_lower in (d["title"] + " " + d["description"] + " " + " ".join(d["keywords"])).lower()]
    if theme:
        datasets = [d for d in datasets if any(t["code"] == theme for t in d["themes"])]
    return {"count": len(datasets), "datasets": datasets}


@app.get("/api/stats", response_class=JSONResponse)
async def api_stats():
    return _get_stats(_get_datasets())


@app.get("/health")
async def health():
    return {"status": "ok", "datasets": len(list(g.subjects(RDF.type, DCAT.Dataset))), "triples": len(g)}
