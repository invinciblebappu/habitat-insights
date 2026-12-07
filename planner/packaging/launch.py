"""Entry point for the packaged Windows app (PyInstaller).

In a packaged build the contract schemas sit next to the program instead of in the repository, so point
the validator at them before anything imports it.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    bundle = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    os.environ.setdefault("HABITAT_SCHEMA_DIR", str(bundle / "contracts" / "schemas"))


def smoke_test() -> int:
    """Used by CI: open the window off-screen, build the bundled demo plan, and exit."""
    import tempfile

    from habitat_planner.builder import Plan, build
    from habitat_planner.gui.app import PlannerWindow
    from habitat_planner.package import write_package
    from habitat_planner.readiness import check
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication(sys.argv)
    PlannerWindow()
    demo = Path(sys.argv[2])
    bundle = build(Plan.from_config(demo / "plan.json"))
    readiness = check(bundle)
    if not readiness.ready:
        print("demo plan is not ready:", *readiness.lines(), sep="\n  ")
        return 1
    with tempfile.TemporaryDirectory() as out:
        write_package(bundle, readiness, out)
        print("smoke test ok:", sorted(p.name for p in Path(out).iterdir()))
    app.quit()
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--smoke-test":
        sys.exit(smoke_test())
    from habitat_planner.gui.app import main

    sys.exit(main())
