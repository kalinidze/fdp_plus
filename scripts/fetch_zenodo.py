"""
Fetch sample metadata records from Zenodo REST API.
Saves raw JSON responses to data/source/zenodo/.
"""

import json
import time
from pathlib import Path

import requests

API_BASE = "https://zenodo.org/api/records"
OUTPUT_DIR = Path(__file__).parent.parent / "data" / "source" / "zenodo"

# Search queries covering multiple disciplines for cross-domain demonstration
QUERIES = [
    ("climate", 5),
    ("genomics dataset", 5),
    ("machine learning benchmark", 5),
    ("seismology waveform", 3),
    ("clinical trial", 2),
]

MAX_RECORDS = 20


def fetch_records(query: str, size: int) -> list[dict]:
    """Fetch records from Zenodo search API."""
    params = {
        "q": query,
        "type": "dataset",
        "size": size,
        "sort": "mostrecent",
        "status": "published",
    }
    resp = requests.get(API_BASE, params=params, timeout=30)
    resp.raise_for_status()
    return resp.json().get("hits", {}).get("hits", [])


def save_record(record: dict, index: int):
    """Save a single Zenodo record as JSON."""
    rec_id = record.get("id", index)
    path = OUTPUT_DIR / f"zenodo_{rec_id}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(record, f, indent=2, ensure_ascii=False)
    return path


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    seen_ids = set()
    saved = 0

    for query, size in QUERIES:
        if saved >= MAX_RECORDS:
            break
        print(f"Fetching Zenodo: q='{query}', size={size}")
        try:
            records = fetch_records(query, size)
        except requests.RequestException as e:
            print(f"  Error: {e}")
            continue

        for rec in records:
            if saved >= MAX_RECORDS:
                break
            rec_id = rec.get("id")
            if rec_id in seen_ids:
                continue
            seen_ids.add(rec_id)
            path = save_record(rec, saved)
            title = rec.get("metadata", {}).get("title", "?")[:60]
            print(f"  [{saved+1}] {rec_id}: {title}")
            saved += 1

        time.sleep(1)  # rate limit courtesy

    print(f"\nSaved {saved} Zenodo records to {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
