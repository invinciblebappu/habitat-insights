# HABITAT Insights Planner

Plans a quadrat vegetation survey and produces the project package the Field app and server use.

![Planner window](../docs/planner-screenshot.png)

## What it does

1. **Reads your layers** (GeoPackage, GeoJSON, Shapefile, KML, FlatGeobuf): a study area, an optional
   strata layer, and any exclusion zones (water, roads, private land), each with a stated reason.
   Layers must have a coordinate reference system; everything is stored in WGS 84 and sampled in the
   local UTM zone so distances are in metres.
2. **Generates plots** reproducibly from a random seed:
   - *Systematic grid*: square grid with a random start at the spacing you choose.
   - *Simple random*: uniform random points with an optional minimum distance between plots.
   - *Stratified random*: allocation equal per stratum, proportional to area (largest-remainder
     rounding, at least one per stratum) or custom, with an optional minimum distance.
   - *Reserve plots* per stratum, coded `R001…`, for use when a planned plot is inaccessible.
   Plots are given permanent codes such as `GRS-S1-Q014` and time-ordered UUIDs.
3. **Runs readiness checks** and blocks export while any error remains: contract validation of the
   project, protocol and checklist; plots inside the study area and outside exclusion zones; the
   minimum distance; strata with fewer than 5 plots (too few for stratum-level richness estimates);
   protocol QC rules; checklist taxa without POWO identifiers; protocol groups with no checklist taxa.
4. **Writes a project package**: `project.json`, `protocol.json`, `checklist.json`, plus
   `plots.geojson` (open in QGIS), `plots.gpx` (load on a handheld GPS) and `readiness.txt`.
5. **Publishes** the package to the pilot server.

Species checklists can be a contract JSON file or a CSV with columns `scientific_name`, `family`,
`groups` (`;`-separated) and optionally `authority`, `rank`, `powo_id`, `gbif_taxon_key`, `synonyms`.
Names are used exactly as given; the Planner never fills in or corrects taxonomy.

## Windows app (no Python needed)

Every push builds a Windows version on GitHub: open the latest **planner** run under the repository's
**Actions** tab and download **HABITAT-Planner-Windows** from its Artifacts. Unzip it and double-click
`HABITAT Planner.exe`. The folder includes a demo plan and `READ-ME-FIRST.txt`. The build is made with
PyInstaller from `packaging/habitat-planner.spec`, and CI opens it and builds the demo plan before
uploading it.

## Install and run from source (Windows, macOS, Linux)

```bash
python -m pip install -e "../tools[spatial]" -e ".[gui]"
habitat-planner                      # desktop window
habitat-plan build plan.json --out package/
habitat-plan publish package/ --server http://192.168.1.20:8000 --email you@example.org
```

A plan saved from the window is the same JSON the command line reads, so any plan can be rebuilt
exactly. See `tests/conftest.py` for a complete example plan.

## Not yet

Spatially balanced and terrain-based designs, Earth Engine and raster layers, route optimisation,
a protocol editor, POWO lookups, printable field manuals, and a signed Windows installer.
