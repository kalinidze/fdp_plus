"""
RI-AP Transformation Script (Mapping Layer C3)
Transforms raw Zenodo/DataCite JSON into RI-AP conformant RDF/Turtle.
Enriched version: maps domain-specific metadata (subjects, relations,
funding, spatial, temporal, resource types, languages).
"""

import json
import sys
import re
from pathlib import Path
from abc import ABC, abstractmethod
from urllib.parse import quote

from rdflib import Graph, Namespace, URIRef, Literal, BNode
from rdflib.namespace import RDF, RDFS, XSD, FOAF, DCTERMS

DCAT = Namespace("http://www.w3.org/ns/dcat#")
PROV = Namespace("http://www.w3.org/ns/prov#")
ADMS = Namespace("http://www.w3.org/ns/adms#")
RICO = Namespace("https://w3id.org/riap/ontology/rico/")
SKOS = Namespace("http://www.w3.org/2004/02/skos/core#")
SPDX_LIC = Namespace("https://spdx.org/licenses/")
ACCESS = Namespace("http://publications.europa.eu/resource/authority/access-right/")
FILETYPE = Namespace("http://publications.europa.eu/resource/authority/file-type/")
THEME = Namespace("http://publications.europa.eu/resource/authority/data-theme/")
LANG = Namespace("http://publications.europa.eu/resource/authority/language/")

PROJECT_ROOT = Path(__file__).parent.parent
ZENODO_DIR = PROJECT_ROOT / "data" / "source" / "zenodo"
DATACITE_DIR = PROJECT_ROOT / "data" / "source" / "datacite"
OUTPUT_DIR = PROJECT_ROOT / "data" / "transformed"

# Common license URI mappings
LICENSE_MAP = {
    "cc-by-4.0": SPDX_LIC["CC-BY-4.0"],
    "cc-by-sa-4.0": SPDX_LIC["CC-BY-SA-4.0"],
    "cc-by-nc-4.0": SPDX_LIC["CC-BY-NC-4.0"],
    "cc-by-nc-sa-4.0": SPDX_LIC["CC-BY-NC-SA-4.0"],
    "cc0-1.0": SPDX_LIC["CC0-1.0"],
    "cc-zero": SPDX_LIC["CC0-1.0"],
    "mit": SPDX_LIC["MIT"],
    "apache-2.0": SPDX_LIC["Apache-2.0"],
    "gpl-3.0": SPDX_LIC["GPL-3.0-only"],
}

# Format to EU File Type mapping
FORMAT_MAP = {
    "csv": FILETYPE["CSV"],
    "json": FILETYPE["JSON"],
    "xml": FILETYPE["XML"],
    "pdf": FILETYPE["PDF"],
    "zip": FILETYPE["ZIP"],
    "hdf5": FILETYPE["HDF"],
    "netcdf": FILETYPE["NETCDF"],
    "tiff": FILETYPE["TIFF"],
    "txt": FILETYPE["TXT"],
    "parquet": FILETYPE["BIN"],
    "bin": FILETYPE["BIN"],
}

# ISO 639 to EU Language vocabulary
LANGUAGE_MAP = {
    "eng": LANG["ENG"], "en": LANG["ENG"],
    "deu": LANG["DEU"], "de": LANG["DEU"],
    "fra": LANG["FRA"], "fr": LANG["FRA"],
    "spa": LANG["SPA"], "es": LANG["SPA"],
    "ita": LANG["ITA"], "it": LANG["ITA"],
    "por": LANG["POR"], "pt": LANG["POR"],
    "rus": LANG["RUS"], "ru": LANG["RUS"],
    "zho": LANG["ZHO"], "zh": LANG["ZHO"],
    "jpn": LANG["JPN"], "ja": LANG["JPN"],
}

# Keyword-based theme classification
THEME_KEYWORDS = {
    "ENVI": ["climate", "environment", "ocean", "sea", "atmosphere", "weather",
             "ecosystem", "biodiversity", "ecology", "pollution", "water",
             "forest", "land use", "soil", "earth", "geospatial", "seismic",
             "earthquake", "calving", "ice", "glacier", "wave"],
    "HEAL": ["health", "clinical", "medical", "disease", "patient", "drug",
             "pharmaceutical", "biomedical", "cardiac", "cancer", "genomic",
             "protein", "cell", "tissue", "patholog", "erythro", "lipid"],
    "TECH": ["machine learning", "neural network", "benchmark", "algorithm",
             "software", "computing", "deep learning", "artificial intelligence",
             "simulation", "model", "digital", "sensor", "robot"],
    "ENER": ["energy", "battery", "solar", "wind", "fuel", "electric",
             "capacitor", "edlc", "supercapacitor"],
    "AGRI": ["agriculture", "crop", "vineyard", "farm", "food", "plant",
             "starch", "grain", "seed"],
    "ECON": ["economic", "financial", "stock", "market", "trade", "investment"],
    "SOCI": ["social", "education", "higher education", "colorism", "race",
             "inequality", "survey"],
}

