"""Turn a plan specification into a contract-valid project bundle."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np
from shapely.geometry import Point

from habitat_contracts.canonical import file_hash

from . import __version__
from .checklist_csv import checklist_from_csv
from .geo import Projector, geojson, read_area, read_strata, utm_crs_for
from .ids import uuid7
from .sampling import (
    DesignError,
    SamplePoint,
    allocate,
    random_points,
    sampling_frame,
    stratified_random,
    systematic_grid,
)

DesignType = Literal["systematic_grid", "simple_random", "stratified_random"]


@dataclass
class Design:
    type: DesignType
    n_plots: int | None = None
    allocation: Literal["equal", "proportional_to_area", "custom"] | None = None
    custom_allocation: dict[str, int] | None = None
    grid_spacing_m: float | None = None
    min_distance_m: float = 0.0
    seed: int | None = None
    reserves_per_stratum: int = 0


@dataclass
class Plan:
    name: str
    code: str
    objectives: list[str]
    study_area_file: Path
    study_area_provenance: dict
    protocol_file: Path
    design: Design
    checklist_file: Path | None = None
    checklist_csv: dict | None = None
    strata_file: Path | None = None
    strata_id_field: str | None = None
    strata_name_field: str | None = None
    strata_habitat_field: str | None = None
    exclusions: list[dict] = field(default_factory=list)  # {"file": Path, "reason": str}
    description: str | None = None
    study_area_name: str | None = None
    created_by: str | None = None
    project_id: str | None = None
    project_version: str = "1.0.0"
    qc_defaults: dict | None = None

    @classmethod
    def from_config(cls, path: str | Path) -> Plan:
        path = Path(path)
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")), path.parent)

    @classmethod
    def from_dict(cls, cfg: dict, base: Path) -> Plan:
        """Build a plan from a configuration dict; relative file paths resolve against `base`."""

        def p(value: str | None) -> Path | None:
            return (base / value).resolve() if value else None

        sa = cfg["study_area"]
        strata = cfg.get("strata") or {}
        checklist = cfg["checklist"]
        if isinstance(checklist, dict):
            checklist = {**checklist, "csv": p(checklist["csv"])}
        return cls(
            name=cfg["name"],
            code=cfg["code"],
            objectives=cfg["objectives"],
            description=cfg.get("description"),
            study_area_file=p(sa["file"]),
            study_area_name=sa.get("name"),
            study_area_provenance={k: v for k, v in sa.items() if k not in ("file", "name")},
            strata_file=p(strata.get("file")),
            strata_id_field=strata.get("id_field"),
            strata_name_field=strata.get("name_field"),
            strata_habitat_field=strata.get("habitat_field"),
            exclusions=[{"file": p(z["file"]), "reason": z["reason"]} for z in cfg.get("exclusions", [])],
            design=Design(**cfg["design"]),
            protocol_file=p(cfg["protocol"]),
            checklist_file=p(checklist) if isinstance(checklist, str) else None,
            checklist_csv=checklist if isinstance(checklist, dict) else None,
            created_by=cfg.get("created_by"),
            project_id=cfg.get("project_id"),
            project_version=cfg.get("project_version", "1.0.0"),
            qc_defaults=cfg.get("qc_defaults"),
        )


@dataclass
class Bundle:
    project: dict
    protocol: dict
    protocol_bytes: bytes
    checklist: dict
    checklist_bytes: bytes
    metric_epsg: str
    points_metric: list[SamplePoint]
    design_notes: list[str] = field(default_factory=list)


def _dump(obj: Any) -> bytes:
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _provenance(raw: dict, label: str) -> dict:
    out = {
        "source": raw.get("source") or "Researcher-supplied",
        "retrieved_at": raw.get("retrieved_at") or datetime.now(UTC).replace(microsecond=0).isoformat(),
        "licence": raw.get("licence") or "not specified",
        "redistribution": raw.get("redistribution") or "unknown",
    }
    for k in ("source_url", "source_record_id", "attribution"):
        if raw.get(k):
            out[k] = raw[k]
    return out


def build(plan: Plan) -> Bundle:
    if not plan.code.isalnum() or not plan.code[0].isalpha() or not plan.code.isupper():
        raise DesignError("project code must be 2 to 10 capital letters or digits, starting with a letter (e.g. GRS)")
    d = plan.design
    seed = d.seed if d.seed is not None else int(np.random.SeedSequence().entropy % 2**31)
    rng = np.random.default_rng(seed)

    area_wgs = read_area(plan.study_area_file)
    proj = Projector(utm_crs_for(area_wgs))
    area_m = proj.to_metric(area_wgs)
    exclusions_wgs = [(z, read_area(z["file"])) for z in plan.exclusions]
    frame = sampling_frame(area_m, [proj.to_metric(g) for _, g in exclusions_wgs])
    strata = (
        read_strata(plan.strata_file, plan.strata_id_field, plan.strata_name_field, plan.strata_habitat_field)
        if plan.strata_file
        else []
    )
    strata_m = {s.stratum_id: proj.to_metric(s.geometry) for s in strata}
    notes: list[str] = [f"random seed {seed}", f"metric CRS {proj.epsg}"]

    if d.type == "systematic_grid":
        if not d.grid_spacing_m:
            raise DesignError("systematic grid needs grid_spacing_m")
        xy = systematic_grid(frame, d.grid_spacing_m, rng)
        points = [SamplePoint(x, y, _stratum_of(strata_m, x, y), "planned") for x, y in xy]
        notes.append(f"{len(points)} grid points at {d.grid_spacing_m:g} m spacing")
    elif d.type == "simple_random":
        if not d.n_plots:
            raise DesignError("simple random sampling needs n_plots")
        xy = random_points(frame, d.n_plots + d.reserves_per_stratum, rng, d.min_distance_m)
        points = [
            SamplePoint(x, y, _stratum_of(strata_m, x, y), "planned" if i < d.n_plots else "reserve")
            for i, (x, y) in enumerate(xy)
        ]
    elif d.type == "stratified_random":
        if not strata:
            raise DesignError("stratified random sampling needs a strata layer")
        if not d.n_plots and d.allocation != "custom":
            raise DesignError("stratified random sampling needs n_plots")
        areas = {sid: g.intersection(frame).area for sid, g in strata_m.items()}
        alloc = allocate(d.n_plots or 0, areas, d.allocation or "proportional_to_area", d.custom_allocation)
        points = stratified_random(frame, strata_m, alloc, rng, d.min_distance_m, d.reserves_per_stratum)
        notes.append("allocation " + ", ".join(f"{k}: {v}" for k, v in alloc.items()))
    else:
        raise DesignError(f"unknown design type '{d.type}'")

    protocol_bytes = plan.protocol_file.read_bytes()
    protocol = json.loads(protocol_bytes)
    if plan.checklist_csv:
        c = plan.checklist_csv
        backbone = _provenance(c.get("backbone", {}), "backbone")
        checklist = checklist_from_csv(
            c["csv"],
            c["name"],
            c.get("version", "1.0.0"),
            _provenance(c.get("provenance", {}), "checklist"),
            backbone,
            c.get("region"),
        )
        checklist_bytes = _dump(checklist)
    else:
        checklist_bytes = plan.checklist_file.read_bytes()
        checklist = json.loads(checklist_bytes)

    counters: dict[tuple[str, str], int] = {}
    plots = []
    for pt in points:
        segment = pt.stratum_id or "S0"
        kind = "Q" if pt.status == "planned" else "R"
        counters[(segment, kind)] = counters.get((segment, kind), 0) + 1
        loc = proj.to_wgs84(Point(pt.x, pt.y))
        plot = {
            "plot_id": uuid7(),
            "plot_code": f"{plan.code}-{segment}-{kind}{counters[(segment, kind)]:03d}",
            "location": geojson(loc),
            "status": pt.status,
        }
        if pt.stratum_id:
            plot["stratum_id"] = pt.stratum_id
        plots.append(plot)

    sampling_design: dict[str, Any] = {
        "type": d.type,
        "n_plots": sum(1 for p in points if p.status == "planned"),
        "projected_crs": proj.epsg,
        "random_seed": seed,
        "generator": f"habitat-planner {__version__}",
    }
    if d.min_distance_m:
        sampling_design["min_distance_m"] = d.min_distance_m
    if d.type == "systematic_grid":
        sampling_design["grid_spacing_m"] = d.grid_spacing_m
    if d.type == "stratified_random":
        sampling_design["allocation"] = d.allocation or "proportional_to_area"

    project: dict[str, Any] = {
        "schema_version": "1.0.0",
        "project_id": plan.project_id or uuid7(),
        "project_version": plan.project_version,
        "code": plan.code,
        "name": plan.name,
        "created_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "created_by": plan.created_by or "00000000-0000-7000-8000-000000000000",
        "objectives": plan.objectives,
        "study_area": {
            "geometry": geojson(area_wgs),
            "provenance": _provenance(plan.study_area_provenance, "study area"),
        },
        "sampling_design": sampling_design,
        "plots": plots,
        "protocol_ref": {
            "id": protocol.get("protocol_id"),
            "version": protocol.get("protocol_version"),
            "file": "protocol.json",
            "hash": file_hash(protocol_bytes),
        },
        "checklist_ref": {
            "id": checklist.get("checklist_id"),
            "version": checklist.get("checklist_version"),
            "file": "checklist.json",
            "hash": file_hash(checklist_bytes),
        },
    }
    if plan.description:
        project["description"] = plan.description
    if plan.study_area_name:
        project["study_area"]["name"] = plan.study_area_name
    if exclusions_wgs:
        project["exclusion_zones"] = [
            {"zone_id": f"z{i + 1}", "reason": z["reason"], "geometry": geojson(g)} for i, (z, g) in enumerate(exclusions_wgs)
        ]
    if strata:
        project["strata"] = []
        for s in strata:
            entry = {
                "stratum_id": s.stratum_id,
                "name": s.name,
                "geometry": geojson(s.geometry),
                "area_m2": round(strata_m[s.stratum_id].area, 1),
            }
            if s.habitat:
                entry["habitat"] = s.habitat
            project["strata"].append(entry)
    if plan.qc_defaults:
        project["qc_defaults"] = plan.qc_defaults
    return Bundle(project, protocol, protocol_bytes, checklist, checklist_bytes, proj.epsg, points, notes)


def _stratum_of(strata_m: dict, x: float, y: float) -> str | None:
    p = Point(x, y)
    for sid in sorted(strata_m):
        if strata_m[sid].covers(p):
            return sid
    return None


def project_bytes(bundle: Bundle) -> bytes:
    return _dump(bundle.project)


def write_json(path: Path, obj: Any) -> None:
    path.write_bytes(_dump(obj))
