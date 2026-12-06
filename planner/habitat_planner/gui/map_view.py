"""A light vector preview of the plan: study area, strata, exclusion zones and plots.
Drawn in the project's metric CRS so distances look true; not a replacement for QGIS."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView
from shapely.geometry.base import BaseGeometry

STRATUM_COLOURS = ["#7fb069", "#e6aa68", "#6a9fb5", "#c97b84", "#a07cc5", "#d4c26a", "#5fb3a1", "#b5838d"]


def _polygons(geom: BaseGeometry):
    if geom.geom_type == "Polygon":
        yield geom
    elif geom.geom_type in ("MultiPolygon", "GeometryCollection"):
        for g in geom.geoms:
            yield from _polygons(g)


def _path(geom: BaseGeometry) -> QPainterPath:
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.OddEvenFill)
    for poly in _polygons(geom):
        for ring in [poly.exterior, *poly.interiors]:
            # Scene y grows downwards, map y (northing) grows upwards.
            path.addPolygon(QPolygonF([QPointF(x, -y) for x, y in ring.coords]))
            path.closeSubpath()
    return path


class MapView(QGraphicsView):
    def __init__(self) -> None:
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setBackgroundBrush(QColor("#fbfaf7"))
        self.point_count = 0

    def wheelEvent(self, event) -> None:
        factor = 1.2 if event.angleDelta().y() > 0 else 1 / 1.2
        self.scale(factor, factor)

    def show_plan(
        self,
        area: BaseGeometry,
        strata: dict[str, BaseGeometry],
        exclusions: list[BaseGeometry],
        points: list[tuple[float, float, str]],
    ) -> None:
        """All geometry in metres. points = (x, y, status)."""
        scene = self.scene()
        scene.clear()
        minx, miny, maxx, maxy = area.bounds
        unit = max(maxx - minx, maxy - miny) / 400  # one screen pixel at fit-to-view, roughly
        cosmetic = QPen(QColor("#333333"), 0)
        for i, sid in enumerate(sorted(strata)):
            colour = QColor(STRATUM_COLOURS[i % len(STRATUM_COLOURS)])
            colour.setAlpha(90)
            scene.addPath(_path(strata[sid].intersection(area)), QPen(Qt.PenStyle.NoPen), QBrush(colour))
            c = strata[sid].intersection(area).representative_point()
            label = scene.addSimpleText(sid)
            label.setScale(unit * 1.2)
            label.setPos(c.x, -c.y)
        scene.addPath(_path(area), QPen(QColor("#2f4f2f"), 2 * unit), QBrush(Qt.BrushStyle.NoBrush))
        for zone in exclusions:
            scene.addPath(
                _path(zone.intersection(area)),
                QPen(QColor("#8b0000"), unit),
                QBrush(QColor("#8b0000"), Qt.BrushStyle.BDiagPattern),
            )
        r = 3 * unit
        for x, y, status in points:
            if status == "planned":
                scene.addEllipse(x - r, -y - r, 2 * r, 2 * r, cosmetic, QBrush(QColor("#1b1b1b")))
            else:
                scene.addEllipse(x - r, -y - r, 2 * r, 2 * r, QPen(QColor("#1b1b1b"), unit), QBrush(Qt.BrushStyle.NoBrush))
        self.point_count = len(points)
        self.fitInView(
            scene.itemsBoundingRect().adjusted(-10 * unit, -10 * unit, 10 * unit, 10 * unit), Qt.AspectRatioMode.KeepAspectRatio
        )