# OECD Fields of Science -> domain ontology concept IRIs
FOS_ONTOLOGY_MAP = {
    "natural sciences": URIRef("http://purl.obolibrary.org/obo/ENVO_01000254"),  # ENVO: natural environment
    "biological sciences": URIRef("http://edamontology.org/topic_3070"),  # EDAM: Biology
    "basic medicine": URIRef("http://edamontology.org/topic_3303"),  # EDAM: Medicine
    "clinical medicine": URIRef("http://edamontology.org/topic_3379"),  # EDAM: Clinical medicine
    "health sciences": URIRef("http://edamontology.org/topic_3303"),  # EDAM: Medicine
    "computer and information sciences": URIRef("http://edamontology.org/topic_3316"),  # EDAM: Computer science
    "mathematics": URIRef("http://edamontology.org/topic_3315"),  # EDAM: Mathematics
    "earth and related environmental sciences": URIRef("http://purl.obolibrary.org/obo/ENVO_00000428"),  # ENVO: biome
    "environmental sciences": URIRef("http://purl.obolibrary.org/obo/ENVO_01000254"),  # ENVO: natural environment
    "chemical sciences": URIRef("http://edamontology.org/topic_3314"),  # EDAM: Chemistry
    "physical sciences": URIRef("http://edamontology.org/topic_3318"),  # EDAM: Physics
    "sociology": URIRef("http://dbpedia.org/resource/Sociology"),  # DBpedia concept
    "electrical engineering": URIRef("http://dbpedia.org/resource/Electrical_engineering"),
    "mechanical engineering": URIRef("http://dbpedia.org/resource/Mechanical_engineering"),
    "materials engineering": URIRef("http://dbpedia.org/resource/Materials_science"),
    "agricultural sciences": URIRef("http://aims.fao.org/aos/agrovoc/c_255"),  # AGROVOC
    "animal and dairy science": URIRef("http://aims.fao.org/aos/agrovoc/c_438"),  # AGROVOC
    "veterinary science": URIRef("http://aims.fao.org/aos/agrovoc/c_8403"),  # AGROVOC
}

# Keyword -> domain ontology concept mapping (for enrichment)
KEYWORD_ONTOLOGY_MAP = {
    # ENVO (Environment Ontology) terms
    "climate": URIRef("http://purl.obolibrary.org/obo/ENVO_01000267"),  # climate system
    "ocean": URIRef("http://purl.obolibrary.org/obo/ENVO_00000015"),  # ocean
    "soil": URIRef("http://purl.obolibrary.org/obo/ENVO_00001998"),  # soil
    "glacier": URIRef("http://purl.obolibrary.org/obo/ENVO_00000133"),  # glacier
    "atmosphere": URIRef("http://purl.obolibrary.org/obo/ENVO_01000267"),  # atmosphere
    "forest": URIRef("http://purl.obolibrary.org/obo/ENVO_01000174"),  # forest biome
    "river": URIRef("http://purl.obolibrary.org/obo/ENVO_00000022"),  # river
    # EDAM (Bioinformatics Operations) terms
    "machine learning": URIRef("http://edamontology.org/topic_3474"),  # Machine learning
    "genomics": URIRef("http://edamontology.org/topic_0622"),  # Genomics
    "proteomics": URIRef("http://edamontology.org/topic_0121"),  # Proteomics
    "transcriptomics": URIRef("http://edamontology.org/topic_3308"),  # Transcriptomics
    "rna sequencing": URIRef("http://edamontology.org/topic_3170"),  # RNA-seq
    "single-cell": URIRef("http://edamontology.org/topic_3940"),  # Single cell
    "deep learning": URIRef("http://edamontology.org/topic_3474"),  # Machine learning
    "neural network": URIRef("http://edamontology.org/topic_3474"),  # Machine learning
    "bioinformatics": URIRef("http://edamontology.org/topic_0091"),  # Bioinformatics
    "phylogenetics": URIRef("http://edamontology.org/topic_0084"),  # Phylogeny
    "simulation": URIRef("http://edamontology.org/operation_2426"),  # Modelling and simulation
}

# DataCite relation type to DCT/DCAT property mapping
RELATION_MAP = {
    "IsCitedBy": DCTERMS.isReferencedBy,
    "Cites": DCTERMS.references,
    "IsSupplementTo": DCTERMS.relation,
    "IsSupplementedBy": DCTERMS.relation,
    "IsPartOf": DCTERMS.isPartOf,
    "HasPart": DCTERMS.hasPart,
    "IsVersionOf": DCTERMS.isVersionOf,
    "HasVersion": DCTERMS.hasVersion,
    "IsDescribedBy": DCTERMS.relation,
    "Describes": DCTERMS.relation,
    "IsVariantFormOf": DCTERMS.relation,
    "References": DCTERMS.references,
    "IsReferencedBy": DCTERMS.isReferencedBy,
    "IsDocumentedBy": DCTERMS.relation,
    "Documents": DCTERMS.relation,
}

EX = Namespace("https://w3id.org/riap/data/")


