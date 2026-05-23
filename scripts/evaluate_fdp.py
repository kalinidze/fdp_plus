"""
FDP Accessibility Evaluation Script
Tests real FDP endpoints to verify FAIR accessibility indicators.
Produces per-record accessibility scores for the paper.
"""

import json
import time
from pathlib import Path

import requests
from rdflib import Graph

PROJECT_ROOT = Path(__file__).parent.parent
FDP_URL = "http://localhost:8080"


def test_endpoint(url, accept="text/turtle"):
    """Test if an endpoint responds with the correct content type."""
    try:
        resp = requests.get(url, headers={"Accept": accept}, timeout=10)
        return {
            "url": url,
            "status": resp.status_code,
            "content_type": resp.headers.get("Content-Type", ""),
            "size": len(resp.content),
            "ok": resp.status_code == 200,
        }
    except requests.RequestException as e:
        return {
            "url": url,
            "status": 0,
            "error": str(e),
            "ok": False,
        }


def test_content_negotiation(url):
    """Test multiple content types for content negotiation."""
    formats = {
        "text/turtle": "turtle",
        "application/ld+json": "json-ld",
        "application/rdf+xml": "rdf/xml",
        "text/html": "html",
    }
    results = {}
    for accept, label in formats.items():
        result = test_endpoint(url, accept)
        results[label] = {
            "ok": result["ok"],
            "content_type": result.get("content_type", ""),
        }
    return results


def test_ldp_navigation(base_url):
    """Test LDP container navigation (FDP -> Catalog -> Dataset)."""
    results = {"fdp": None, "catalogs": [], "datasets": []}

    # Test FDP root
    fdp_result = test_endpoint(base_url)
    results["fdp"] = fdp_result

    if not fdp_result["ok"]:
        return results

    # Parse FDP root to find catalogs
    g = Graph()
    resp = requests.get(base_url, headers={"Accept": "text/turtle"}, timeout=10)
    g.parse(data=resp.text, format="turtle")

    FDP_O = "https://w3id.org/fdp/fdp-o#"
    catalog_urls = []
    for s, p, o in g:
        if str(p) == f"{FDP_O}metadataCatalog":
            catalog_urls.append(str(o))

    # Test each catalog
    for cat_url in catalog_urls:
        ext_url = cat_url.replace("http://localhost", base_url)
        cat_result = test_endpoint(ext_url)
        results["catalogs"].append(cat_result)

        if cat_result["ok"]:
            # Parse catalog to find datasets
            cat_g = Graph()
            cat_resp = requests.get(ext_url, headers={"Accept": "text/turtle"}, timeout=10)
            cat_g.parse(data=cat_resp.text, format="turtle")

            for s, p, o in cat_g:
                if str(p) == "http://www.w3.org/ns/dcat#dataset":
                    ds_ext = str(o).replace("http://localhost", base_url)
                    ds_result = test_endpoint(ds_ext)
                    results["datasets"].append(ds_result)

    return results


def run_evaluation():
    """Run full FDP accessibility evaluation."""
    print("=" * 60)
    print("FDP Accessibility Evaluation")
    print("=" * 60)
    print(f"Target: {FDP_URL}")
    print()

    # 1. FDP Root accessibility
    print("1. FDP Root Endpoint")
    root = test_endpoint(FDP_URL)
    print(f"   Status: {root['status']} {'OK' if root['ok'] else 'FAIL'}")
    print(f"   Size: {root.get('size', 0)} bytes")

    # 2. Content negotiation
    print("\n2. Content Negotiation (FDP root)")
    conneg = test_content_negotiation(FDP_URL)
    for fmt, result in conneg.items():
        status = "OK" if result["ok"] else "FAIL"
        print(f"   {fmt}: {status} ({result.get('content_type', 'N/A')})")

    # 3. LDP Navigation
    print("\n3. LDP Navigation Test")
    ldp = test_ldp_navigation(FDP_URL)
    print(f"   FDP root: {'OK' if ldp['fdp']['ok'] else 'FAIL'}")
    print(f"   Catalogs found: {len(ldp['catalogs'])}")

    cat_ok = sum(1 for c in ldp["catalogs"] if c["ok"])
    print(f"   Catalogs accessible: {cat_ok}/{len(ldp['catalogs'])}")

    ds_ok = sum(1 for d in ldp["datasets"] if d["ok"])
    ds_total = len(ldp["datasets"])
    print(f"   Datasets found: {ds_total}")
    print(f"   Datasets accessible: {ds_ok}/{ds_total}")

    # 4. Per-dataset resolution test
    print(f"\n4. Per-Dataset Resolution")
    for i, ds in enumerate(ldp["datasets"]):
        status = "OK" if ds["ok"] else f"FAIL({ds.get('status', 'err')})"
        print(f"   [{i+1}/{ds_total}] {status} - {ds['url'][-40:]}")

    # 5. Summary scores
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)

    total_endpoints = 1 + len(ldp["catalogs"]) + ds_total  # FDP + catalogs + datasets
    accessible = (1 if ldp["fdp"]["ok"] else 0) + cat_ok + ds_ok
    access_rate = accessible / total_endpoints * 100 if total_endpoints > 0 else 0

    conneg_ok = sum(1 for r in conneg.values() if r["ok"])
    conneg_rate = conneg_ok / len(conneg) * 100

    print(f"  Endpoint accessibility: {accessible}/{total_endpoints} ({access_rate:.1f}%)")
    print(f"  Content negotiation:    {conneg_ok}/{len(conneg)} formats ({conneg_rate:.1f}%)")
    print(f"  LDP navigation:         {'PASS' if cat_ok > 0 and ds_ok > 0 else 'FAIL'}")
    print(f"  Protocol:               HTTP/REST (W3C LDP)")

    # RDA FDMM accessibility scores
    print(f"\n  RDA FDMM Accessibility Scores (After - FDP):")
    a1_01m = 2.0 if ds_ok == ds_total else (1.0 if ds_ok > 0 else 0.0)
    a1_03m = 2.0 if ds_ok == ds_total else (1.0 if ds_ok > 0 else 0.0)
    a1_04m = 2.0  # HTTP/REST is W3C standard regardless
    print(f"    A1-01M (access info):           {a1_01m:.2f}")
    print(f"    A1-03M (identifier resolves):   {a1_03m:.2f}")
    print(f"    A1-04M (standard protocol):     {a1_04m:.2f}")

    # Save results
    results = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "fdp_url": FDP_URL,
        "root_accessible": ldp["fdp"]["ok"],
        "catalogs": {
            "total": len(ldp["catalogs"]),
            "accessible": cat_ok,
        },
        "datasets": {
            "total": ds_total,
            "accessible": ds_ok,
            "rate": ds_ok / ds_total * 100 if ds_total > 0 else 0,
        },
        "content_negotiation": conneg,
        "ldp_navigation": cat_ok > 0 and ds_ok > 0,
        "rda_fdmm_scores": {
            "A1-01M": a1_01m,
            "A1-03M": a1_03m,
            "A1-04M": a1_04m,
        },
        "per_dataset": [
            {"url": d["url"], "ok": d["ok"], "status": d.get("status", 0)}
            for d in ldp["datasets"]
        ],
    }

    out_path = PROJECT_ROOT / "data" / "evaluation" / "fdp_accessibility.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w") as f:
        json.dump(results, f, indent=2)

    print(f"\n  Results saved to {out_path}")
    return results


if __name__ == "__main__":
    run_evaluation()
