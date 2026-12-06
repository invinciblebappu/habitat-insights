"""Smoke test of the desktop window, run headless."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from conftest import plan_config
from habitat_planner.gui.app import PlannerWindow
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_window_loads_a_plan_generates_and_exports(qapp, layers, tmp_path: Path) -> None:
    cfg_path = plan_config(layers)
    window = PlannerWindow()
    window.load_config(json.loads(cfg_path.read_text()), cfg_path.parent)
    assert window.strata_id.currentText() == "code"
    assert window.exclusions.rowCount() == 1

    assert window.generate(), [window.readiness_list.item(i).text() for i in range(window.readiness_list.count())]
    assert window.map.point_count == 20
    assert window.export_btn.isEnabled()
    out = window.export(str(tmp_path / "pkg"))
    project = json.loads((out / "project.json").read_text())
    assert len(project["plots"]) == 20
    # The form round-trips: what the window would save rebuilds the same design.
    cfg = window.plan_config()
    assert cfg["design"] == {
        "type": "stratified_random",
        "seed": 7,
        "reserves_per_stratum": 0,
        "n_plots": 20,
        "min_distance_m": 40.0,
        "allocation": "proportional_to_area",
    }


def test_missing_inputs_are_listed(qapp) -> None:
    window = PlannerWindow()
    assert not window.generate()
    message = window.readiness_list.item(0).text()
    assert "project name" in message and "study area" in message and "protocol" in message