class SourceAdapter(ABC):
    """Abstract base for source-specific metadata adapters."""

    @abstractmethod
    def transform(self, raw: dict) -> Graph:
        """Transform a raw record into RI-AP RDF."""

    def _bind_prefixes(self, g: Graph):
        g.bind("dcat", DCAT)
        g.bind("dct", DCTERMS)
        g.bind("foaf", FOAF)
        g.bind("prov", PROV)
        g.bind("xsd", XSD)
        g.bind("rico", RICO)
        g.bind("ex", EX)
        g.bind("skos", SKOS)

    def _resolve_license(self, license_id: str) -> URIRef:
        if not license_id:
            return SPDX_LIC["CC-BY-4.0"]
        key = license_id.lower().strip()
        if key in LICENSE_MAP:
            return LICENSE_MAP[key]
        if license_id.startswith("http"):
            return URIRef(license_id)
        return SPDX_LIC[license_id]

    def _make_date_literal(self, date_str: str) -> Literal:
        """Create a properly typed date literal (xsd:date or xsd:gYear)."""
        date_str = (date_str or "").strip()[:10]
        if re.match(r"^\d{4}-\d{2}-\d{2}$", date_str):
            return Literal(date_str, datatype=XSD.date)
        if re.match(r"^\d{4}-\d{2}$", date_str):
            return Literal(f"{date_str}-01", datatype=XSD.date)
        if re.match(r"^\d{4}$", date_str):
            return Literal(date_str, datatype=XSD.gYear)
        return Literal(date_str or "2024-01-01", datatype=XSD.date)

    def _resolve_format(self, fmt: str) -> URIRef:
        if not fmt:
            return FILETYPE["BIN"]
        key = fmt.lower().strip().lstrip(".")
        return FORMAT_MAP.get(key, FILETYPE["BIN"])

    def _resolve_language(self, lang_code: str) -> URIRef | None:
        if not lang_code:
            return None
        key = lang_code.lower().strip()
        return LANGUAGE_MAP.get(key)

    def _classify_theme(self, text: str) -> list[URIRef]:
        """Classify text into EU Data Themes based on keyword matching."""
        text_lower = text.lower()
        themes = []
        for theme_code, keywords in THEME_KEYWORDS.items():
            if any(kw in text_lower for kw in keywords):
                themes.append(THEME[theme_code])
        if not themes:
            themes.append(THEME["TECH"])  # default
        return themes

    def _resolve_domain_concepts(self, text: str, subjects: list = None) -> list[tuple]:
        """Resolve domain ontology concepts from FOS subjects and keyword matching.

        Args:
            text: Combined text (title + description + keywords) for keyword matching.
            subjects: Optional list of DataCite subject dicts with schemeUri/subjectScheme.

        Returns:
            List of (concept_uri, scheme_uri, label) tuples, deduplicated by URI.
        """
        seen_uris = set()
        results = []

        # 1. FOS subjects from DataCite structured metadata
        if subjects:
            for s in subjects:
                scheme_uri = (s.get("schemeUri") or "").lower()
                scheme_name = (s.get("subjectScheme") or "").lower()
                subj = s.get("subject", "")
                if not subj:
                    continue
                # Match FOS subjects (schemeUri contains "oecd" or subjectScheme contains "fos")
                if "oecd" in scheme_uri or "fos" in scheme_name:
                    # Strip "FOS: " prefix if present, then lowercase for lookup
                    clean = re.sub(r"^fos:\s*", "", subj, flags=re.IGNORECASE).strip().lower()
                    concept_uri = FOS_ONTOLOGY_MAP.get(clean)
                    if concept_uri and concept_uri not in seen_uris:
                        seen_uris.add(concept_uri)
                        results.append((
                            concept_uri,
                            "http://www.oecd.org/science/inno/38235147.htm",
                            clean.title(),
                        ))

        # 2. Keyword matching against KEYWORD_ONTOLOGY_MAP
        text_lower = text.lower()
        for keyword, concept_uri in KEYWORD_ONTOLOGY_MAP.items():
            if keyword in text_lower and concept_uri not in seen_uris:
                seen_uris.add(concept_uri)
                results.append((concept_uri, None, keyword.title()))

        return results


