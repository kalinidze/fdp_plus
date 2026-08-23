"""Short-scope reproducible experiment harness for fdp_plus.

Implements the RFC "Готовность fdp_plus к воспроизводимому короткому
эксперименту": a single runner with symmetric baseline/full chains,
frozen replay bundle, assertion ledger, named Core SHACL shapes,
canonical hashing, allowlist logging and an idempotent FDP contract.

Scope: dataset metadata only. Legacy scripts/ are intentionally untouched.
"""

__version__ = "0.1.0"
