"""Regenerate contracts/examples/ deterministically.

The example data are illustrative only. Taxon names below are real accepted
names but the checklist is marked as an example: verify every name against
Plants of the World Online before field use.
"""

from __future__ import annotations

import json
from pathlib import Path

from .canonical import file_hash, record_hash

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "contracts" / "examples"

PROJECT_ID = "01938a10-0000-7000-8000-000000000001"
PROTOCOL_ID = "01938a10-0000-7000-8000-000000000002"
CHECKLIST_ID = "01938a10-0000-7000-8000-000000000003"
OWNER = "01938a10-0000-7000-8000-0000000000a1"
SURVEYOR = "01938a10-0000-7000-8000-0000000000a2"
DEVICE = "01938a10-0000-7000-8000-0000000000d1"
PLOT_IDS = [f"01938a10-0000-7000-8000-0000000001{i:02d}" for i in range(1, 4)]

EXAMPLE_PROVENANCE = {
    "source": "HABITAT Insights example data (not a real dataset)",
    "retrieved_at": "2026-12-06T00:00:00+00:00",
    "licence": "CC0-1.0",
    "redistribution": "allowed",
}

protocol = {
    "schema_version": "1.0.0",
    "protocol_id": PROTOCOL_ID,
    "protocol_version": "1.0.0",
    "name": "Grassland 1 m x 1 m quadrat",
    "description": "Single 1 m2 quadrat for herbaceous grassland vegetation.",
    "method": "quadrat",
    "sampling_unit": {
        "shape": "square",
        "orientation": "north_aligned",
        "subunits": [
            {
                "subunit_id": "q1m",
                "label": "1 m x 1 m",
                "width_m": 1,
                "length_m": 1,
                "area_m2": 1,
                "target_groups": ["herbs", "grasses", "sedges"],
            }
        ],
    },
    "target_groups": ["herbs", "grasses", "sedges"],
    "fields": [
        {
            "field_id": "grazing",
            "label": "Grazing intensity",
            "level": "event",
            "type": "choice",
            "required": True,
            "analysis_role": "disturbance",
            "choices": [
                {"value": "none", "label": "None"},
                {"value": "low", "label": "Low"},
                {"value": "moderate", "label": "Moderate"},
                {"value": "high", "label": "High"},
            ],
        },
        {
            "field_id": "bare_ground_pct",
            "label": "Bare ground",
            "level": "event",
            "type": "number",
            "unit": "%",
            "min": 0,
            "max": 100,
            "required": True,
            "analysis_role": "environment",
            "method": "Visual estimate of the quadrat area without live or dead plant cover.",
        },
        {
            "field_id": "cover_pct",
            "label": "Percentage cover",
            "level": "species",
            "type": "number",
            "unit": "%",
            "min": 0,
            "max": 100,
            "required": True,
            "analysis_role": "cover",
            "method": "Visual estimate of the vertical projection of the species' canopy.",
        },
        {
            "field_id": "abundance",
            "label": "Number of individuals or tillers",
            "level": "species",
            "type": "integer",
            "unit": "count",
            "min": 1,
            "max": 10000,
            "required": True,
            "analysis_role": "abundance",
        },
        {
            "field_id": "height_cm",
            "label": "Maximum height",
            "level": "species",
            "type": "number",
            "unit": "cm",
            "min": 0,
            "max": 500,
            "required": False,
            "analysis_role": "height",
        },
        {
            "field_id": "phenology",
            "label": "Phenological stage",
            "level": "species",
            "type": "choice",
            "required": False,
            "analysis_role": "phenology",
            "choices": [
                {"value": "vegetative", "label": "Vegetative"},
                {"value": "flowering", "label": "Flowering"},
                {"value": "fruiting", "label": "Fruiting"},
                {"value": "senescent", "label": "Senescent"},
            ],
        },
    ],
    "qc_rules": [
        {
            "rule_id": "gps_accuracy",
            "kind": "gps_accuracy",
            "threshold": 10,
            "severity": "warn",
            "message": "GPS accuracy is worse than 10 m.",
        },
        {
            "rule_id": "near_plot",
            "kind": "distance_from_point",
            "threshold": 15,
            "severity": "block",
            "message": "You are more than 15 m from the planned plot.",
        },
        {
            "rule_id": "dup_species",
            "kind": "duplicate_species",
            "severity": "block",
            "message": "This species is already recorded in this quadrat.",
        },
        {
            "rule_id": "unknown_photos",
            "kind": "unknown_plant_photos",
            "severity": "block",
            "message": "Unknown plants need all five photos.",
        },
    ],
    "unknown_plant_photos": ["habitat", "whole_plant", "inflorescence", "leaf", "stem_leaf_joint"],
}

checklist = {
    "schema_version": "1.0.0",
    "checklist_id": CHECKLIST_ID,
    "checklist_version": "0.1.0",
    "name": "EXAMPLE checklist - verify against POWO before field use",
    "region": "Example region",
    "taxonomic_backbone": {
        "source": "Plants of the World Online",
        "source_url": "https://powo.science.kew.org/",
        "retrieved_at": "2026-12-06T00:00:00+00:00",
        "licence": "CC-BY-3.0",
        "attribution": "POWO (2026). Plants of the World Online. Royal Botanic Gardens, Kew.",
        "redistribution": "allowed_with_attribution",
    },
    "taxa": [
        {
            "taxon_id": "t-0001",
            "scientific_name": "Themeda triandra",
            "authority": "Forssk.",
            "rank": "species",
            "family": "Poaceae",
            "genus": "Themeda",
            "groups": ["grasses"],
            "provenance": EXAMPLE_PROVENANCE,
        },
        {
            "taxon_id": "t-0002",
            "scientific_name": "Heteropogon contortus",
            "authority": "(L.) P.Beauv. ex Roem. & Schult.",
            "rank": "species",
            "family": "Poaceae",
            "genus": "Heteropogon",
            "groups": ["grasses"],
            "provenance": EXAMPLE_PROVENANCE,
        },
        {
            "taxon_id": "t-0003",
            "scientific_name": "Cyperus rotundus",
            "authority": "L.",
            "rank": "species",
            "family": "Cyperaceae",
            "genus": "Cyperus",
            "groups": ["sedges"],
            "provenance": EXAMPLE_PROVENANCE,
        },
    ],
}