class ZenodoAdapter(SourceAdapter):
    """Transform Zenodo API JSON -> RI-AP RDF."""

    def transform(self, raw: dict) -> Graph:
        g = Graph()
        self._bind_prefixes(g)

        meta = raw.get("metadata", {})
        rec_id = str(raw.get("id", "unknown"))
        doi = raw.get("doi", meta.get("doi", ""))

        dataset_uri = EX[f"zenodo/dataset-{rec_id}"]
        catalog_uri = EX["zenodo/catalog"]
        dist_uri = EX[f"zenodo/dist-{rec_id}"]

        # --- Catalog (one per source) ---
        g.add((catalog_uri, RDF.type, DCAT.Catalog))
        g.add((catalog_uri, DCTERMS.title, Literal("Zenodo Datasets", lang="en")))
        g.add((catalog_uri, DCTERMS.description,
               Literal("Research datasets harvested from Zenodo.", lang="en")))
        g.add((catalog_uri, DCTERMS.issued, Literal("2024-01-01", datatype=XSD.date)))
        g.add((catalog_uri, DCAT.dataset, dataset_uri))
        g.add((catalog_uri, DCTERMS.language, LANG["ENG"]))

        pub_uri = EX["zenodo/agent-zenodo"]
        g.add((pub_uri, RDF.type, FOAF.Agent))
        g.add((pub_uri, FOAF.name, Literal("Zenodo (CERN)", datatype=XSD.string)))
        g.add((pub_uri, DCTERMS.identifier, URIRef("https://ror.org/01ggx4157")))
        g.add((catalog_uri, DCTERMS.publisher, pub_uri))

        # --- Dataset ---
        g.add((dataset_uri, RDF.type, DCAT.Dataset))

        title = meta.get("title", "Untitled")
        description = meta.get("description", "No description.")[:500]
        g.add((dataset_uri, DCTERMS.title, Literal(title, lang="en")))
        g.add((dataset_uri, DCTERMS.description, Literal(description, lang="en")))

        # Identifier (DOI preferred)
        if doi:
            g.add((dataset_uri, DCTERMS.identifier,
                   Literal(f"https://doi.org/{doi}")))
        else:
            g.add((dataset_uri, DCTERMS.identifier,
                   Literal(f"https://zenodo.org/records/{rec_id}")))

        # Creator(s) — map all, not just first
        creators = meta.get("creators", [])
        if creators:
            for i, cr in enumerate(creators):
                creator_name = cr.get("name", "Unknown")
                orcid = cr.get("orcid")
                creator_uri = EX[f"zenodo/agent-{rec_id}-creator-{i}"]
                g.add((creator_uri, RDF.type, FOAF.Agent))
                g.add((creator_uri, FOAF.name, Literal(creator_name, datatype=XSD.string)))
                if orcid:
                    g.add((creator_uri, DCTERMS.identifier,
                           URIRef(f"https://orcid.org/{orcid}")))
                g.add((dataset_uri, DCTERMS.creator, creator_uri))
        else:
            g.add((dataset_uri, DCTERMS.creator, pub_uri))

        # Publisher at dataset level
        g.add((dataset_uri, DCTERMS.publisher, pub_uri))

        # Dates
        pub_date = meta.get("publication_date", "2024-01-01")
        g.add((dataset_uri, DCTERMS.issued, self._make_date_literal(pub_date)))

        # Modified date from top-level 'updated'
        updated = raw.get("updated", "")
        if updated:
            g.add((dataset_uri, DCTERMS.modified,
                   self._make_date_literal(updated[:10])))

        # License
        license_id = meta.get("license", {})
        if isinstance(license_id, dict):
            license_id = license_id.get("id", "")
        g.add((dataset_uri, DCTERMS.license, self._resolve_license(license_id)))

        # Distribution
        g.add((dataset_uri, DCAT.distribution, dist_uri))

        # Keywords
        for kw in meta.get("keywords", []):
            g.add((dataset_uri, DCAT.keyword, Literal(kw, datatype=XSD.string)))

        # Theme — classify from title+description+keywords
        classify_text = f"{title} {description} {' '.join(meta.get('keywords', []))}"
        for theme_uri in self._classify_theme(classify_text):
            g.add((dataset_uri, DCAT.theme, theme_uri))

        # Domain ontology concepts
        concepts = self._resolve_domain_concepts(classify_text, subjects=None)
        for concept_uri, scheme_uri, label in concepts:
            g.add((dataset_uri, DCAT.theme, concept_uri))
            g.add((concept_uri, RDF.type, SKOS.Concept))
            g.add((concept_uri, SKOS.prefLabel, Literal(label, lang="en")))
            if scheme_uri:
                g.add((concept_uri, SKOS.inScheme, URIRef(scheme_uri)))

        # Resource type
        resource_type = meta.get("resource_type", {})
        if resource_type:
            rt = resource_type.get("title", "")
            if rt:
                g.add((dataset_uri, DCTERMS.type, Literal(rt, datatype=XSD.string)))

        # Language
        lang = meta.get("language", "")
        lang_uri = self._resolve_language(lang)
        if lang_uri:
            g.add((dataset_uri, DCTERMS.language, lang_uri))

        # Access rights
        access_right = meta.get("access_right", "open")
        if access_right == "open":
            g.add((dataset_uri, DCTERMS.accessRights, ACCESS["PUBLIC"]))
        elif access_right == "restricted":
            g.add((dataset_uri, DCTERMS.accessRights, ACCESS["RESTRICTED"]))
        else:
            g.add((dataset_uri, DCTERMS.accessRights, ACCESS["NON_PUBLIC"]))

        # Related identifiers -> dct:relation
        for rel in meta.get("related_identifiers", []):
            rel_id = rel.get("identifier", "")
            rel_scheme = rel.get("scheme", "")
            if not rel_id or " " in rel_id:
                continue
            if rel_scheme == "doi" or rel_id.startswith("10."):
                doi_match = re.match(r"(10\.\d{4,}/[^\s]+)", rel_id)
                if not doi_match:
                    continue
                rel_uri = URIRef(f"https://doi.org/{doi_match.group(1)}")
            elif rel_id.startswith("http"):
                rel_uri = URIRef(rel_id)
            else:
                continue
            rel_type = rel.get("relation", "references")
            prop = RELATION_MAP.get(rel_type, DCTERMS.relation)
            g.add((dataset_uri, prop, rel_uri))

        # Grants -> RICo Project with funding
        for grant in meta.get("grants", []):
            grant_code = grant.get("code", "")
            funder = grant.get("funder", {})
            funder_name = funder.get("name", "")
            grant_title = grant.get("title", "")
            if grant_code or grant_title:
                safe_code = quote(grant_code or grant_title[:30], safe="")
                project_uri = EX[f"zenodo/project-{safe_code}"]
                g.add((project_uri, RDF.type, RICO.Project))
                if grant_title:
                    g.add((project_uri, DCTERMS.title,
                           Literal(grant_title[:200], lang="en")))
                if grant_code:
                    g.add((project_uri, DCTERMS.identifier,
                           Literal(grant_code, datatype=XSD.string)))
                if funder_name:
                    funder_uri = EX[f"zenodo/agent-funder-{safe_code}"]
                    g.add((funder_uri, RDF.type, FOAF.Agent))
                    g.add((funder_uri, FOAF.name,
                           Literal(funder_name, datatype=XSD.string)))
                    funder_doi = funder.get("doi", "")
                    if funder_doi:
                        g.add((funder_uri, DCTERMS.identifier,
                               URIRef(f"https://doi.org/{funder_doi}")))
                    g.add((project_uri, RICO.hasFunding, funder_uri))
                g.add((dataset_uri, PROV.wasGeneratedBy, project_uri))

        # ConformsTo — RI-AP profile declaration
        g.add((dataset_uri, DCTERMS.conformsTo,
               URIRef("https://w3id.org/riap/")))

        # --- Distribution ---
        g.add((dist_uri, RDF.type, DCAT.Distribution))

        files = raw.get("files", [])
        if files:
            first_file = files[0]
            dl_link = first_file.get("links", {}).get("self", "")
            if dl_link:
                g.add((dist_uri, DCAT.accessURL, URIRef(dl_link)))
                g.add((dist_uri, DCAT.downloadURL, URIRef(dl_link)))
            key = first_file.get("key", "")
            ext = key.rsplit(".", 1)[-1] if "." in key else ""
            g.add((dist_uri, DCTERMS.format, self._resolve_format(ext)))
            # Media type from extension
            if ext:
                g.add((dist_uri, DCAT.mediaType,
                       Literal(f"application/{ext.lower()}", datatype=XSD.string)))
            size = first_file.get("size")
            if size:
                g.add((dist_uri, DCAT.byteSize,
                       Literal(size, datatype=XSD.nonNegativeInteger)))
            # Checksum if available
            checksum = first_file.get("checksum", "")
            if checksum:
                cs_node = BNode()
                g.add((dist_uri, SPDX_LIC["checksum"], cs_node))  # spdx:checksum
                g.add((cs_node, RDF.type, SPDX_LIC["Checksum"]))
                g.add((cs_node, SPDX_LIC["checksumValue"],
                       Literal(checksum, datatype=XSD.string)))
        else:
            g.add((dist_uri, DCAT.accessURL,
                   URIRef(f"https://zenodo.org/records/{rec_id}")))
            g.add((dist_uri, DCTERMS.format, FILETYPE["BIN"]))

        return g


