from __future__ import annotations

import json
import shutil
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import box

REPO = Path(__file__).resolve().parents[2]
EXAMPLES = REPO / "contracts" / "examples"

# A 1.2 km x 1.0 km study area near 18.5 N, 73.8 E, split into two strata, with one exclusion zone.
X0, Y0 = 73.800, 18.500
DX, DY = 0.0114, 0.0090


def _write(path: Path, geoms: list, **cols) -> Path:
    gpd.GeoDataFrame(cols, geometry=geoms, crs="EPSG:4326").to_file(path)
    return path


@pytest.fixture()
def layers(tmp_path: Path) -> dict[str, Path]:
    return make_layers(tmp_path)


def make_layers(tmp_path: Path) -> dict[str, Path]:
    area = box(X0, Y0, X0 + DX, Y0 + DY)
    west = box(X0, Y0, X0 + DX * 0.7, Y0 + DY)
    east = box(X0 + DX * 0.7, Y0, X0 + DX, Y0 + DY)
    pond = box(X0 + DX * 0.1, Y0 + DY * 0.1, X0 + DX * 0.3, Y0 + DY * 0.3)
    shutil.copy(EXAMPLES / "protocol.example.json", tmp_path / "protocol.json")
    (tmp_path / "species.csv").write_text(
        "scientific_name,authority,family,groups,powo_id\n"
        "Themeda triandra,Forssk.,Poaceae,grasses,\n"
        "Heteropogon contortus,(L.) P.Beauv. ex Roem. & Schult.,Poaceae,grasses,\n"
        "Cyperus rotundus,L.,Cyperaceae,sedges,\n"
        "Example herb,,Asteraceae,herbs,\n",
        encoding="utf-8",
    )
    return {
        "area": _write(tmp_path / "area.gpkg", [area], name=["Example grassland"]),
        "strata": _write(tmp_path / "strata.gpkg", [west, east], code=["s1", "s2"], label=["Open grassland", "Scrub edge"]),
        "pond": _write(tmp_path / "pond.geojson", [pond], name=["pond"]),
        "protocol": tmp_path / "protocol.json",
        "species": tmp_path / "species.csv",
        "dir": tmp_path,
    }


def plan_config(layers: dict[str, Path], **design) -> Path:
    cfg = {
        "name": "Test grassland survey",
        "code": "GRS",
        "objectives": ["species_richness", "phytosociology_ivi"],
        "study_area": {"file": "area.gpkg", "name": "Example grassland", "source": "Researcher-supplied", "licence": "CC-BY-4.0"},
        "strata": {"file": "strata.gpkg", "id_field": "code", "name_field": "label"},
        "exclusions": [{"file": "pond.geojson", "reason": "Permanent pond"}],
        "design": {
            "type": "stratified_random",
            "n_plots": 20,
            "allocation": "proportional_to_area",
            "min_distance_m": 40,
            "seed": 7,
            **design,
        },
        "protocol": "protocol.json",
        "checklist": {
            "csv": "species.csv",
            "name": "Test checklist",
            "version": "0.1.0",
            "provenance": {"source": "Researcher-supplied", "licence": "CC-BY-4.0"},
            "backbone": {
                "source": "Plants of the World Online",
                "licence": "CC-BY-3.0",
                "source_url": "https://powo.science.kew.org/",
            },
        },
    }
    path = layers["dir"] / "plan.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    return path
