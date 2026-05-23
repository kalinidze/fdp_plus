"""
FDP Seed Script — waits for FDP to be healthy, transforms data, publishes.
Used as Docker init container entrypoint.
"""

import os
import sys
import time

import requests

# Allow overriding FDP URL via env (inside Docker: http://fdp)
FDP_URL = os.environ.get("FDP_URL", "http://localhost:8080")
FDP_EMAIL = os.environ.get("FDP_EMAIL", "albert.einstein@example.com")
FDP_PASSWORD = os.environ.get("FDP_PASSWORD", "password")
MAX_WAIT = int(os.environ.get("FDP_WAIT_SECONDS", "120"))


def wait_for_fdp():
    """Poll FDP root until it responds 200."""
    print(f"Waiting for FDP at {FDP_URL} (max {MAX_WAIT}s)...")
    start = time.time()
    while time.time() - start < MAX_WAIT:
        try:
            resp = requests.get(FDP_URL, timeout=5)
            if resp.status_code == 200:
                print(f"FDP ready after {time.time() - start:.0f}s")
                return True
        except requests.ConnectionError:
            pass
        time.sleep(3)
    print("FDP did not become ready in time.")
    return False


def already_seeded():
    """Check if data is already published (catalogs exist)."""
    try:
        resp = requests.get(
            f"{FDP_URL}/catalog",
            headers={"Accept": "application/json"},
            timeout=10,
        )
        if resp.status_code == 200 and resp.text.strip() not in ("", "[]"):
            return True
    except Exception:
        pass
    return False


def main():
    if not wait_for_fdp():
        sys.exit(1)

    if already_seeded():
        print("FDP already has data — skipping seed.")
        return

    # Run transform first (in case transformed data is stale or missing)
    print("\n=== Transforming source data ===")
    from scripts.transform import transform_all
    transform_all()

    # Publish to FDP
    print("\n=== Publishing to FDP ===")
    # Override publish.py defaults with our env-based URLs
    import scripts.publish as pub
    pub.FDP_URL = FDP_URL
    pub.FDP_INTERNAL = os.environ.get("FDP_INTERNAL", "http://fdp")
    pub.FDP_EMAIL = FDP_EMAIL
    pub.FDP_PASSWORD = FDP_PASSWORD
    pub.publish_to_fdp(base_url=FDP_URL, dry_run=False)

    print("\n=== Seed complete ===")


if __name__ == "__main__":
    main()
