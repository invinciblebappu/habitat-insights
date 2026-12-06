"""Validate HABITAT Insights contract files.

Usage:
    python tools/validate.py contracts/examples/project.example.json

Checks the project, the protocol and checklist it references, and, if a
records file is given with --records, every field record. Two levels:
1. JSON Schema validation against contracts/schemas.
2. Cross-file rules a schema cannot express: file hashes, record hashes,
   values against protocol fields, taxa against the checklist, events,
   revisions and unique plot codes.
Exit code 0 = valid, 1 = problems found.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from canonical import file_hash, record_hash

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "contracts" / "schemas"
BASE_URI = "https://habitat-insights.org/schemas/"


def _registry() -> Registry:
    resources = []
    for path in SCHEMA_DIR.glob("*.schema.json"):
        schema = json.loads(path.read_text(encoding="utf-8"))
        resources.append((schema["$id"], Resource.from_contents(schema)))
    return Registry().with_resources(resources)


REGISTRY = _registry()


def validator_for(name: str) -> Draft202012Validator:
    schema = REGISTRY.contents(BASE_URI + name)
    return Draft202012Validator(schema, registry=REGISTRY, format_checker=FormatChecker())


@dataclass
class Report:
    problems: list[str] = field(default_factory=list)

    def add(self, where: str, message: str) -> None:
        self.problems.append(f"{where}: {message}")

    def schema(self, where: str, name: str, doc: Any) -> bool:
        errors = sorted(validator_for(name).iter_errors(doc), key=lambda e: list(e.absolute_path))
        for err in errors:
            path = "/" + "/".join(str(p) for p in err.absolute_path)
            self.add(where, f"{path} {err.message}")
        return not errors


def check_value(fdef: dict[str, Any], value: Any) -> str | None:
    kind = fdef["type"]
    if value is None:
        return None
    if kind in ("number", "integer"):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return "must be a number"
        if kind == "integer" and not float(value).is_integer():
            return "must be a whole number"
        if "min" in fdef and value < fdef["min"]:
            return f"below minimum {fdef['min']}"
        if "max" in fdef and value > fdef["max"]:
            return f"above maximum {fdef['max']}"
    elif kind == "choice":
        allowed = {c["value"] for c in fdef["choices"]}
        if value not in allowed:
            return f"'{value}' is not one of {sorted(allowed)}"
    elif kind == "multi_choice":
        allowed = {c["value"] for c in fdef["choices"]}
        if not isinstance(value, list) or not set(value) <= allowed:
            return f"must be a list drawn from {sorted(allowed)}"
    elif kind == "boolean" and not isinstance(value, bool):
        return "must be true or false"
    elif kind in ("text", "date") and not isinstance(value, str):
        return "must be text"
    return None


def check_values(report: Report, where: str, values: dict[str, Any], fields: dict[str, dict], level: str) -> None:
    level_fields = {fid: f for fid, f in fields.items() if f["level"] == level}
    for fid, value in values.items():
        if fid not in level_fields:
            report.add(where, f"value '{fid}' is not a {level}-level field in the protocol")
            continue
        problem = check_value(level_fields[fid], value)
        if problem:
            report.add(where, f"'{fid}' {problem}")
    for fid, fdef in level_fields.items():
        if fdef["required"] and values.get(fid) is None:
            report.add(where, f"required field '{fid}' is missing")


def validate(project_path: Path, records_path: Path | None) -> Report:
    report = Report()
    project_raw = project_path.read_bytes()
    project = json.loads(project_raw)
    if not report.schema(project_path.name, "project.schema.json", project):
        return report

    loaded: dict[str, Any] = {}
    for key, schema in (("protocol_ref", "protocol.schema.json"), ("checklist_ref", "checklist.schema.json")):
        ref = project[key]
        path = project_path.parent / ref["file"]
        if not path.exists():
            report.add(project_path.name, f"{key} file '{ref['file']}' not found")
            continue
        raw = path.read_bytes()
        if file_hash(raw) != ref["hash"]:
            report.add(project_path.name, f"{key} hash does not match '{ref['file']}'")
        doc = json.loads(raw)
        if report.schema(path.name, schema, doc):
            id_key = "protocol_id" if key == "protocol_ref" else "checklist_id"
            ver_key = "protocol_version" if key == "protocol_ref" else "checklist_version"
            if doc[id_key] != ref["id"] or doc[ver_key] != ref["version"]:
                report.add(project_path.name, f"{key} id or version does not match '{ref['file']}'")
            loaded[key] = doc

    codes = [p["plot_code"] for p in project["plots"]]
    for code in {c for c in codes if codes.count(c) > 1}:
        report.add(project_path.name, f"plot_code '{code}' is used more than once")
    plot_ids = {p["plot_id"] for p in project["plots"]}
    stratum_ids = {s["stratum_id"] for s in project.get("strata", [])}
    for plot in project["plots"]:
        if plot.get("stratum_id") and plot["stratum_id"] not in stratum_ids:
            report.add(project_path.name, f"plot {plot['plot_code']} names unknown stratum '{plot['stratum_id']}'")

    protocol = loaded.get("protocol_ref")
    if protocol:
        field_ids = [f["field_id"] for f in protocol["fields"]]
        for fid in {f for f in field_ids if field_ids.count(f) > 1}:
            report.add("protocol", f"field_id '{fid}' is defined more than once")

    if records_path is None or not protocol or "checklist_ref" not in loaded:
        return report

    fields = {f["field_id"]: f for f in protocol["fields"]}
    subunits = {s["subunit_id"] for s in protocol["sampling_unit"]["subunits"]}
    taxa = {t["taxon_id"] for t in loaded["checklist_ref"]["taxa"]}
    seen: dict[str, dict] = {}
    events: set[str] = set()
    species_in_event: set[tuple[str, str, str]] = set()

    for line_no, line in enumerate(records_path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        where = f"{records_path.name}:{line_no}"
        try:
            rec = json.loads(line)
        except json.JSONDecodeError as exc:
            report.add(where, f"not valid JSON ({exc.msg})")
            continue
        if not report.schema(where, "observation.schema.json", rec):
            continue
        if record_hash(rec) != rec["hash"]:
            report.add(where, "hash does not match record content (record was altered)")
        if rec["record_id"] in seen:
            report.add(where, f"record_id {rec['record_id']} appears twice")
        if rec["project_id"] != project["project_id"]:
            report.add(where, "project_id does not match the project")
        if rec["protocol_version"] != protocol["protocol_version"]:
            report.add(where, f"recorded with protocol {rec['protocol_version']}, project uses {protocol['protocol_version']}")

        kind = rec["record_type"]
        if kind == "survey_event":
            if rec["event_id"] != rec["record_id"]:
                report.add(where, "event_id must equal record_id on a survey_event")
            if rec["plot_id"] not in plot_ids:
                report.add(where, f"plot_id {rec['plot_id']} is not in the project")
            check_values(report, where, rec["values"], fields, "event")
            events.add(rec["event_id"])
        elif kind == "species_observation":
            if rec["event_id"] not in events:
                report.add(where, f"event {rec['event_id']} has not been recorded before this observation")
            if rec["subunit_id"] not in subunits:
                report.add(where, f"subunit '{rec['subunit_id']}' is not in the protocol")
            taxon = rec["taxon"]
            name = taxon.get("checklist_taxon_id") or taxon.get("morphospecies")
            if "checklist_taxon_id" in taxon and taxon["checklist_taxon_id"] not in taxa:
                report.add(where, f"taxon '{taxon['checklist_taxon_id']}' is not in the checklist")
            if "morphospecies" in taxon:
                roles = {p["role"] for p in rec.get("photos", [])}
                missing = set(protocol.get("unknown_plant_photos", [])) - roles
                if missing:
                    report.add(where, f"unknown plant {name} is missing photos: {sorted(missing)}")
            key = (rec["event_id"], rec["subunit_id"], name)
            if key in species_in_event:
                report.add(where, f"{name} is recorded twice in the same quadrat")
            species_in_event.add(key)
            check_values(report, where, rec["values"], fields, "species")
        elif kind == "revision":
            if rec["revises"] not in seen:
                report.add(where, f"revises unknown or later record {rec['revises']}")
        seen[rec["record_id"]] = rec
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("project", type=Path)
    parser.add_argument("--records", type=Path)
    args = parser.parse_args(argv)
    report = validate(args.project, args.records)
    if report.problems:
        for problem in report.problems:
            print(problem)
        print(f"\n{len(report.problems)} problem(s) found.")
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
