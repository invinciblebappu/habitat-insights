"""Spatial rules shared by the Planner and the server. Requires shapely (extra 'spatial')."""

from __future__ import annotations

from shapely.geometry import shape


def plot_placement_problems(project: dict) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) for plot placement against the study area, exclusions and strata.

    Errors: a planned or reserve plot outside the study area or inside an exclusion zone, or an
    invalid study area. Warnings: a plot outside the stratum it names. Dropped plots are ignored.
    """
    errors: list[str] = []
    warnings: list[str] = []
    area = shape(project["study_area"]["geometry"])
    if not area.is_valid:
        errors.append("project: study_area geometry is not valid (self-intersecting or malformed)")
        return errors, warnings
    exclusions = [(z["zone_id"], shape(z["geometry"])) for z in project.get("exclusion_zones", [])]
    strata = {s["stratum_id"]: shape(s["geometry"]) for s in project.get("strata", [])}
    for plot in project["plots"]:
        if plot["status"] == "dropped":
            continue
        point = shape(plot["location"])
        code = plot["plot_code"]
        if not area.covers(point):
            errors.append(f"project: plot {code} lies outside the study area")
        for zone_id, zone in exclusions:
            if zone.covers(point):
                errors.append(f"project: plot {code} lies inside exclusion zone '{zone_id}'")
        stratum = plot.get("stratum_id")
        if stratum and stratum in strata and not strata[stratum].covers(point):
            warnings.append(f"project: plot {code} lies outside its stratum '{stratum}'")
    return errors, warnings