def dump(name: str, obj) -> bytes:
    data = (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    (OUT / name).write_bytes(data)
    return data


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    protocol_bytes = dump("protocol.example.json", protocol)
    checklist_bytes = dump("checklist.example.json", checklist)

    area = [[73.800, 18.500], [73.806, 18.500], [73.806, 18.505], [73.800, 18.505], [73.800, 18.500]]
    points = [[73.8015, 18.5012], [73.8031, 18.5027], [73.8046, 18.5041]]
    project = {
        "schema_version": "1.0.0",
        "project_id": PROJECT_ID,
        "project_version": "1.0.0",
        "code": "GRS",
        "name": "Example grassland quadrat survey",
        "created_at": "2026-12-06T10:00:00+05:30",
        "created_by": OWNER,
        "objectives": ["species_richness", "phytosociology_ivi", "sampling_adequacy"],
        "study_area": {
            "name": "Example grassland",
            "geometry": {"type": "Polygon", "coordinates": [area]},
            "provenance": EXAMPLE_PROVENANCE,
        },
        "strata": [
            {
                "stratum_id": "S1",
                "name": "Open grassland",
                "habitat": "grassland",
                "geometry": {"type": "Polygon", "coordinates": [area]},
            }
        ],
        "sampling_design": {
            "type": "simple_random",
            "n_plots": 3,
            "min_distance_m": 50,
            "random_seed": 20261206,
            "projected_crs": "EPSG:32643",
            "generator": "example",
        },
        "plots": [
            {
                "plot_id": pid,
                "plot_code": f"GRS-S1-Q{i + 1:03d}",
                "stratum_id": "S1",
                "location": {"type": "Point", "coordinates": pt},
                "status": "planned",
            }
            for i, (pid, pt) in enumerate(zip(PLOT_IDS, points, strict=True))
        ],
        "protocol_ref": {
            "id": PROTOCOL_ID,
            "version": "1.0.0",
            "file": "protocol.example.json",
            "hash": file_hash(protocol_bytes),
        },
        "checklist_ref": {
            "id": CHECKLIST_ID,
            "version": "0.1.0",
            "file": "checklist.example.json",
            "hash": file_hash(checklist_bytes),
        },
        "qc_defaults": {"max_gps_accuracy_m": 10, "max_distance_from_plot_m": 15},
        "team": [{"user_id": OWNER, "role": "owner"}, {"user_id": SURVEYOR, "role": "surveyor"}],
    }
    dump("project.example.json", project)

    base = {
        "schema_version": "1.0.0",
        "project_id": PROJECT_ID,
        "project_version": "1.0.0",
        "protocol_version": "1.0.0",
        "recorded_by": SURVEYOR,
        "device_id": DEVICE,
        "app_version": "0.1.0",
        "qc_flags": [],
    }
    event_id = "01938a10-0000-7000-8000-000000001001"
    records = [
        {
            **base,
            "record_type": "survey_event",
            "record_id": event_id,
            "event_id": event_id,
            "recorded_at": "2027-01-15T09:12:00+05:30",
            "plot_id": PLOT_IDS[0],
            "plot_code": "GRS-S1-Q001",
            "started_at": "2027-01-15T09:05:00+05:30",
            "gps": {
                "location": {"type": "Point", "coordinates": [73.80151, 18.50121]},
                "accuracy_m": 4.2,
                "fix_time": "2027-01-15T09:05:30+05:30",
                "provider": "gps",
            },
            "distance_from_plot_m": 1.4,
            "surveyors": [SURVEYOR],
            "values": {"grazing": "low", "bare_ground_pct": 15},
        },
        {
            **base,
            "record_type": "species_observation",
            "record_id": "01938a10-0000-7000-8000-000000002001",
            "recorded_at": "2027-01-15T09:15:00+05:30",
            "event_id": event_id,
            "subunit_id": "q1m",
            "taxon": {"checklist_taxon_id": "t-0001", "confidence": "certain"},
            "values": {"cover_pct": 35, "abundance": 42, "height_cm": 48, "phenology": "flowering"},
        },
        {
            **base,
            "record_type": "species_observation",
            "record_id": "01938a10-0000-7000-8000-000000002002",
            "recorded_at": "2027-01-15T09:18:00+05:30",
            "event_id": event_id,
            "subunit_id": "q1m",
            "taxon": {"checklist_taxon_id": "t-0003", "confidence": "probable"},
            "values": {"cover_pct": 4, "abundance": 9},
        },
        {
            **base,
            "record_type": "revision",
            "record_id": "01938a10-0000-7000-8000-000000003001",
            "recorded_at": "2027-01-15T09:25:00+05:30",
            "revises": "01938a10-0000-7000-8000-000000002002",
            "reason": "Recounted tillers after clearing litter.",
            "layer": "field",
            "changes": [{"path": "/values/abundance", "old": 9, "new": 11}],
        },
    ]
    with (OUT / "records.example.jsonl").open("w", encoding="utf-8") as fh:
        for rec in records:
            rec["hash"] = record_hash(rec)
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