class DataCiteAdapter(SourceAdapter):
    """Transform DataCite API JSON -> RI-AP RDF."""

    def transform(self, raw: dict) -> Graph:
        g = Graph()
        self._bind_prefixes(g)

        attrs = raw.get("attributes", {})
        doi = raw.get("id", "unknown")
        doi_safe = doi.replace("/", "_")

        dataset_uri = EX[f"datacite/dataset-{doi_safe}"]
        catalog_uri = EX["datacite/catalog"]
        dist_uri = EX[f"datacite/dist-{doi_safe}"]

        # --- Catalog ---
        g.add((catalog_uri, RDF.type, DCAT.Catalog))
        g.add((catalog_uri, DCTERMS.title,
               Literal("DataCite Datasets", lang="en")))
        g.add((catalog_uri, DCTERMS.description,
               Literal("Research datasets harvested from DataCite.", lang="en")))
        g.add((catalog_uri, DCTERMS.issued,
               Literal("2024-01-01", datatype=XSD.date)))
        g.add((catalog_uri, DCAT.dataset, dataset_uri))
        g.add((catalog_uri, DCTERMS.language, LANG["ENG"]))

        # Publisher for catalog — DataCite org
        dc_pub_uri = EX["datacite/agent-datacite"]
        g.add((dc_pub_uri, RDF.type, FOAF.Agent))
        g.add((dc_pub_uri, FOAF.name, Literal("DataCite", datatype=XSD.string)))
        g.add((dc_pub_uri, DCTERMS.identifier,
               URIRef("https://ror.org/04wxnsj81")))
        g.add((catalog_uri, DCTERMS.publisher, dc_pub_uri))

        # --- Dataset ---
        g.add((dataset_uri, RDF.type, DCAT.Dataset))

        # Title
        titles = attrs.get("titles", [])
        title = titles[0].get("title", "Untitled") if titles else "Untitled"
        g.add((dataset_uri, DCTERMS.title, Literal(title, lang="en")))

        # Description
        descs = attrs.get("descriptions", [])
        desc = descs[0].get("description", "")[:500] if descs else "No description available."
        g.add((dataset_uri, DCTERMS.description, Literal(desc, lang="en")))

        # Identifier (DOI)
        g.add((dataset_uri, DCTERMS.identifier,
               Literal(f"https://doi.org/{doi}")))

        # Creator(s) — map all
        creators = attrs.get("creators", [])
        if creators:
            for i, c in enumerate(creators):
                creator_name = c.get("name", "Unknown")
                creator_uri = EX[f"datacite/agent-{doi_safe}-creator-{i}"]
                g.add((creator_uri, RDF.type, FOAF.Agent))
                g.add((creator_uri, FOAF.name,
                       Literal(creator_name, datatype=XSD.string)))
                nids = c.get("nameIdentifiers", [])
                for nid in nids:
                    if nid.get("nameIdentifierScheme") == "ORCID":
                        orcid_val = nid.get("nameIdentifier", "")
                        if orcid_val:
                            g.add((creator_uri, DCTERMS.identifier,
                                   URIRef(orcid_val)))
                # Affiliation
                affiliations = c.get("affiliation", [])
                for aff in affiliations[:1]:
                    aff_name = aff.get("name", "") if isinstance(aff, dict) else str(aff)
                    if aff_name:
                        g.add((creator_uri, FOAF.Organization,
                               Literal(aff_name, datatype=XSD.string)))
                g.add((dataset_uri, DCTERMS.creator, creator_uri))
        else:
            g.add((dataset_uri, DCTERMS.creator, dc_pub_uri))

        # Publisher at dataset level (from DataCite publisher field)
        ds_publisher = attrs.get("publisher", "")
        if ds_publisher:
            ds_pub_uri = EX[f"datacite/agent-pub-{doi_safe}"]
            g.add((ds_pub_uri, RDF.type, FOAF.Agent))
            g.add((ds_pub_uri, FOAF.name,
                   Literal(ds_publisher, datatype=XSD.string)))
            g.add((dataset_uri, DCTERMS.publisher, ds_pub_uri))

        # Dates — extract all date types
        pub_year = str(attrs.get("publicationYear", 2024))
        dates = attrs.get("dates", [])
        issued = None
        modified = None
        created = None
        collected_start = None
        collected_end = None
        for d in dates:
            dtype = d.get("dateType", "")
            dval = d.get("date", "")
            if dtype == "Issued" and dval:
                issued = dval[:10]
            elif dtype == "Updated" and dval:
                modified = dval[:10]
            elif dtype == "Created" and dval:
                created = dval[:10]
            elif dtype == "Collected" and dval:
                # May be a range "2024-01-01/2024-12-31"
                if "/" in dval:
                    parts = dval.split("/")
                    collected_start = parts[0][:10]
                    collected_end = parts[1][:10] if len(parts) > 1 else None
                else:
                    collected_start = dval[:10]
        if not issued:
            issued = f"{pub_year}-01-01"
        g.add((dataset_uri, DCTERMS.issued, self._make_date_literal(issued)))
        if modified:
            g.add((dataset_uri, DCTERMS.modified, self._make_date_literal(modified)))
        elif created:
            g.add((dataset_uri, DCTERMS.modified, self._make_date_literal(created)))

        # Temporal coverage from Collected dates
        if collected_start:
            temporal = BNode()
            g.add((dataset_uri, DCTERMS.temporal, temporal))
            g.add((temporal, DCAT.startDate,
                   self._make_date_literal(collected_start)))
            if collected_end:
                g.add((temporal, DCAT.endDate,
                       self._make_date_literal(collected_end)))

        # License
        rights = attrs.get("rightsList", [])
        if rights:
            rid = rights[0].get("rightsIdentifier", "")
            ruri = rights[0].get("rightsUri", "")
            if rid:
                g.add((dataset_uri, DCTERMS.license, self._resolve_license(rid)))
            elif ruri:
                g.add((dataset_uri, DCTERMS.license, URIRef(ruri)))
            else:
                g.add((dataset_uri, DCTERMS.license, SPDX_LIC["CC-BY-4.0"]))
        else:
            g.add((dataset_uri, DCTERMS.license, SPDX_LIC["CC-BY-4.0"]))

        # Distribution
        g.add((dataset_uri, DCAT.distribution, dist_uri))

        # Subjects -> keywords + themes
        subjects = attrs.get("subjects", [])
        classify_text = title + " " + desc
        for s in subjects:
            subj = s.get("subject", "")
            if not subj:
                continue
            classify_text += " " + subj
            scheme_uri = s.get("schemeUri", "")
            scheme_name = s.get("subjectScheme", "")
            # If subject has a scheme URI, use it as a theme
            if scheme_uri and subj:
                g.add((dataset_uri, DCAT.theme,
                       URIRef(f"{scheme_uri.rstrip('/')}/{quote(subj, safe='')}")))
            g.add((dataset_uri, DCAT.keyword,
                   Literal(subj, datatype=XSD.string)))

        # Theme classification from content
        for theme_uri in self._classify_theme(classify_text):
            g.add((dataset_uri, DCAT.theme, theme_uri))

        # Domain ontology concepts
        concepts = self._resolve_domain_concepts(classify_text, subjects=subjects)
        for concept_uri, scheme_uri, label in concepts:
            g.add((dataset_uri, DCAT.theme, concept_uri))
            g.add((concept_uri, RDF.type, SKOS.Concept))
            g.add((concept_uri, SKOS.prefLabel, Literal(label, lang="en")))
            if scheme_uri:
                g.add((concept_uri, SKOS.inScheme, URIRef(scheme_uri)))

        # Resource type
        types = attrs.get("types", {})
        resource_type = types.get("resourceTypeGeneral", "")
        if resource_type:
            g.add((dataset_uri, DCTERMS.type,
                   Literal(resource_type, datatype=XSD.string)))

        # Language
        lang = attrs.get("language", "")
        lang_uri = self._resolve_language(lang)
        if lang_uri:
            g.add((dataset_uri, DCTERMS.language, lang_uri))

        # Access rights
        g.add((dataset_uri, DCTERMS.accessRights, ACCESS["PUBLIC"]))

        # Related identifiers -> typed relations
        for rel in attrs.get("relatedIdentifiers", []):
            rel_id = rel.get("relatedIdentifier", "")
            rel_type_name = rel.get("relationType", "")
            id_type = rel.get("relatedIdentifierType", "")
            if not rel_id:
                continue
            if id_type == "DOI":
                # Sanitize: DOI should match pattern 10.XXXX/...
                doi_match = re.match(r"(10\.\d{4,}/[^\s]+)", rel_id)
                if not doi_match:
                    continue
                rel_uri = URIRef(f"https://doi.org/{doi_match.group(1)}")
            elif id_type == "URL" or rel_id.startswith("http"):
                # Validate URI has no spaces
                if " " in rel_id:
                    continue
                rel_uri = URIRef(rel_id)
            else:
                continue
            prop = RELATION_MAP.get(rel_type_name, DCTERMS.relation)
            g.add((dataset_uri, prop, rel_uri))

        # Funding references -> RICo Project
        for fund in attrs.get("fundingReferences", []):
            funder_name = fund.get("funderName", "")
            award_number = fund.get("awardNumber", "")
            award_title = fund.get("awardTitle", "")
            award_uri = fund.get("awardUri", "")
            funder_id = fund.get("funderIdentifier", "")
            if funder_name or award_number:
                safe_award = quote(award_number or funder_name[:30], safe="")
                project_uri = EX[f"datacite/project-{doi_safe}-{safe_award}"]
                g.add((project_uri, RDF.type, RICO.Project))
                if award_title:
                    g.add((project_uri, DCTERMS.title,
                           Literal(award_title[:200], lang="en")))
                if award_number:
                    g.add((project_uri, DCTERMS.identifier,
                           Literal(award_number, datatype=XSD.string)))
                if award_uri:
                    g.add((project_uri, RDFS.seeAlso, URIRef(award_uri)))
                funder_agent = EX[f"datacite/agent-funder-{safe_award}"]
                g.add((funder_agent, RDF.type, FOAF.Agent))
                g.add((funder_agent, FOAF.name,
                       Literal(funder_name, datatype=XSD.string)))
                if funder_id:
                    g.add((funder_agent, DCTERMS.identifier,
                           URIRef(funder_id)))
                g.add((project_uri, RICO.hasFunding, funder_agent))
                g.add((dataset_uri, PROV.wasGeneratedBy, project_uri))

        # GeoLocations -> dct:spatial
        for geo in attrs.get("geoLocations", []):
            geo_place = geo.get("geoLocationPlace", "")
            geo_box = geo.get("geoLocationBox", {})
            geo_point = geo.get("geoLocationPoint", {})
            if geo_place:
                g.add((dataset_uri, DCTERMS.spatial,
                       Literal(geo_place, datatype=XSD.string)))
            if geo_box:
                wkt = (f"POLYGON(({geo_box.get('westBoundLongitude',0)} "
                       f"{geo_box.get('southBoundLatitude',0)}, "
                       f"{geo_box.get('eastBoundLongitude',0)} "
                       f"{geo_box.get('southBoundLatitude',0)}, "
                       f"{geo_box.get('eastBoundLongitude',0)} "
                       f"{geo_box.get('northBoundLatitude',0)}, "
                       f"{geo_box.get('westBoundLongitude',0)} "
                       f"{geo_box.get('northBoundLatitude',0)}, "
                       f"{geo_box.get('westBoundLongitude',0)} "
                       f"{geo_box.get('southBoundLatitude',0)}))")
                spatial = BNode()
                g.add((dataset_uri, DCTERMS.spatial, spatial))
                g.add((spatial, DCAT.bbox,
                       Literal(wkt, datatype=URIRef("http://www.opengis.net/ont/geosparql#wktLiteral"))))
            if geo_point:
                lat = geo_point.get("pointLatitude")
                lon = geo_point.get("pointLongitude")
                if lat and lon:
                    point_wkt = f"POINT({lon} {lat})"
                    spatial_pt = BNode()
                    g.add((dataset_uri, DCTERMS.spatial, spatial_pt))
                    g.add((spatial_pt, DCAT.centroid,
                           Literal(point_wkt, datatype=URIRef("http://www.opengis.net/ont/geosparql#wktLiteral"))))

        # ConformsTo — RI-AP profile declaration
        g.add((dataset_uri, DCTERMS.conformsTo,
               URIRef("https://w3id.org/riap/")))

        # --- Distribution ---
        g.add((dist_uri, RDF.type, DCAT.Distribution))

        url = attrs.get("url", f"https://doi.org/{doi}")
        g.add((dist_uri, DCAT.accessURL, URIRef(url)))

        formats = attrs.get("formats", [])
        if formats:
            g.add((dist_uri, DCTERMS.format, self._resolve_format(formats[0])))
        else:
            g.add((dist_uri, DCTERMS.format, FILETYPE["BIN"]))

        sizes = attrs.get("sizes", [])
        for sz in sizes:
            # Extract numeric bytes from strings like "25668165 bytes"
            nums = re.findall(r"\d+", str(sz))
            if nums:
                g.add((dist_uri, DCAT.byteSize,
                       Literal(int(nums[0]), datatype=XSD.nonNegativeInteger)))
                break

        return g


