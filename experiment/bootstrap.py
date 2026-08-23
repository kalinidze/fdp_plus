"""Bootstrap: build the hashed replay bundle once; measured runs read
only the bundle with networking banned.

Bundle layout (under data/private/bundle/ — RawRecord is closed storage,
never exported; retention is the researcher's decision, see RFC open
question 1):

    bundle/
      raw/<object_id>.json          raw records (closed)
      passports.json                SourcePassport per object (canonical)
      bundle_manifest.json          hashes of everything + bundle_digest

The corpus file (experiment/config/corpus.json) pins object_id ->
source file mapping and is frozen before measurement.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List

from .canon import file_sha256, jcs_bytes, json_sha256, replay_digest
from .model import SourcePassport

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CORPUS_PATH = PROJECT_ROOT / "experiment" / "config" / "corpus.json"
DEFAULT_BUNDLE_DIR = PROJECT_ROOT / "data" / "private" / "bundle"


def git_commit(root: Path = PROJECT_ROOT) -> str:
    out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root,
                         capture_output=True, text=True, check=True)
    return out.stdout.strip()


def load_corpus(path: Path = CORPUS_PATH) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def build_bundle(corpus: dict, bundle_dir: Path = DEFAULT_BUNDLE_DIR,
                 root: Path = PROJECT_ROOT) -> dict:
    """Copy raw corpus records into the closed bundle and hash everything."""
    raw_dir = Path(bundle_dir) / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    commit = git_commit(root)

    passports: List[dict] = []
    named: Dict[str, str] = {}

    for obj in corpus["objects"]:
        src_path = root / obj["path"]
        dst = raw_dir / f"{obj['object_id']}.json"
        shutil.copyfile(src_path, dst)
        blob_sha = file_sha256(dst)
        named[f"raw/{obj['object_id']}.json"] = blob_sha
        passports.append(SourcePassport(
            object_id=obj["object_id"],
            source=obj["source"],
            acquisition_mode="legacy-repository-snapshot",
            retrieved_at="unknown",  # value is never invented
            repo_commit=commit,
            blob_sha256=blob_sha,
            source_path=obj["path"],
        ).to_json())

    passports_doc = {"passports": passports}
    (Path(bundle_dir) / "passports.json").write_bytes(jcs_bytes(passports_doc))
    named["passports.json"] = json_sha256(passports_doc)

    # freeze profiles and forms into the digest
    for rel in ("profiles/ri-ap.ttl", "profiles/rico.ttl",
                "shapes/experiment/core-named.shacl.ttl",
                "shapes/experiment/fdp-named.shacl.ttl"):
        named[rel] = file_sha256(root / rel)

    lockfile = root / "requirements.txt"
    named["requirements.txt"] = file_sha256(lockfile)
    named["corpus.json"] = json_sha256(corpus)

    digest = replay_digest(named)
    manifest = {
        "bundle_version": "b1",
        "repo_commit": commit,
        "artifact_sha256": dict(sorted(named.items())),
        "bundle_digest": digest,
    }
    (Path(bundle_dir) / "bundle_manifest.json").write_bytes(jcs_bytes(manifest))
    return manifest


def verify_bundle(bundle_dir: Path = DEFAULT_BUNDLE_DIR,
                  root: Path = PROJECT_ROOT) -> dict:
    """Re-hash bundle contents and check the recorded digest."""
    manifest = json.loads((Path(bundle_dir) / "bundle_manifest.json")
                          .read_text(encoding="utf-8"))
    named = {}
    for rel, recorded in manifest["artifact_sha256"].items():
        if rel == "corpus.json":
            named[rel] = json_sha256(load_corpus())
        elif rel == "passports.json":
            doc = json.loads((Path(bundle_dir) / rel).read_text("utf-8"))
            named[rel] = json_sha256(doc)
        elif rel.startswith("raw/"):
            named[rel] = file_sha256(Path(bundle_dir) / rel)
        else:
            named[rel] = file_sha256(root / rel)
        if named[rel] != recorded:
            raise ValueError(f"bundle artifact hash mismatch: {rel}")
    if replay_digest(named) != manifest["bundle_digest"]:
        raise ValueError("bundle digest mismatch")
    return manifest


def read_raw(bundle_dir: Path, object_id: str, expected_sha: str) -> dict:
    """Read one raw record from the bundle, verifying its hash."""
    p = Path(bundle_dir) / "raw" / f"{object_id}.json"
    actual = file_sha256(p)
    if actual != expected_sha:
        raise ValueError(f"raw record {object_id}: hash mismatch")
    return json.loads(p.read_text(encoding="utf-8"))
