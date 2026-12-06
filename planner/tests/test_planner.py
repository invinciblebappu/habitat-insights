from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
import pytest
from conftest import plan_config
from habitat_planner.builder import Plan, build
from habitat_planner.checklist_csv import ChecklistError, checklist_from_csv
from habitat_planner.cli import main as cli
from habitat_planner.geo import LayerError, read_area
from habitat_planner.ids import uuid7
from habitat_planner.package import NotReady, write_package
from habitat_planner.publish import PublishError, publish_package
from habitat_planner.readiness import check
from habitat_planner.sampling import DesignError, allocate, nearest_neighbour_distances
from shapely.geometry import shape

from habitat_contracts.validate import schema_errors, validate

PROV = {"source": "Researcher-supplied", "retrieved_at": "2026-12-06T00:00:00+00:00", "licence": "CC-BY-4.0"}


def test_uuid7_is_valid_and_time_ordered() -> None:
    ids = [uuid7() for _ in range(50)]
    assert all(re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", i) for i in ids)
    assert len(set(ids)) == 50
    assert ids[0][:13] <= ids[-1][:13]


def test_stratified_plan_builds_a_valid_package(layers, tmp_path: Path) -> None:
    bundle = build(Plan.from_config(plan_config(layers)))
    readiness = check(bundle)
    assert readiness.ready, readiness.lines()
    out = write_package(bundle, readiness, tmp_path / "pkg")
    assert validate(out / "project.json", None).problems == []
    assert sorted(p.name for p in out.iterdir()) == [
        "checklist.json",
        "plots.geojson",
        "plots.gpx",
        "project.json",
        "protocol.json",
        "readiness.txt",
    ]

    project = json.loads((out / "project.json").read_text())
    planned = [p for p in project["plots"] if p["status"] == "planned"]
    assert len(planned) == 20
    assert {p["stratum_id"] for p in planned} == {"S1", "S2"}
    area = shape(project["study_area"]["geometry"])
    pond = shape(project["exclusion_zones"][0]["geometry"])
    for p in project["plots"]:
        pt = shape(p["location"])
        assert area.covers(pt) and not pond.covers(pt)


def test_proportional_allocation_follows_area(layers) -> None:
    bundle = build(Plan.from_config(plan_config(layers)))
    per = {"S1": 0, "S2": 0}
    for p in bundle.project["plots"]:
        per[p["stratum_id"]] += 1
    # Sampled area: S1 = 70% minus the pond (4%) = 66%, S2 = 30%. Shares of 20: 13.75 and 6.25,
    # so largest-remainder allocation gives 14 and 6.
    assert per == {"S1": 14, "S2": 6}


def test_min_distance_is_respected(layers) -> None:
    bundle = build(Plan.from_config(plan_config(layers, n_plots=30, min_distance_m=60)))
    nn = nearest_neighbour_distances([(p.x, p.y) for p in bundle.points_metric])
    assert nn.min() >= 60


def test_same_seed_gives_same_points(layers) -> None:
    a = build(Plan.from_config(plan_config(layers)))
    b = build(Plan.from_config(plan_config(layers)))
    assert [p["location"] for p in a.project["plots"]] == [p["location"] for p in b.project["plots"]]
    c = build(Plan.from_config(plan_config(layers, seed=8)))
    assert [p["location"] for p in a.project["plots"]] != [p["location"] for p in c.project["plots"]]


def test_reserves_get_their_own_codes(layers) -> None:
    bundle = build(Plan.from_config(plan_config(layers, reserves_per_stratum=2)))
    reserves = [p["plot_code"] for p in bundle.project["plots"] if p["status"] == "reserve"]
    assert reserves == ["GRS-S1-R001", "GRS-S1-R002", "GRS-S2-R001", "GRS-S2-R002"]
    assert bundle.project["sampling_design"]["n_plots"] == 20


def test_systematic_grid(layers) -> None:
    bundle = build(
        Plan.from_config(
            plan_config(layers, type="systematic_grid", grid_spacing_m=100, n_plots=None, allocation=None, min_distance_m=0)
        )
    )
    n = bundle.project["sampling_design"]["n_plots"]
    # About 1.2 km2 minus the pond (~0.05 km2) at one point per hectare.
    assert 105 <= n <= 125
    assert check(bundle).ready


def test_impossible_spacing_is_explained(layers) -> None:
    with pytest.raises(DesignError, match="could only place"):
        build(Plan.from_config(plan_config(layers, n_plots=200, min_distance_m=150)))


def test_allocation_rules() -> None:
    assert allocate(10, {"A": 70.0, "B": 25.0, "C": 5.0}, "proportional_to_area") == {"A": 7, "B": 2, "C": 1}
    assert allocate(7, {"A": 1.0, "B": 1.0}, "equal") == {"A": 4, "B": 3}
    assert allocate(0, {"A": 1.0, "B": 1.0}, "custom", {"A": 3, "B": 9}) == {"A": 3, "B": 9}
    with pytest.raises(DesignError):
        allocate(0, {"A": 1.0, "B": 1.0}, "custom", {"A": 3})
    with pytest.raises(DesignError):
        allocate(1, {"A": 1.0, "B": 1.0}, "equal")


def test_small_stratum_warns(layers) -> None:
    bundle = build(Plan.from_config(plan_config(layers, n_plots=8)))
    lines = check(bundle).lines()
    assert any("stratum S2 has 2 planned plots" in line for line in lines)


def test_edited_protocol_blocks_export(layers, tmp_path: Path) -> None:
    bundle = build(Plan.from_config(plan_config(layers)))
    bundle.protocol_bytes = bundle.protocol_bytes.replace(b"Grassland", b"Edited")
    readiness = check(bundle)
    assert not readiness.ready
    with pytest.raises(NotReady):
        write_package(bundle, readiness, tmp_path / "pkg")


def test_layer_without_crs_is_rejected(tmp_path: Path) -> None:
    import geopandas as gpd
    from shapely.geometry import box

    with pytest.warns(UserWarning):
        gpd.GeoDataFrame(geometry=[box(0, 0, 1, 1)]).to_file(tmp_path / "nocrs.shp")
    with pytest.raises(LayerError, match="no coordinate reference system"):
        read_area(tmp_path / "nocrs.shp")


def test_checklist_csv(layers, tmp_path: Path) -> None:
    checklist = checklist_from_csv(layers["species"], "Test", "1.0.0", PROV, PROV)
    assert schema_errors("checklist.schema.json", checklist) == []
    assert [t["taxon_id"] for t in checklist["taxa"]] == ["t-0001", "t-0002", "t-0003", "t-0004"]
    bad = tmp_path / "bad.csv"
    bad.write_text(
        "scientific_name,family,groups\nThemeda triandra,Poaceae,grasses\nThemeda  triandra,Poaceae,grasses\n"
        "Cyperus rotundus,,sedges\n"
    )
    with pytest.raises(ChecklistError) as exc:
        checklist_from_csv(bad, "Test", "1.0.0", PROV, PROV)
    assert "listed twice" in str(exc.value) and "family is empty" in str(exc.value)
    nocol = tmp_path / "nocol.csv"
    nocol.write_text("name,family\nX,Y\n")
    with pytest.raises(ChecklistError, match="missing column"):
        checklist_from_csv(nocol, "Test", "1.0.0", PROV, PROV)


def test_cli_build(layers, tmp_path: Path, capsys) -> None:
    assert cli(["build", str(plan_config(layers)), "--out", str(tmp_path / "pkg")]) == 0
    assert "Project package written" in capsys.readouterr().out
    gpx = (tmp_path / "pkg" / "plots.gpx").read_text()
    assert gpx.count("<wpt ") == 20


def test_publish_reports_server_problems(layers, tmp_path: Path) -> None:
    bundle = build(Plan.from_config(plan_config(layers)))
    pkg = write_package(bundle, check(bundle), tmp_path / "pkg")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/auth/token":
            return httpx.Response(200, json={"access_token": "t", "refresh_token": "r", "token_type": "bearer"})
        assert request.headers["Authorization"] == "Bearer t"
        return httpx.Response(409, json={"detail": "Version 1.0.0 must be higher than the latest published version 1.0.0"})

    with pytest.raises(PublishError, match="must be higher"):
        publish_package(pkg, "http://server", "a@b.org", "pw", transport=httpx.MockTransport(handler))