def _add_data_services(g: Graph):
    """Add dcat:DataService descriptions for harvested source APIs."""
    services = [
        {
            "uri": EX["service/zenodo-api"],
            "title": "Zenodo REST API",
            "description": "OAI-PMH and REST API providing access to open research datasets deposited in Zenodo.",
            "endpoint": "https://zenodo.org/api/",
            "serves_catalog": EX["zenodo/catalog"],
            "conformsTo": "https://zenodo.org/api/",
        },
        {
            "uri": EX["service/datacite-api"],
            "title": "DataCite REST API",
            "description": "REST API providing access to DOI metadata records registered with DataCite.",
            "endpoint": "https://api.datacite.org/",
            "serves_catalog": EX["datacite/catalog"],
            "conformsTo": "https://support.datacite.org/docs/api",
        },
    ]

    for svc in services:
        s = svc["uri"]
        g.add((s, RDF.type, DCAT.DataService))
        g.add((s, DCTERMS.title, Literal(svc["title"], lang="en")))
        g.add((s, DCTERMS.description, Literal(svc["description"], lang="en")))
        g.add((s, DCAT.endpointURL, URIRef(svc["endpoint"])))
        g.add((s, DCAT.endpointDescription, URIRef(svc["conformsTo"])))
        g.add((s, DCAT.servesDataset, svc["serves_catalog"]))

        # Link datasets in catalog to this service
        for ds in g.objects(svc["serves_catalog"], DCAT.dataset):
            g.add((ds, DCAT.accessService, s))


