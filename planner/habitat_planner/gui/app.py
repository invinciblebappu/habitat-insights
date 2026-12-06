"""HABITAT Insights Planner: desktop window over the planning engine.

Every value in the form maps to the same plan configuration the command line uses, so a plan
saved here can be rebuilt exactly with `habitat-plan build`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from pyproj import CRS
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from shapely.geometry import shape

from .. import __version__
from ..builder import Bundle, Plan, build
from ..geo import Projector, read_layer
from ..package import write_package
from ..publish import PublishError, publish_package
from ..readiness import Readiness, check
from .map_view import MapView

OBJECTIVES = [
    ("species_richness", "Species richness"),
    ("diversity", "Diversity"),
    ("phytosociology_ivi", "Phytosociology (IVI)"),
    ("community_composition", "Community composition"),
    ("sampling_adequacy", "Sampling adequacy"),
    ("restoration_monitoring", "Restoration monitoring"),
    ("disturbance_assessment", "Disturbance assessment"),
]
LAYER_FILTER = "Vector layers (*.gpkg *.geojson *.json *.shp *.kml *.fgb)"


class FileField(QWidget):
    def __init__(self, caption: str, file_filter: str, on_change=None) -> None:
        super().__init__()
        self.caption, self.file_filter, self.on_change = caption, file_filter, on_change
        self.edit = QLineEdit()
        self.edit.setReadOnly(True)
        self.edit.setPlaceholderText("not set")
        button = QPushButton("Browse…")
        button.clicked.connect(self.browse)
        clear = QPushButton("Clear")
        clear.clicked.connect(lambda: self.set_path(""))
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.edit, 1)
        row.addWidget(button)
        row.addWidget(clear)

    def browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, self.caption, "", self.file_filter)
        if path:
            self.set_path(path)

    def set_path(self, path: str) -> None:
        self.edit.setText(path)
        if self.on_change:
            self.on_change(path)

    def path(self) -> Path | None:
        return Path(self.edit.text()) if self.edit.text() else None


class PlannerWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"HABITAT Insights Planner {__version__}")
        self.resize(1280, 820)
        self.bundle: Bundle | None = None
        self.readiness: Readiness | None = None

        form_host = QWidget()
        form = QVBoxLayout(form_host)
        form.addWidget(self._project_box())
        form.addWidget(self._area_box())
        form.addWidget(self._design_box())
        form.addWidget(self._protocol_box())
        form.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(form_host)
        scroll.setMinimumWidth(430)

        buttons = QHBoxLayout()
        self.generate_btn = QPushButton("Generate plots and check")
        self.generate_btn.clicked.connect(self.generate)
        self.export_btn = QPushButton("Export package…")
        self.export_btn.clicked.connect(self.export)
        self.publish_btn = QPushButton("Publish to server…")
        self.publish_btn.clicked.connect(self.publish)
        for b in (self.generate_btn, self.export_btn, self.publish_btn):
            buttons.addWidget(b)
        self.export_btn.setEnabled(False)
        self.publish_btn.setEnabled(False)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(scroll, 1)
        left_layout.addLayout(buttons)

        self.map = MapView()
        self.readiness_list = QListWidget()
        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(self.map)
        right.addWidget(self.readiness_list)
        right.setSizes([560, 220])

        split = QSplitter()
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([460, 820])
        self.setCentralWidget(split)

        menu = self.menuBar().addMenu("&Plan")
        menu.addAction("Open plan…", self.open_plan)
        menu.addAction("Save plan…", self.save_plan)
        self.statusBar().showMessage("Set the study area, design, protocol and checklist, then generate plots.")

    # ----- form -------------------------------------------------------------------------------
    def _project_box(self) -> QGroupBox:
        box = QGroupBox("Project")
        f = QFormLayout(box)
        self.name = QLineEdit()
        self.code = QLineEdit()
        self.code.setMaxLength(10)
        self.code.setPlaceholderText("e.g. GRS")
        self.code.textEdited.connect(lambda t: self.code.setText("".join(c for c in t.upper() if c.isalnum())))
        self.version = QLineEdit("1.0.0")
        self.objectives = QListWidget()
        for key, label in OBJECTIVES:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.objectives.addItem(item)
        self.objectives.setMaximumHeight(150)
        f.addRow("Name", self.name)
        f.addRow("Code", self.code)
        f.addRow("Version", self.version)
        f.addRow("Objectives", self.objectives)
        return box

    def _area_box(self) -> QGroupBox:
        box = QGroupBox("Study area and strata")
        f = QFormLayout(box)
        self.area_file = FileField("Study area layer", LAYER_FILTER)
        self.area_name = QLineEdit()
        self.area_source = QLineEdit("Researcher-supplied")
        self.area_licence = QLineEdit()
        self.area_licence.setPlaceholderText("e.g. CC-BY-4.0, or leave blank if your own")
        self.strata_file = FileField("Strata layer", LAYER_FILTER, self._strata_fields)
        self.strata_id = QComboBox()
        self.strata_name = QComboBox()
        self.exclusions = QTableWidget(0, 2)
        self.exclusions.setHorizontalHeaderLabels(["Layer", "Reason"])
        self.exclusions.horizontalHeader().setStretchLastSection(True)
        self.exclusions.setMaximumHeight(110)
        add = QPushButton("Add exclusion zone…")
        add.clicked.connect(self.add_exclusion)
        f.addRow("Study area", self.area_file)
        f.addRow("Area name", self.area_name)
        f.addRow("Boundary source", self.area_source)
        f.addRow("Boundary licence", self.area_licence)
        f.addRow("Strata layer", self.strata_file)
        f.addRow("Stratum ID field", self.strata_id)
        f.addRow("Stratum name field", self.strata_name)
        f.addRow("Exclusion zones", self.exclusions)
        f.addRow("", add)
        return box

    def _design_box(self) -> QGroupBox:
        box = QGroupBox("Sampling design")
        f = QFormLayout(box)
        self.design = QComboBox()
        self.design.addItem("Stratified random", "stratified_random")
        self.design.addItem("Simple random", "simple_random")
        self.design.addItem("Systematic grid", "systematic_grid")
        self.design.currentIndexChanged.connect(self._design_changed)
        self.n_plots = QSpinBox()
        self.n_plots.setRange(1, 100000)
        self.n_plots.setValue(30)
        self.allocation = QComboBox()
        self.allocation.addItem("Proportional to area", "proportional_to_area")
        self.allocation.addItem("Equal per stratum", "equal")
        self.spacing = QDoubleSpinBox()
        self.spacing.setRange(1, 100000)
        self.spacing.setValue(100)
        self.spacing.setSuffix(" m")
        self.min_distance = QDoubleSpinBox()
        self.min_distance.setRange(0, 100000)
        self.min_distance.setValue(50)
        self.min_distance.setSuffix(" m")
        self.reserves = QSpinBox()
        self.reserves.setRange(0, 1000)
        self.seed = QSpinBox()
        self.seed.setRange(0, 2**31 - 1)
        self.seed.setValue(20260101)
        f.addRow("Design", self.design)
        f.addRow("Planned plots", self.n_plots)
        f.addRow("Allocation", self.allocation)
        f.addRow("Grid spacing", self.spacing)
        f.addRow("Minimum distance", self.min_distance)
        f.addRow("Reserve plots per stratum", self.reserves)
        f.addRow("Random seed", self.seed)
        self._design_changed()
        return box

    def _protocol_box(self) -> QGroupBox:
        box = QGroupBox("Protocol and species checklist")
        f = QFormLayout(box)
        self.protocol_file = FileField("Measurement protocol", "Protocol (*.json)")
        self.checklist_file = FileField("Species checklist", "Checklist JSON or species CSV (*.json *.csv)")
        self.checklist_source = QLineEdit("Researcher-supplied")
        f.addRow("Protocol", self.protocol_file)
        f.addRow("Checklist", self.checklist_file)
        f.addRow("Checklist source (CSV)", self.checklist_source)
        return box

    def _design_changed(self) -> None:
        kind = self.design.currentData()
        self.n_plots.setEnabled(kind != "systematic_grid")
        self.allocation.setEnabled(kind == "stratified_random")
        self.spacing.setEnabled(kind == "systematic_grid")
        self.min_distance.setEnabled(kind != "systematic_grid")

    def _strata_fields(self, path: str) -> None:
        self.strata_id.clear()
        self.strata_name.clear()
        if not path:
            return
        try:
            columns = [c for c in read_layer(path).columns if c != "geometry"]
        except Exception as exc:
            QMessageBox.warning(self, "Strata layer", str(exc))
            return
        self.strata_id.addItems(columns)
        self.strata_name.addItem("(same as ID)", None)
        for c in columns:
            self.strata_name.addItem(c, c)

    def add_exclusion(self, path: str | None = None, reason: str | None = None) -> None:
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Exclusion zone layer", "", LAYER_FILTER)
            if not path:
                return
        if reason is None:
            reason, ok = QInputDialog.getText(self, "Exclusion zone", "Why is this area excluded?")
            if not ok or not reason.strip():
                return
        row = self.exclusions.rowCount()
        self.exclusions.insertRow(row)
        self.exclusions.setItem(row, 0, QTableWidgetItem(path))
        self.exclusions.setItem(row, 1, QTableWidgetItem(reason.strip()))

    # ----- plan <-> form ----------------------------------------------------------------------
    def plan_config(self) -> dict:
        objectives = [
            self.objectives.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.objectives.count())
            if self.objectives.item(i).checkState() == Qt.CheckState.Checked
        ]
        missing = [
            label
            for label, ok in (
                ("project name", self.name.text().strip()),
                ("project code", len(self.code.text()) >= 2),
                ("at least one objective", objectives),
                ("study area", self.area_file.path()),
                ("protocol", self.protocol_file.path()),
                ("checklist", self.checklist_file.path()),
            )
            if not ok
        ]
        if missing:
            raise ValueError("Please set: " + ", ".join(missing))
        kind = self.design.currentData()
        design: dict = {"type": kind, "seed": self.seed.value(), "reserves_per_stratum": self.reserves.value()}
        if kind == "systematic_grid":
            design["grid_spacing_m"] = self.spacing.value()
        else:
            design["n_plots"] = self.n_plots.value()
            design["min_distance_m"] = self.min_distance.value()
        if kind == "stratified_random":
            design["allocation"] = self.allocation.currentData()
        cfg: dict = {
            "name": self.name.text().strip(),
            "code": self.code.text(),
            "project_version": self.version.text().strip() or "1.0.0",
            "objectives": objectives,
            "study_area": {
                "file": str(self.area_file.path()),
                "name": self.area_name.text().strip() or None,
                "source": self.area_source.text().strip() or None,
                "licence": self.area_licence.text().strip() or None,
            },
            "exclusions": [
                {"file": self.exclusions.item(r, 0).text(), "reason": self.exclusions.item(r, 1).text()}
                for r in range(self.exclusions.rowCount())
            ],
            "design": design,
            "protocol": str(self.protocol_file.path()),
        }
        if self.strata_file.path():
            cfg["strata"] = {
                "file": str(self.strata_file.path()),
                "id_field": self.strata_id.currentText(),
                "name_field": self.strata_name.currentData(),
            }
        checklist = self.checklist_file.path()
        if checklist.suffix.lower() == ".csv":
            source = self.checklist_source.text().strip() or "Researcher-supplied"
            cfg["checklist"] = {
                "csv": str(checklist),
                "name": f"{cfg['name']} checklist",
                "version": "1.0.0",
                "provenance": {"source": source},
                "backbone": {"source": source},
            }
        else:
            cfg["checklist"] = str(checklist)
        return cfg

    def load_config(self, cfg: dict, base: Path) -> None:
        def p(v):
            return str((base / v).resolve()) if v else ""

        self.name.setText(cfg.get("name", ""))
        self.code.setText(cfg.get("code", ""))
        self.version.setText(cfg.get("project_version", "1.0.0"))
        wanted = set(cfg.get("objectives", []))
        for i in range(self.objectives.count()):
            item = self.objectives.item(i)
            checked = item.data(Qt.ItemDataRole.UserRole) in wanted
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        sa = cfg.get("study_area", {})
        self.area_file.set_path(p(sa.get("file")))
        self.area_name.setText(sa.get("name") or "")
        self.area_source.setText(sa.get("source") or "")
        self.area_licence.setText(sa.get("licence") or "")
        strata = cfg.get("strata") or {}
        self.strata_file.set_path(p(strata.get("file")))
        if strata.get("id_field"):
            self.strata_id.setCurrentText(strata["id_field"])
        if strata.get("name_field"):
            self.strata_name.setCurrentIndex(max(0, self.strata_name.findData(strata["name_field"])))
        self.exclusions.setRowCount(0)
        for z in cfg.get("exclusions", []):
            self.add_exclusion(p(z["file"]), z["reason"])
        d = cfg.get("design", {})
        self.design.setCurrentIndex(max(0, self.design.findData(d.get("type"))))
        self.n_plots.setValue(d.get("n_plots") or self.n_plots.value())
        if d.get("allocation"):
            self.allocation.setCurrentIndex(max(0, self.allocation.findData(d["allocation"])))
        self.spacing.setValue(d.get("grid_spacing_m") or self.spacing.value())
        self.min_distance.setValue(d.get("min_distance_m") or 0)
        self.reserves.setValue(d.get("reserves_per_stratum") or 0)
        if d.get("seed") is not None:
            self.seed.setValue(d["seed"])
        self.protocol_file.set_path(p(cfg.get("protocol")))
        checklist = cfg.get("checklist")
        if isinstance(checklist, dict):
            self.checklist_file.set_path(p(checklist.get("csv")))
            self.checklist_source.setText(checklist.get("provenance", {}).get("source", ""))
        else:
            self.checklist_file.set_path(p(checklist))

    def open_plan(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open plan", "", "Plan (*.json)")
        if path:
            self.load_config(json.loads(Path(path).read_text(encoding="utf-8")), Path(path).parent)

    def save_plan(self) -> None:
        try:
            cfg = self.plan_config()
        except ValueError as exc:
            QMessageBox.information(self, "Save plan", str(exc))
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save plan", "plan.json", "Plan (*.json)")
        if path:
            Path(path).write_text(json.dumps(cfg, indent=2), encoding="utf-8")
            self.statusBar().showMessage(f"Plan saved to {path}")

    # ----- actions ----------------------------------------------------------------------------
    def generate(self) -> bool:
        self.export_btn.setEnabled(False)
        self.publish_btn.setEnabled(False)
        try:
            cfg = self.plan_config()
            self.bundle = build(Plan.from_dict(cfg, Path.cwd()))
        except Exception as exc:
            self.bundle = None
            self.readiness_list.clear()
            self._add_line("error", str(exc))
            self.statusBar().showMessage("Could not generate plots.")
            return False
        self.readiness = check(self.bundle)
        self._show_readiness(self.readiness)
        self._draw(self.bundle)
        ready = self.readiness.ready
        self.export_btn.setEnabled(ready)
        self.publish_btn.setEnabled(ready)
        n = sum(1 for p in self.bundle.project["plots"] if p["status"] == "planned")
        self.statusBar().showMessage(f"{n} planned plots. " + ("Ready to export." if ready else "Fix the errors listed."))
        return ready

    def export(self, out_dir: str | None = None) -> Path | None:
        if not (self.bundle and self.readiness and self.readiness.ready):
            return None
        if not out_dir:
            out_dir = QFileDialog.getExistingDirectory(self, "Export project package to")
            if not out_dir:
                return None
        out = write_package(self.bundle, self.readiness, out_dir)
        self.statusBar().showMessage(f"Project package written to {out}")
        return out

    def publish(self) -> None:
        out = self.export()
        if out is None:
            return
        server, ok = QInputDialog.getText(self, "Publish", "Server address", text="http://localhost:8000")
        if not ok:
            return
        email, ok = QInputDialog.getText(self, "Publish", "Email")
        if not ok:
            return
        password, ok = QInputDialog.getText(self, "Publish", "Password", QLineEdit.EchoMode.Password)
        if not ok:
            return
        try:
            result = publish_package(out, server, email, password)
        except (PublishError, OSError) as exc:
            QMessageBox.warning(self, "Publish", str(exc))
            return
        QMessageBox.information(self, "Publish", f"Published version {result['version']} with {result['plots_added']} new plots.")

    def _add_line(self, level: str, message: str) -> None:
        icons = {
            "error": QStyle.StandardPixmap.SP_MessageBoxCritical,
            "warning": QStyle.StandardPixmap.SP_MessageBoxWarning,
            "info": QStyle.StandardPixmap.SP_MessageBoxInformation,
        }
        item = QListWidgetItem(QIcon(self.style().standardIcon(icons[level])), message)
        if level == "error":
            item.setForeground(QColor("#8b0000"))
        self.readiness_list.addItem(item)

    def _show_readiness(self, r: Readiness) -> None:
        self.readiness_list.clear()
        order = {"error": 0, "warning": 1, "info": 2}
        for level, message in sorted(r.items, key=lambda i: order[i[0]]):
            self._add_line(level, message)
        for note in self.bundle.design_notes if self.bundle else []:
            self._add_line("info", note)

    def _draw(self, bundle: Bundle) -> None:
        proj = Projector(CRS.from_user_input(bundle.metric_epsg))
        project = bundle.project
        area = proj.to_metric(shape(project["study_area"]["geometry"]))
        strata = {s["stratum_id"]: proj.to_metric(shape(s["geometry"])) for s in project.get("strata", [])}
        zones = [proj.to_metric(shape(z["geometry"])) for z in project.get("exclusion_zones", [])]
        self.map.show_plan(area, strata, zones, [(p.x, p.y, p.status) for p in bundle.points_metric])


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    window = PlannerWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
