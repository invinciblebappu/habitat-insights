# HABITAT Insights

An integrated platform for ecological field research: plan a vegetation survey, collect it offline on Android, and analyse it reproducibly in R.

> Status: **pilot (v1) in design.** v1 covers quadrat vegetation surveys only. See the v1 spec for scope.

## Components

| Folder | Component | Stack | Status |
| --- | --- | --- | --- |
| `contracts/` | Shared data contracts (JSON Schema 2020-12) | JSON Schema | v1.0.0 drafted |
| `tools/` | `habitat-contracts` package: validator, canonical hashing, revisions, example generator | Python | Working, 16 tests |
| `server/` | Sync, verification, export and audit server (runs on one laptop for the pilot) | FastAPI, PostgreSQL + PostGIS, MinIO | Pilot ready, 28 tests |
| `planner/` | Planning Engine (Windows) | Python, PySide6, GeoPandas, Shapely, PyProj | Working, 17 tests |
| `field-android/` | Field Survey Engine (Android) | Kotlin, Jetpack Compose, Room, MapLibre | Not started |
| `analysis/` | Data Management and Analysis Engine (Windows) | Python, PySide6 | Not started |
| `habitatR/` | All statistics (diversity, IVI, iNEXT, vegan) | R, renv, testthat, Quarto | Not started |
| `docs/adr/` | Architecture decision records | Markdown | 4 records |

## Data flow

1. **Planner** builds a project (study area, strata, plots, protocol, checklist) and publishes it to the server.
2. **Field app** downloads the project package, records survey events and species observations offline, and syncs immutable, hashed records.
3. **Server** verifies every record. Official exports exist only for verified data.
4. **Analysis app** pulls verified data into RAW, curates it with revisions, freezes an ANALYTICAL snapshot, and runs `habitatR`.

## Data integrity rules

- Field records are append-only. Each carries `hash` = SHA-256 of its RFC 8785 canonical JSON (see `tools/habitat_contracts/canonical.py`).
- Corrections are separate `revision` records that point at what they revise.
- Every external fact (names, images, layers) carries provenance: source, retrieval date, licence, attribution, redistribution terms.
- Taxonomy, occurrences and vernacular names are never generated.
- All statistics run in R. An analysis refuses to run when its inputs or assumptions are missing.

## Working with the contracts

```bash
python -m pip install -e "./tools[test]"
habitat-make-examples                  # regenerate contracts/examples
habitat-validate contracts/examples/project.example.json \
    --records contracts/examples/records.example.jsonl
python -m pytest tools/tests
```

The server has its own guide: [server/README.md](server/README.md).

Schema changes follow semantic versioning: a breaking change bumps the major version, and every record states the `schema_version`, `project_version` and `protocol_version` it was written against.

## Licence

To be decided (see `docs/adr/0004-licence.md`).
