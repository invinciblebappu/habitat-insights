"""Validation of HABITAT Insights contract files.

Two levels:
1. JSON Schema validation against contracts/schemas.
2. Cross-file rules a schema cannot express: file hashes, record hashes,
   values against protocol fields, taxa against the checklist, events,
   revisions and unique plot codes.

The same code runs in the command-line validator, in CI, and on the server
when a project is published or records are uploaded.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from functools import cache, lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from .canonical import file_hash, record_hash

BASE_URI = "https://habitat-insights.org/schemas/"


def schema_dir() -> Path:
    env = os.environ.get("HABITAT_SCHEMA_DIR")
    return Path(env) if env else Path(__file__).resolve().parents[2] / "contracts" / "schemas"


@lru_cache(maxsize=1)
def _registry() -> Registry:
    resources = []
    for path in sorted(schema_dir().glob("*.schema.json")):
        schema = json.loads(path.read_text(encoding="utf-8"))
        resources.append((schema["$id"], Resource.from_contents(schema)))
    if not resources:
        raise RuntimeError(f"no schemas found in {schema_dir()}")
    return Registry().with_resources(resources)


@cache
def validator_for(name: str) -> Draft202012Validator:
    registry = _registry()
    schema = registry.contents(BASE_URI + name)
    return Draft202012Validator(schema, registry=registry, format_checker=FormatChecker())


def schema_errors(name: str, doc: Any) -> list[str]:
    errors = sorted(validator_for(name).iter_errors(doc), key=lambda e: list(e.absolute_path))
    return [("/" + "/".join(str(p) for p in err.absolute_path)) + " " + err.message for err in errors]


@dataclass
class Report:
    problems: list[str] = field(default_factory=list)

    def add(self, where: str, message: str) -> None:
        self.problems.append(f"{where}: {message}")

    def extend(self, where: str, messages: list[str]) -> None:
        for m in messages:
            self.add(where, m)

    def schema(self, where: str, name: str, doc: Any) -> bool:
        errs = schema_errors(name, doc)
        self.extend(where, errs)
        return not errs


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


def check_bundle(
    project: dict,
    protocol: dict | None,
    checklist: dict | None,
    protocol_bytes: bytes | None = None,
    checklist_bytes: bytes | None = None,
) -> list[str]:
    """Validate a project with its protocol and checklist. Returns problems; empty = valid."""
    report = Report()
    if not report.schema("project", "project.schema.json", project):
        return report.problems
    for key, doc, raw, schema, id_key, ver_key in (
        ("protocol_ref", protocol, protocol_bytes, "protocol.schema.json", "protocol_id", "protocol_version"),
        ("checklist_ref", checklist, checklist_bytes, "checklist.schema.json", "checklist_id", "checklist_version"),
    ):
        ref = project[key]
        if doc is None:
            report.add("project", f"{key} file '{ref['file']}' not found")
            continue
        if raw is not None and file_hash(raw) != ref["hash"]:
            report.add("project", f"{key} hash does not match '{ref['file']}'")
        if report.schema(key.removesuffix("_ref"), schema, doc):
            if doc[id_key] != ref["id"] or doc[ver_key] != ref["version"]:
                report.add("project", f"{key} id or version does not match '{ref['file']}'")

    codes = [p["plot_code"] for p in project["plots"]]
    for code in sorted({c for c in codes if codes.count(c) > 1}):
        report.add("project", f"plot_code '{code}' is used more than once")
    ids = [p["plot_id"] for p in project["plots"]]
    for pid in sorted({i for i in ids if ids.count(i) > 1}):
        report.add("project", f"plot_id '{pid}' is used more than once")
    stratum_ids = {s["stratum_id"] for s in project.get("strata", [])}
    for plot in project["plots"]:
        if plot.get("stratum_id") and plot["stratum_id"] not in stratum_ids:
            report.add("project", f"plot {plot['plot_code']} names unknown stratum '{plot['stratum_id']}'")
    if protocol is not None and not schema_errors("protocol.schema.json", protocol):
        field_ids = [f["field_id"] for f in protocol["fields"]]
        for fid in sorted({f for f in field_ids if field_ids.count(f) > 1}):
            report.add("protocol", f"field_id '{fid}' is defined more than once")
    if checklist is not None and not schema_errors("checklist.schema.json", checklist):
        tids = [t["taxon_id"] for t in checklist["taxa"]]
        for tid in sorted({t for t in tids if tids.count(t) > 1}):
            report.add("checklist", f"taxon_id '{tid}' is defined more than once")
    return report.problems


class RecordChecker:
    """Checks field records one at a time, in upload order, against a valid project bundle.

    State (seen records, events, species per quadrat) can be pre-loaded so the
    server can check a new batch against what it already holds.
    """

    def __init__(self, project: dict, protocol: dict, checklist: dict) -> None:
        self.project = project
        self.protocol = protocol
        self.fields = {f["field_id"]: f for f in protocol["fields"]}
        self.subunits = {s["subunit_id"] for s in protocol["sampling_unit"]["subunits"]}
        self.taxa = {t["taxon_id"] for t in checklist["taxa"]}
        self.plot_ids = {p["plot_id"] for p in project["plots"]}
        self.required_unknown_photos = set(protocol.get("unknown_plant_photos", []))
        self.seen: set[str] = set()
        self.events: set[str] = set()
        self.species_keys: set[tuple[str, str, str]] = set()

    def remember(self, rec: dict) -> None:
        self.seen.add(rec["record_id"])
        if rec["record_type"] == "survey_event":
            self.events.add(rec["event_id"])
        elif rec["record_type"] == "species_observation":
            self.species_keys.add(self._species_key(rec))

    @staticmethod
    def _species_key(rec: dict) -> tuple[str, str, str]:
        taxon = rec["taxon"]
        return (rec["event_id"], rec["subunit_id"], taxon.get("checklist_taxon_id") or taxon.get("morphospecies"))

    def _values(self, values: dict, level: str) -> list[str]:
        out = []
        level_fields = {fid: f for fid, f in self.fields.items() if f["level"] == level}
        for fid, value in values.items():
            if fid not in level_fields:
                out.append(f"value '{fid}' is not a {level}-level field in the protocol")
                continue
            problem = check_value(level_fields[fid], value)
            if problem:
                out.append(f"'{fid}' {problem}")
        for fid, fdef in level_fields.items():
            if fdef["required"] and values.get(fid) is None:
                out.append(f"required field '{fid}' is missing")
        return out

    def check(self, rec: Any) -> list[str]:
        """Return problems for one record and, if it is valid, remember it."""
        errs = schema_errors("observation.schema.json", rec)
        if errs:
            return errs
        out: list[str] = []
        if record_hash(rec) != rec["hash"]:
            out.append("hash does not match record content (record was altered)")
        if rec["record_id"] in self.seen:
            out.append(f"record_id {rec['record_id']} appears twice")
        if rec["project_id"] != self.project["project_id"]:
            out.append("project_id does not match the project")
        if rec["protocol_version"] != self.protocol["protocol_version"]:
            out.append(f"recorded with protocol {rec['protocol_version']}, project uses {self.protocol['protocol_version']}")

        kind = rec["record_type"]
        if kind == "survey_event":
            if rec["event_id"] != rec["record_id"]:
                out.append("event_id must equal record_id on a survey_event")
            if rec["plot_id"] not in self.plot_ids:
                out.append(f"plot_id {rec['plot_id']} is not in the project")
            out += self._values(rec["values"], "event")
        elif kind == "species_observation":
            if rec["event_id"] not in self.events:
                out.append(f"event {rec['event_id']} has not been recorded before this observation")
            if rec["subunit_id"] not in self.subunits:
                out.append(f"subunit '{rec['subunit_id']}' is not in the protocol")
            taxon = rec["taxon"]
            if "checklist_taxon_id" in taxon and taxon["checklist_taxon_id"] not in self.taxa:
                out.append(f"taxon '{taxon['checklist_taxon_id']}' is not in the checklist")
            if "morphospecies" in taxon:
                roles = {p["role"] for p in rec.get("photos", [])}
                missing = self.required_unknown_photos - roles
                if missing:
                    out.append(f"unknown plant {taxon['morphospecies']} is missing photos: {sorted(missing)}")
            key = self._species_key(rec)
            if key in self.species_keys:
                out.append(f"{key[2]} is recorded twice in the same quadrat")
            out += self._values(rec["values"], "species")
        elif kind == "revision":
            if rec["revises"] not in self.seen:
                out.append(f"revises unknown or later record {rec['revises']}")
        if not out:
            self.remember(rec)
        return out


def validate(project_path: Path, records_path: Path | None) -> Report:
    report = Report()
    project_raw = project_path.read_bytes()
    project = json.loads(project_raw)
    if not report.schema(project_path.name, "project.schema.json", project):
        return report
    docs: dict[str, tuple[Any, bytes | None]] = {}
    for key in ("protocol_ref", "checklist_ref"):
        path = project_path.parent / project[key]["file"]
        if path.exists():
            raw = path.read_bytes()
            docs[key] = (json.loads(raw), raw)
        else:
            docs[key] = (None, None)
    protocol, protocol_raw = docs["protocol_ref"]
    checklist, checklist_raw = docs["checklist_ref"]
    report.problems += check_bundle(project, protocol, checklist, protocol_raw, checklist_raw)
    if records_path is None or report.problems:
        return report

    checker = RecordChecker(project, protocol, checklist)
    for line_no, line in enumerate(records_path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        where = f"{records_path.name}:{line_no}"
        try:
            rec = json.loads(line)
        except json.JSONDecodeError as exc:
            report.add(where, f"not valid JSON ({exc.msg})")
            continue
        report.extend(where, checker.check(rec))
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a HABITAT Insights project and its field records.")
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
