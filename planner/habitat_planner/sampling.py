"""Sampling designs. All geometry here is in a metric CRS (metres).

Every design is reproducible: the same inputs and seed give the same points.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np
from shapely import contains_xy, prepare
from shapely.geometry import MultiPolygon, Point, Polygon
from shapely.geometry.base import BaseGeometry

# Points are kept this far inside every boundary so rounding coordinates to ~1 cm
# can never move a point outside the study area or into an exclusion zone.
EDGE_MARGIN_M = 0.05
MAX_DRAWS_PER_POINT = 2000


class DesignError(ValueError):
    """The requested design cannot be produced with these inputs."""


@dataclass(frozen=True)
class SamplePoint:
    x: float
    y: float
    stratum_id: str | None
    status: Literal["planned", "reserve"]


def sampling_frame(area: BaseGeometry, exclusions: list[BaseGeometry]) -> Polygon | MultiPolygon:
    frame = area
    for zone in exclusions:
        frame = frame.difference(zone)
    frame = frame.buffer(-EDGE_MARGIN_M)
    if frame.is_empty:
        raise DesignError("nothing is left to sample after removing exclusion zones")
    return frame


def _far_enough(x: float, y: float, xs: list[float], ys: list[float], min_distance: float) -> bool:
    if min_distance <= 0 or not xs:
        return True
    d2 = (np.asarray(xs) - x) ** 2 + (np.asarray(ys) - y) ** 2
    return bool(d2.min() >= min_distance**2)


def random_points(
    frame: BaseGeometry,
    n: int,
    rng: np.random.Generator,
    min_distance: float = 0.0,
    existing: list[tuple[float, float]] | None = None,
    label: str = "study area",
) -> list[tuple[float, float]]:
    """n uniformly random points in frame, each at least min_distance from every other and from `existing`."""
    if n <= 0:
        return []
    prepare(frame)
    minx, miny, maxx, maxy = frame.bounds
    xs = [p[0] for p in existing or []]
    ys = [p[1] for p in existing or []]
    out: list[tuple[float, float]] = []
    budget = n * MAX_DRAWS_PER_POINT
    batch = 256
    while len(out) < n and budget > 0:
        cx = rng.uniform(minx, maxx, batch)
        cy = rng.uniform(miny, maxy, batch)
        budget -= batch
        inside = contains_xy(frame, cx, cy)
        for x, y in zip(cx[inside], cy[inside], strict=True):
            if _far_enough(x, y, xs, ys, min_distance):
                out.append((float(x), float(y)))
                xs.append(float(x))
                ys.append(float(y))
                if len(out) == n:
                    break
    if len(out) < n:
        raise DesignError(
            f"could only place {len(out)} of {n} points in the {label} with a minimum distance of {min_distance:g} m; "
            "reduce the number of points or the minimum distance"
        )
    return out


def systematic_grid(frame: BaseGeometry, spacing: float, rng: np.random.Generator) -> list[tuple[float, float]]:
    """A square grid with a random start, clipped to the frame."""
    if spacing <= 0:
        raise DesignError("grid spacing must be positive")
    minx, miny, maxx, maxy = frame.bounds
    if (maxx - minx) / spacing * (maxy - miny) / spacing > 1_000_000:
        raise DesignError("grid spacing is too small for this study area (over a million candidate points)")
    ox, oy = rng.uniform(0, spacing, 2)
    gx = np.arange(minx - spacing + ox, maxx + spacing, spacing)
    gy = np.arange(miny - spacing + oy, maxy + spacing, spacing)
    xx, yy = np.meshgrid(gx, gy)
    xx, yy = xx.ravel(), yy.ravel()
    prepare(frame)
    inside = contains_xy(frame, xx, yy)
    pts = [(float(x), float(y)) for x, y in zip(xx[inside], yy[inside], strict=True)]
    if not pts:
        raise DesignError(f"no grid point at {spacing:g} m spacing falls inside the study area; use a smaller spacing")
    return pts


def allocate(n_total: int, areas: dict[str, float], method: str, custom: dict[str, int] | None = None) -> dict[str, int]:
    """Split n_total among strata. Proportional allocation uses the largest-remainder method."""
    ids = sorted(areas)
    if method == "custom":
        if not custom or set(custom) != set(ids):
            raise DesignError(f"custom allocation must give a number for every stratum: {ids}")
        if any(v < 0 for v in custom.values()):
            raise DesignError("custom allocation cannot be negative")
        return {k: int(custom[k]) for k in ids}
    if n_total < len(ids):
        raise DesignError(f"{n_total} points cannot cover {len(ids)} strata; use at least one point per stratum")
    if method == "equal":
        base, extra = divmod(n_total, len(ids))
        return {k: base + (1 if i < extra else 0) for i, k in enumerate(ids)}
    if method == "proportional_to_area":
        total = sum(areas.values())
        exact = {k: n_total * areas[k] / total for k in ids}
        out = {k: max(1, math.floor(v)) for k, v in exact.items()}
        while sum(out.values()) < n_total:
            k = max(ids, key=lambda k: (exact[k] - out[k], areas[k]))
            out[k] += 1
        while sum(out.values()) > n_total:
            k = max((k for k in ids if out[k] > 1), key=lambda k: out[k] - exact[k])
            out[k] -= 1
        return out
    raise DesignError(f"unknown allocation method '{method}'")


def stratified_random(
    frame: BaseGeometry,
    strata: dict[str, BaseGeometry],
    allocation: dict[str, int],
    rng: np.random.Generator,
    min_distance: float = 0.0,
    reserves_per_stratum: int = 0,
) -> list[SamplePoint]:
    points: list[SamplePoint] = []
    placed: list[tuple[float, float]] = []
    for sid in sorted(strata):
        part = strata[sid].intersection(frame)
        if part.is_empty:
            raise DesignError(f"stratum {sid} has no area left inside the sampling frame")
        n = allocation[sid] + reserves_per_stratum
        pts = random_points(part, n, rng, min_distance, existing=placed, label=f"stratum {sid}")
        placed += pts
        for i, (x, y) in enumerate(pts):
            points.append(SamplePoint(x, y, sid, "planned" if i < allocation[sid] else "reserve"))
    return points


def nearest_neighbour_distances(points: list[tuple[float, float]]) -> np.ndarray:
    if len(points) < 2:
        return np.array([])
    a = np.asarray(points)
    d = np.sqrt(((a[:, None, :] - a[None, :, :]) ** 2).sum(-1))
    np.fill_diagonal(d, np.inf)
    return d.min(axis=1)


def point_in(geom: BaseGeometry, x: float, y: float) -> bool:
    return geom.covers(Point(x, y))
