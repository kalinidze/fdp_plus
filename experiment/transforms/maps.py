"""Frozen deterministic mapping tables for the short-scope experiment.

Copied from scripts/transform.py at the base revision and frozen for the
experiment; hashed into the run manifest via the package source. Every
mapping is total-function-free: unmapped input yields NO assertion
(never a default).
"""

SPDX = "https://spdx.org/licenses/"
FILETYPE = "http://publications.europa.eu/resource/authority/file-type/"
THEME = "http://publications.europa.eu/resource/authority/data-theme/"
LANG = "http://publications.europa.eu/resource/authority/language/"
ACCESS = "http://publications.europa.eu/resource/authority/access-right/"

LICENSE_MAP = {
    "cc-by-4.0": SPDX + "CC-BY-4.0",
    "cc-by-sa-4.0": SPDX + "CC-BY-SA-4.0",
    "cc-by-nc-4.0": SPDX + "CC-BY-NC-4.0",
    "cc-by-nc-sa-4.0": SPDX + "CC-BY-NC-SA-4.0",
    "cc0-1.0": SPDX + "CC0-1.0",
    "cc-zero": SPDX + "CC0-1.0",
    "cc-by": SPDX + "CC-BY-4.0",
    "mit": SPDX + "MIT",
    "apache-2.0": SPDX + "Apache-2.0",
    "gpl-3.0": SPDX + "GPL-3.0-only",
}

FORMAT_MAP = {
    "csv": FILETYPE + "CSV",
    "json": FILETYPE + "JSON",
    "xml": FILETYPE + "XML",
    "pdf": FILETYPE + "PDF",
    "zip": FILETYPE + "ZIP",
    "hdf5": FILETYPE + "HDF",
    "netcdf": FILETYPE + "NETCDF",
    "nc": FILETYPE + "NETCDF",
    "tiff": FILETYPE + "TIFF",
    "tif": FILETYPE + "TIFF",
    "txt": FILETYPE + "TXT",
    "bin": FILETYPE + "BIN",
    "parquet": FILETYPE + "BIN",
    "xlsx": FILETYPE + "XLSX",
    "docx": FILETYPE + "DOCX",
    "mat": FILETYPE + "BIN",
    "gz": FILETYPE + "GZIP",
    "tsv": FILETYPE + "TSV",
}

LANGUAGE_MAP = {
    "eng": LANG + "ENG", "en": LANG + "ENG",
    "deu": LANG + "DEU", "de": LANG + "DEU",
    "fra": LANG + "FRA", "fr": LANG + "FRA",
    "spa": LANG + "SPA", "es": LANG + "SPA",
    "ita": LANG + "ITA", "it": LANG + "ITA",
    "por": LANG + "POR", "pt": LANG + "POR",
    "rus": LANG + "RUS", "ru": LANG + "RUS",
    "zho": LANG + "ZHO", "zh": LANG + "ZHO",
    "jpn": LANG + "JPN", "ja": LANG + "JPN",
}

ACCESS_MAP = {
    "open": ACCESS + "PUBLIC",
    "restricted": ACCESS + "RESTRICTED",
    "closed": ACCESS + "NON_PUBLIC",
    "embargoed": ACCESS + "RESTRICTED",
}

# Keyword-based theme classification (rule: rule-theme-kw-v1, full only).
THEME_KEYWORDS = {
    "ENVI": ["climate", "environment", "ocean", "sea", "atmosphere", "weather",
             "ecosystem", "biodiversity", "ecology", "pollution", "water",
             "forest", "land use", "soil", "earth", "geospatial", "seismic",
             "earthquake", "calving", "ice", "glacier", "wave"],
    "HEAL": ["health", "clinical", "medical", "disease", "patient", "drug",
             "pharmaceutical", "biomedical", "cardiac", "cancer", "genomic",
             "protein", "cell", "tissue", "patholog", "erythro", "lipid"],
    "TECH": ["machine learning", "neural network", "benchmark", "algorithm",
             "software", "computing", "deep learning",
             "artificial intelligence", "simulation", "model", "digital",
             "sensor", "robot"],
    "ENER": ["energy", "battery", "solar", "wind", "fuel", "electric",
             "capacitor", "edlc", "supercapacitor"],
    "AGRI": ["agriculture", "crop", "vineyard", "farm", "food", "plant",
             "starch", "grain", "seed"],
    "ECON": ["economic", "financial", "stock", "market", "trade",
             "investment"],
    "SOCI": ["social", "education", "higher education", "colorism", "race",
             "inequality", "survey"],
}
