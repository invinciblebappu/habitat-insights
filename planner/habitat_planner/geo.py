"""Reading vector layers and moving between WGS 84 and a metric CRS."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import shapely
from pyproj import CRS, Transformer
from shapely import make_valid
from shapely.geometry import MultiPolygon, Polygon, mapping
from shapely.geometry.base import BaseGeometry

WGS84 = CRS.from_epsg(4326)
SUPPORTED = {".geojson", ".json", ".gpkg", ".shp", ".kml", ".fgb"}


class LayerError(ValueError):
    """A layer cannot be used as a study area, stratum layer or exclusion layer."""


def _polygonal(geom: BaseGeometry, label: str) -> Polygon | MultiPolygon:
    geom = make_valid(geom)
    if geom.geom_type == "GeometryCollection":
        polys = [g for g in geom.geoms if g.geom_type in ("Polygon", "MultiPolygon")]
        geom = gpd.GeoSeries(polys).union_all() if polys else geom
    if geom.geom_type not in ("Polygon", "MultiPolygon") or geom.is_empty:
        raise LayerError(f"{label}: expected polygons, found {geom.geom_type}")
    return geom


def read_layer(path: str | Path) -> gpd.GeoDataFrame:
    path = Path(path)
    if path.suffix.lower() not in SUPPORTED:
        raise LayerError(f"{path.name}: unsupported format; use one of {sorted(SUPPORTED)}")
    gdf = gpd.read_file(path)
    if gdf.empty:
        raise LayerError(f"{path.name}: layer has no features")
    if gdf.crs is None:
        raise LayerError(f"{path.name}: layer has no coordinate reference system; define one in QGIS first")
    return gdf.to_crs(WGS84)


def read_area(path: str | Path) -> Polygon | MultiPolygon:
    """All features of a layer dissolved into one study-area geometry in WGS 84."""
    gdf = read_layer(path)
    return _polygonal(gdf.geometry.union_all(), Path(path).name)


@dataclass(frozen=True)
class Stratum:
    stratum_id: str
    name: str
    geometry: Polygon | MultiPolygon  # WGS 84
    habitat: str | None = None


def read_strata(
    path: str | Path, id_field: str, name_field: str | None = None, habitat_field: str | None = None
) -> list[Stratum]:
    """Strata from a polygon layer; features sharing an ID are dissolved together."""
    gdf = read_layer(path)
    for f in (id_field, name_field, habitat_field):
        if f and f not in gdf.columns:
            raise LayerError(
                f"{Path(path).name}: field '{f}' not found; available: {[c for c in gdf.columns if c != 'geometry']}"
            )
    out = []
    for sid, group in gdf.groupby(gdf[id_field].astype(str), sort=True):
        clean = "".join(ch for ch in sid.upper() if ch.isalnum())[:6]
        if not clean:
            raise LayerError(f"stratum ID '{sid}' has no letters or digits")
        first = group.iloc[0]
        out.append(
            Stratum(
                stratum_id=clean,
                name=str(first[name_field]) if name_field else sid,
                geometry=_polygonal(group.geometry.union_all(), f"stratum {sid}"),
                habitat=str(first[habitat_field]) if habitat_field else None,
            )
        )
    ids = [s.stratum_id for s in out]
    if len(set(ids)) != len(ids):
        raise LayerError("two strata collapse to the same ID after cleaning; use short unique IDs like S1, S2")
    return out


def utm_crs_for(geom: BaseGeometry) -> CRS:
    """The UTM zone containing the geometry's centroid (WGS 84 / UTM, metres)."""
    c = geom.centroid
    zone = int((c.x + 180) // 6) + 1
    return CRS.from_epsg((32600 if c.y >= 0 else 32700) + zone)


class Projector:
    """Transforms between WGS 84 and one metric CRS."""

    def __init__(self, metric: CRS) -> None:
        self.metric = metric
        self._fwd = Transformer.from_crs(WGS84, metric, always_xy=True)
        self._inv = Transformer.from_crs(metric, WGS84, always_xy=True)

    @property
    def epsg(self) -> str:
        code = self.metric.to_epsg()
        if code is None:
            raise LayerError("the metric CRS has no EPSG code")
        return f"EPSG:{code}"

    def to_metric(self, geom: BaseGeometry) -> BaseGeometry:
        return shapely.transform(geom, self._fwd.transform, interleaved=False)

    def to_wgs84(self, geom: BaseGeometry) -> BaseGeometry:
        return shapely.transform(geom, self._inv.transform, interleaved=False)


def geojson(geom: BaseGeometry, digits: int = 7) -> dict:
    """GeoJSON geometry with coordinates rounded (7 decimals of a degree is about 1 cm)."""

    def rnd(obj):
        if isinstance(obj, float):
            return round(obj, digits)
        if isinstance(obj, (list, tuple)):
            return [rnd(o) for o in obj]
        return obj

    m = mapping(geom)
    return {"type": m["type"], "coordinates": rnd(m["coordinates"])}
