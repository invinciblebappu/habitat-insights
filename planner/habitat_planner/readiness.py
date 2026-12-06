"""Project readiness checks. Export and publishing are blocked while any error remains."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Literal

from habitat_contracts.spatial import plot_placement_problems
from habitat_contracts.validate import check_bundle

from .builder import Bundle
from .sampling import nearest_neighbour_distances

Level = Literal["error", "warning", "info"]

# The R core refuses sample-based rarefaction and Chao2 below this many quadrats per unit.
MIN_QUADRATS_PER_UNIT = 5


@dataclass
class Readiness:
    items: list[tuple[Level, str]] = field(default_factory=list)

    def add(self, level: Level, message: str) -> None:
        self.items.append((level, message))

    @property
    def ready(self) -> bool:
        return not any(level == "error" for level, _ in self.items)

    def lines(self) -> list[str]:
        order = {"error": 0, "warning": 1, "info": 2}
        return [f"{level.upper():7} {msg}" for level, msg in sorted(self.items, key=lambda i: order[i[0]])]


def check(bundle: Bundle) -> Readiness:
    r = Readiness()
    project, protocol, checklist = bundle.project, bundle.protocol, bundle.checklist

    for problem in check_bundle(project, protocol, checklist, bundle.protocol_bytes, bundle.checklist_bytes):
        r.add("error", problem)
    if not r.ready:
        return r
    errors, warnings = plot_placement_problems(project)
    for e in errors:
        r.add("error", e)
    for w in warnings:
        r.add("warning", w)

    planned = [p for p in project["plots"] if p["status"] == "planned"]
    reserves = [p for p in project["plots"] if p["status"] == "reserve"]
    r.add("info", f"{len(planned)} planned plots and {len(reserves)} reserve plots")

    min_d = project["sampling_design"].get("min_distance_m", 0)
    nn = nearest_neighbour_distances([(p.x, p.y) for p in bundle.points_metric])
    if nn.size:
        r.add(
            "info",
            f"nearest-neighbour distance between plots: min {nn.min():.0f} m, median {float(sorted(nn)[len(nn) // 2]):.0f} m",
        )
        if min_d and nn.min() < min_d - 0.01:
            r.add("error", f"two plots are {nn.min():.1f} m apart, closer than the {min_d:g} m minimum")

    if project.get("strata"):
        per = Counter(p.get("stratum_id") for p in planned)
        for s in project["strata"]:
            n = per.get(s["stratum_id"], 0)
            if n < MIN_QUADRATS_PER_UNIT:
                r.add(
                    "warning",
                    f"stratum {s['stratum_id']} has {n} planned plots; stratum-level richness estimates "
                    f"(rarefaction, Chao2) need at least {MIN_QUADRATS_PER_UNIT}",
                )
        outside = per.get(None, 0)
        if outside:
            r.add("warning", f"{outside} planned plots fall outside every stratum")
    elif len(planned) < MIN_QUADRATS_PER_UNIT:
        r.add("warning", f"only {len(planned)} planned plots; richness estimation needs at least {MIN_QUADRATS_PER_UNIT}")

    prov = project["study_area"]["provenance"]
    if prov["licence"] == "not specified":
        r.add("warning", "study area licence is not specified; record it if the boundary came from another organisation")

    kinds = {q["kind"] for q in protocol.get("qc_rules", [])}
    for kind, why in (("gps_accuracy", "GPS accuracy"), ("distance_from_point", "distance from the planned plot")):
        if kind not in kinds:
            r.add("warning", f"protocol has no QC rule for {why}")
    if not any(f["analysis_role"] in ("cover", "abundance") for f in protocol["fields"] if "analysis_role" in f):
        r.add("warning", "protocol records neither cover nor abundance; IVI and diversity analyses will not be possible")

    taxa = checklist["taxa"]
    no_powo = sum(1 for t in taxa if "powo_id" not in t)
    r.add("info", f"checklist has {len(taxa)} taxa in {len({t['family'] for t in taxa})} families")
    if no_powo:
        r.add("warning", f"{no_powo} of {len(taxa)} checklist taxa have no POWO identifier; verify names against POWO")
    groups_needed = set(protocol["target_groups"])
    groups_present = {g for t in taxa for g in t["groups"]}
    for g in sorted(groups_needed - groups_present):
        r.add("warning", f"protocol targets '{g}' but the checklist has no taxa in that group")

    if project["created_by"].startswith("00000000-"):
        r.add("info", "created_by is a placeholder; the server records the publishing account")
    return r
