# RI-AP Prototype Pipeline
# Usage: make all | make fetch | make transform | make validate | make evaluate

PYTHON = python3
VENV = .venv/bin/activate

.PHONY: all fetch transform validate evaluate publish fdp-up fdp-down clean

all: fetch transform validate evaluate
	@echo "\n=== Pipeline complete ==="

fetch:
	@echo "=== Fetching source records ==="
	source $(VENV) && $(PYTHON) scripts/fetch_zenodo.py
	source $(VENV) && $(PYTHON) scripts/fetch_datacite.py

transform:
	@echo "=== Transforming to RI-AP RDF ==="
	source $(VENV) && $(PYTHON) scripts/transform.py

validate:
	@echo "=== Validating against SHACL shapes ==="
	source $(VENV) && $(PYTHON) scripts/validate.py data/transformed/all_transformed.ttl
	@echo "\n--- Per-source validation ---"
	source $(VENV) && $(PYTHON) scripts/validate.py data/transformed/zenodo_transformed.ttl --format json > data/transformed/zenodo_validation.json
	source $(VENV) && $(PYTHON) scripts/validate.py data/transformed/datacite_transformed.ttl --format json > data/transformed/datacite_validation.json
	@echo "JSON reports saved to data/transformed/"

evaluate:
	@echo "=== Running FAIR evaluation ==="
	source $(VENV) && $(PYTHON) scripts/evaluate.py

publish-dry:
	@echo "=== Generating FDP payloads (dry run) ==="
	source $(VENV) && $(PYTHON) scripts/publish.py

publish:
	@echo "=== Publishing to FDP ==="
	source $(VENV) && $(PYTHON) scripts/publish.py --publish

fdp-up:
	docker compose up -d
	@echo "FDP available at http://localhost:8080"

fdp-down:
	docker compose down

clean:
	rm -rf data/source/zenodo/*.json data/source/datacite/*.json
	rm -rf data/transformed/*.ttl data/transformed/*.json
	rm -rf data/evaluation/*
	rm -rf data/fdp_payloads/*
