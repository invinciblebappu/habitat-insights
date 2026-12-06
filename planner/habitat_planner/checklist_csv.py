"""Build a species checklist from a researcher's CSV. Names are taken exactly as given and are
never filled in or corrected automatically; every taxon carries the source the researcher states."""

from __future__ import annotations

import csv
from pathlib import Path

from .ids import uuid7

REQUIRED = ("scientific_name", "family", "groups")
RANKS = {"species", "subspecies", "variety", "form", "genus", "family"}


class ChecklistError(ValueError):
    pass


def _split(value: str | None) -> list[str]:
    return [v.strip() for v in (value or "").split(";") if v.strip()]


def checklist_from_csv(
    path: str | Path,
    name: str,
    version: str,
    provenance: dict,
    backbone: dict,
    region: str | None = None,
    checklist_id: str | None = None,
) -> dict:
    """Columns: scientific_name, family, groups (';'-separated), and optionally authority, rank,
    powo_id, gbif_taxon_key, synonyms (';'-separated)."""
    path = Path(path)
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        header = [h.strip() for h in reader.fieldnames or []]
        missing = [c for c in REQUIRED if c not in header]
        if missing:
            raise ChecklistError(f"{path.name}: missing column(s) {missing}; found {header}")
        problems: list[str] = []
        taxa: list[dict] = []
        seen: set[str] = set()
        for line, row in enumerate(reader, start=2):
            row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
            sci = " ".join(row["scientific_name"].split())
            if not sci:
                problems.append(f"line {line}: scientific_name is empty")
                continue
            if sci.lower() in seen:
                problems.append(f"line {line}: '{sci}' is listed twice")
                continue
            seen.add(sci.lower())
            if not row["family"]:
                problems.append(f"line {line}: family is empty for '{sci}'")
            groups = [g.lower() for g in _split(row["groups"])]
            if not groups:
                problems.append(f"line {line}: groups is empty for '{sci}'")
            rank = (row.get("rank") or "species").lower()
            if rank not in RANKS:
                problems.append(f"line {line}: rank '{rank}' is not one of {sorted(RANKS)}")
            taxon: dict = {
                "taxon_id": f"t-{len(taxa) + 1:04d}",
                "scientific_name": sci,
                "rank": rank,
                "family": row["family"],
                "genus": sci.split()[0],
                "groups": groups,
                "provenance": provenance,
            }
            if row.get("authority"):
                taxon["authority"] = row["authority"]
            if row.get("powo_id"):
                taxon["powo_id"] = row["powo_id"]
            if row.get("gbif_taxon_key"):
                try:
                    taxon["gbif_taxon_key"] = int(row["gbif_taxon_key"])
                except ValueError:
                    problems.append(f"line {line}: gbif_taxon_key '{row['gbif_taxon_key']}' is not a whole number")
            if row.get("synonyms"):
                taxon["synonyms"] = [{"name": s} for s in _split(row["synonyms"])]
            taxa.append(taxon)
    if problems:
        raise ChecklistError("; ".join(problems))
    if not taxa:
        raise ChecklistError(f"{path.name}: no species rows")
    out = {
        "schema_version": "1.0.0",
        "checklist_id": checklist_id or uuid7(),
        "checklist_version": version,
        "name": name,
        "taxonomic_backbone": backbone,
        "taxa": taxa,
    }
    if region:
        out["region"] = region
    return out
