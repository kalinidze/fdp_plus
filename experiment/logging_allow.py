"""Allowlist logger and artifact scanner.

The single logger permits only these fields:
``run`` (pseudonymous alias), ``stage``, ``event``, ``status``,
``alias`` (object pseudonym), ``duration_ms``, ``hash``, ``error_code``.

The scanner checks captured stdout, stderr and exportable artifacts:
- every log line must be JCS-shaped JSON with allowlisted keys only;
- no secrets (tokens, passwords, authorization headers, emails);
- no ``technical-default`` markers outside the closed journal.

``RawRecord`` content is controlled separately and never logged.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import IO, Iterable, List, Optional

from .canon import jcs_bytes

ALLOWED_KEYS = {
    "run", "stage", "event", "status", "alias",
    "duration_ms", "hash", "error_code",
}

ALLOWED_STATUS = {"ok", "error", "skipped", "start", "end"}

_STAGES = {
    "bootstrap", "transform", "validate", "package",
    "publish", "resolve", "republish", "metrics", "runner",
}

_ALIAS_RE = re.compile(r"^(run|obj|ns)-[a-z0-9][a-z0-9-]{0,63}$")
_HEX_RE = re.compile(r"^[0-9a-f]{8,64}$")
_ERROR_CODE_RE = re.compile(r"^E[A-Z0-9_]{2,40}$")

SECRET_PATTERNS = [
    re.compile(r"(?i)bearer\s+[a-z0-9._\-]+"),
    re.compile(r"(?i)(password|passwd|secret|api[_-]?key|token)\s*[:=]\s*\S+"),
    re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"),  # emails
    re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9._-]{10,}"),       # JWT
]

DEFAULT_MARKER = "technical-default"


class LoggingViolation(ValueError):
    pass


class AllowlistLogger:
    """Structured logger emitting one canonical JSON object per line."""

    def __init__(self, run_alias: str, stream: Optional[IO[str]] = None,
                 sink_path: Optional[Path] = None):
        if not _ALIAS_RE.match(run_alias):
            raise LoggingViolation(f"run alias {run_alias!r} is not a valid pseudonym")
        self.run_alias = run_alias
        self.stream = stream if stream is not None else sys.stdout
        self.sink_path = sink_path
        if sink_path is not None:
            sink_path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, **fields) -> str:
        fields.setdefault("run", self.run_alias)
        self._check(fields)
        line = jcs_bytes(fields).decode("utf-8")
        print(line, file=self.stream)
        if self.sink_path is not None:
            with open(self.sink_path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        return line

    @staticmethod
    def _check(fields: dict) -> None:
        extra = set(fields) - ALLOWED_KEYS
        if extra:
            raise LoggingViolation(f"non-allowlisted log keys: {sorted(extra)}")
        if "run" in fields and not _ALIAS_RE.match(str(fields["run"])):
            raise LoggingViolation("run must be a pseudonymous alias")
        if "alias" in fields and not _ALIAS_RE.match(str(fields["alias"])):
            raise LoggingViolation("alias must be a pseudonym like obj-01")
        if "stage" in fields and fields["stage"] not in _STAGES:
            raise LoggingViolation(f"unknown stage {fields['stage']!r}")
        if "status" in fields and fields["status"] not in ALLOWED_STATUS:
            raise LoggingViolation(f"status {fields['status']!r} not allowed")
        if "duration_ms" in fields and not isinstance(fields["duration_ms"], int):
            raise LoggingViolation("duration_ms must be an integer")
        if "hash" in fields and not _HEX_RE.match(str(fields["hash"])):
            raise LoggingViolation("hash must be lowercase hex")
        if "error_code" in fields and not _ERROR_CODE_RE.match(str(fields["error_code"])):
            raise LoggingViolation("error_code must match E[A-Z0-9_]+")
        if "event" in fields and not re.match(r"^[a-z][a-z0-9_.-]{0,63}$", str(fields["event"])):
            raise LoggingViolation("event must be a short lowercase token")


def scan_log_text(text: str) -> List[str]:
    """Validate captured stdout/stderr of a measured run."""
    problems: List[str] = []
    for i, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            problems.append(f"line {i}: not structured JSON")
            continue
        if not isinstance(obj, dict):
            problems.append(f"line {i}: not a JSON object")
            continue
        extra = set(obj) - ALLOWED_KEYS
        if extra:
            problems.append(f"line {i}: non-allowlisted keys {sorted(extra)}")
    problems.extend(scan_secrets(text, "log"))
    return problems


def scan_secrets(text: str, label: str) -> List[str]:
    problems = []
    for pat in SECRET_PATTERNS:
        m = pat.search(text)
        if m:
            problems.append(f"{label}: secret-like content matches {pat.pattern!r}")
    return problems


def scan_export_artifact(path: Path) -> List[str]:
    """Check one exportable artifact: no secrets, no technical defaults."""
    problems: List[str] = []
    try:
        text = Path(path).read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return [f"{path}: exportable artifact is not UTF-8 text"]
    if DEFAULT_MARKER in text:
        problems.append(f"{path}: contains '{DEFAULT_MARKER}' outside closed journal")
    problems.extend(scan_secrets(text, str(path)))
    return problems


def scan_export_tree(root: Path, exclude: Iterable[str] = ("private",)) -> List[str]:
    problems: List[str] = []
    for p in sorted(Path(root).rglob("*")):
        if p.is_dir():
            continue
        if any(part in exclude for part in p.parts):
            continue
        problems.extend(scan_export_artifact(p))
    return problems