def transform_all():
    """Transform all fetched records from both sources."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    combined = Graph()

    adapters = [
        (ZenodoAdapter(), ZENODO_DIR, "zenodo"),
        (DataCiteAdapter(), DATACITE_DIR, "datacite"),
    ]

    total = 0
    for adapter, source_dir, source_name in adapters:
        if not source_dir.exists():
            print(f"Skipping {source_name}: {source_dir} not found")
            continue

        files = sorted(source_dir.glob("*.json"))
        print(f"\nTransforming {len(files)} {source_name} records...")

        for f in files:
            try:
                with open(f, encoding="utf-8") as fh:
                    raw = json.load(fh)
                g = adapter.transform(raw)
                combined += g
                total += 1
                print(f"  [{total}] {f.name} -> {len(g)} triples")
            except Exception as e:
                print(f"  ERROR {f.name}: {e}")

    # Add dcat:DataService instances for source APIs
    _add_data_services(combined)

    # Save combined graph
    out_path = OUTPUT_DIR / "all_transformed.ttl"
    combined.serialize(destination=str(out_path), format="turtle")
    print(f"\nTotal: {total} records, {len(combined)} triples -> {out_path}")

    # Also save per-source files
    for adapter, source_dir, source_name in adapters:
        if not source_dir.exists():
            continue
        source_graph = Graph()
        for f in sorted(source_dir.glob("*.json")):
            try:
                with open(f, encoding="utf-8") as fh:
                    raw = json.load(fh)
                source_graph += adapter.transform(raw)
            except Exception:
                pass
        per_source = OUTPUT_DIR / f"{source_name}_transformed.ttl"
        source_graph.serialize(destination=str(per_source), format="turtle")
        print(f"  {source_name}: {len(source_graph)} triples -> {per_source}")

    return combined


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--help":
        print("Usage: python transform.py")
        print("Transforms all JSON records in data/source/zenodo/ and data/source/datacite/")
        print("into RI-AP conformant RDF/Turtle in data/transformed/")
        sys.exit(0)

    transform_all()


if __name__ == "__main__":
    main()
