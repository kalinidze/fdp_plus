"""
Fetch sample metadata records from DataCite REST API.
Saves raw JSON responses to data/source/datacite/.
"""

import json
import time
from pathlib import Path

import requests

API_BASE = "https://api.datacite.org/dois"
OUTPUT_DIR = Path(__file__).parent.parent / "data" / "source" / "datacite"

# Search queries for research datasets with DOIs
QUERIES = [
    ("query=climate+observation&resource-type-id=dataset", 5),
    ("query=protein+structure+dataset&resource-type-id=dataset", 5),
    ("query=earthquake+seismic&resource-type-id=dataset", 5),
    ("query=neural+network+benchmark&resource-type-id=dataset", 3),
    ("query=clinical+study+health&resource-type-id=dataset", 2),
]

MAX_RECORDS = 20


def fetch_records(query_params: str, size: int) -> list[dict]:
    """Fetch records from DataCite API."""
    url = f"{API_BASE}?{query_params}&page[size]={size}&sort=-created"
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    return resp.json().get("data", [])


def save_record(record: dict, index: int):
    """Save a single DataCite record as JSON."""
    doi = record.get("id", str(index)).replace("/", "_")
    path = OUTPUT_DIR / f"datacite_{doi}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(record, f, indent=2, ensure_ascii=False)
    return path


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    seen_ids = set()
    saved = 0

    for query_params, size in QUERIES:
        if saved >= MAX_RECORDS:
            break
        print(f"Fetching DataCite: {query_params[:50]}..., size={size}")
        try:
            records = fetch_records(query_params, size)
        except requests.RequestException as e:
            print(f"  Error: {e}")
            continue

        for rec in records:
            if saved >= MAX_RECORDS:
                break
            rec_id = rec.get("id", "")
            if rec_id in seen_ids:
                continue
            seen_ids.add(rec_id)
            path = save_record(rec, saved)
            attrs = rec.get("attributes", {})
            title_list = attrs.get("titles", [{}])
            title = title_list[0].get("title", "?")[:60] if title_list else "?"
            print(f"  [{saved+1}] {rec_id}: {title}")
            saved += 1

        time.sleep(1)  # rate limit courtesy

    print(f"\nSaved {saved} DataCite records to {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
