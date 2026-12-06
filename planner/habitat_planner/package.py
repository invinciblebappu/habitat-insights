"""Write a project package folder: the three contract files plus GIS-friendly copies of the plots."""

from __future__ import annotations

import json
from pathlib import Path
from xml.sax.saxutils import escape

from .builder import Bundle, project_bytes
from .readiness import Readiness

PACKAGE_FILES = ("project.json", "protocol.json", "checklist.json")


class NotReady(RuntimeError):
    pass


def plots_geojson(project: dict) -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": p["location"],
                "properties": {
                    "plot_code": p["plot_code"],
                    "plot_id": p["plot_id"],
                    "status": p["status"],
                    "stratum_id": p.get("stratum_id"),
                },
            }
            for p in project["plots"]
        ],
    }


def plots_gpx(project: dict) -> str:
    rows = []
    for p in project["plots"]:
        lon, lat = p["location"]["coordinates"]
        rows.append(f'  <wpt lat="{lat}" lon="{lon}"><name>{escape(p["plot_code"])}</name><type>{p["status"]}</type></wpt>')
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<gpx version="1.1" creator="HABITAT Insights Planner" xmlns="http://www.topografix.com/GPX/1/1">\n'
        + "\n".join(rows)
        + "\n</gpx>\n"
    )


def write_package(bundle: Bundle, readiness: Readiness, out_dir: str | Path) -> Path:
    if not readiness.ready:
        raise NotReady("project is not ready:\n" + "\n".join(readiness.lines()))
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "project.json").write_bytes(project_bytes(bundle))
    (out / "protocol.json").write_bytes(bundle.protocol_bytes)
    (out / "checklist.json").write_bytes(bundle.checklist_bytes)
    (out / "plots.geojson").write_text(json.dumps(plots_geojson(bundle.project), indent=1), encoding="utf-8")
    (out / "plots.gpx").write_text(plots_gpx(bundle.project), encoding="utf-8")
    (out / "readiness.txt").write_text("\n".join(readiness.lines() + [""] + bundle.design_notes) + "\n", encoding="utf-8")
    return out
