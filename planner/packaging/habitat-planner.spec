# PyInstaller build for the HABITAT Planner desktop app.
# From the repository root:  pyinstaller --noconfirm planner/packaging/habitat-planner.spec
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

REPO = Path(SPECPATH).resolve().parents[1]

datas = [(str(REPO / "contracts" / "schemas"), "contracts/schemas")]
binaries = []
hiddenimports = []
for package in ("pyogrio", "pyproj", "shapely", "geopandas"):
    d, b, h = collect_all(package)
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    [str(REPO / "planner" / "packaging" / "launch.py")],
    pathex=[str(REPO / "planner"), str(REPO / "tools")],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "matplotlib", "IPython", "pytest", "botocore", "boto3", "s3transfer"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="HABITAT Planner",
    console=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="HABITAT Planner")
