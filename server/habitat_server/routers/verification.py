from __future__ import annotations

import io
import json
import uuid
import zipfile
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from habitat_contracts.canonical import canonicalize, file_hash
from habitat_contracts.revisions import effective_records
from habitat_contracts.validate import RecordChecker

from ..audit import audit
from ..deps import DB, CurrentUser, require
from ..models import AuditEvent, FieldRecord, Photo, Plot, ProjectVersion, Verification
from ..schemas import AuditOut, VerificationOut
from ..storage import get_store
from .records import expected_photos, lock_project

router = APIRouter(prefix="/projects/{project_id}", tags=["verification and export"])

DEFAULT_MAX_DISTANCE_M = 15.0
REPORTED_DISTANCE_TOLERANCE_M = 5.0
EXTENSIONS = {"image/jpeg": "jpg", "image/heic": "heic", "image/png": "png"}


def _problem(severity: str, message: str, record_id: str | None = None) -> dict[str, Any]:
    out = {"severity": severity, "message": message}
    if record_id:
        out["record_id"] = record_id
    return out


def _distance_rules(version: ProjectVersion) -> tuple[float, set[str]]:
    rules = [r for r in version.protocol_json.get("qc_rules", []) if r["kind"] == "distance_from_point"]
    default = version.project_json.get("qc_defaults", {}).get("max_distance_from_plot_m", DEFAULT_MAX_DISTANCE_M)
    threshold = min([r["threshold"] for r in rules if "threshold" in r] or [default])
    return threshold, {r["rule_id"] for r in rules}


def run_verification(db: Session, project_id: uuid.UUID) -> tuple[list[dict], dict, list[FieldRecord]]:
    problems: list[dict] = []
    versions = {v.version: v for v in db.scalars(select(ProjectVersion).where(ProjectVersion.project_id == project_id))}
    rows = db.scalars(select(FieldRecord).where(FieldRecord.project_id == project_id).order_by(FieldRecord.seq)).all()
    if not rows:
        problems.append(_problem("error", "No field records have been received"))

    # 1. Every stored record still passes every contract rule, replayed from scratch in upload order.
    checkers = {k: RecordChecker(v.project_json, v.protocol_json, v.checklist_json) for k, v in versions.items()}
    if checkers:
        first = next(iter(checkers.values()))
        for c in checkers.values():
            c.seen, c.events, c.species_keys = first.seen, first.events, first.species_keys
    for row in rows:
        for message in checkers[row.project_version].check(row.body):
            problems.append(_problem("error", message, str(row.record_id)))

    # 2. Blocking QC flags must be resolved, taking field and curation revisions into account.
    try:
        effective = effective_records(r.body for r in rows)
    except (KeyError, ValueError) as exc:
        problems.append(_problem("error", f"revisions cannot be applied: {exc}"))
        effective = {}
    for rid, rec in effective.items():
        for flag in rec.get("qc_flags", []):
            if flag["severity"] == "block" and flag["status"] == "open":
                problems.append(_problem("error", f"blocking QC flag '{flag['rule_id']}' is still open", rid))

    # 3. Server-side distance check with PostGIS, independent of what the device reported.
    distances = dict(
        db.execute(
            select(FieldRecord.record_id, func.ST_DistanceSphere(FieldRecord.gps, Plot.geom))
            .join(Plot, Plot.id == FieldRecord.plot_id)
            .where(FieldRecord.project_id == project_id, FieldRecord.record_type == "survey_event")
        ).all()
    )
    for row in rows:
        if row.record_type != "survey_event" or row.record_id not in distances:
            continue
        rid = str(row.record_id)
        distance = float(distances[row.record_id])
        threshold, rule_ids = _distance_rules(versions[row.project_version])
        flags = effective.get(rid, row.body).get("qc_flags", [])
        handled = any(f["rule_id"] in rule_ids and f["status"] in ("acknowledged", "resolved") for f in flags)
        if distance > threshold and not handled:
            problems.append(
                _problem(
                    "error",
                    f"event is {distance:.1f} m from its planned plot (limit {threshold:g} m) "
                    "and the distance flag was not acknowledged",
                    rid,
                )
            )
        reported = row.body.get("distance_from_plot_m")
        if reported is not None and abs(reported - distance) > REPORTED_DISTANCE_TOLERANCE_M:
            problems.append(
                _problem("warning", f"device reported {reported:.1f} m from plot, server computed {distance:.1f} m", rid)
            )

    # 4. Every declared photo has arrived intact.
    expected = expected_photos(db, project_id)
    stored = {str(p.photo_id): p for p in db.scalars(select(Photo).where(Photo.project_id == project_id))}
    for pid, digest in sorted(expected.items()):
        photo = stored.get(pid)
        if photo is None:
            problems.append(_problem("error", f"photo {pid} has not been uploaded"))
        elif photo.file_hash != digest:
            problems.append(_problem("error", f"photo {pid} does not match its declared hash"))

    manifest = {
        "project_id": str(project_id),
        "project_versions": sorted({r.project_version for r in rows}),
        "records": [[str(r.record_id), r.hash] for r in rows],
        "photos": [[pid, expected[pid]] for pid in sorted(expected) if pid in stored],
    }
    return problems, manifest, list(rows)


@router.post("/verify", response_model=VerificationOut, status_code=status.HTTP_201_CREATED)
def verify(project_id: uuid.UUID, user: CurrentUser, db: DB) -> Verification:
    """Verify the dataset as it stands now. A verified result freezes a manifest of exactly which
    records and photos were checked; the official export contains exactly those."""
    require(db, user, project_id, "verify")
    lock_project(db, project_id)
    problems, manifest, rows = run_verification(db, project_id)
    ok = not any(p["severity"] == "error" for p in problems)
    v = Verification(
        project_id=project_id,
        status="verified" if ok else "failed",
        record_count=len(rows),
        photo_count=len(manifest["photos"]),
        problems=problems,
        manifest=manifest,
        manifest_hash=file_hash(canonicalize(manifest).encode("utf-8")),
        created_by=user.id,
    )
    db.add(v)
    db.flush()
    audit(
        db,
        "dataset.verified" if ok else "dataset.verification_failed",
        user.id,
        project_id,
        verification_id=v.id,
        records=len(rows),
        errors=sum(p["severity"] == "error" for p in problems),
    )
    db.commit()
    return v


@router.get("/verifications", response_model=list[VerificationOut])
def list_verifications(project_id: uuid.UUID, user: CurrentUser, db: DB) -> list[Verification]:
    require(db, user, project_id, "view")
    return list(
        db.scalars(select(Verification).where(Verification.project_id == project_id).order_by(Verification.created_at.desc()))
    )


def _zip_entry(zf: zipfile.ZipFile, name: str, data: bytes) -> None:
    info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    zf.writestr(info, data)


def build_export(db: Session, v: Verification) -> bytes:
    ids = [uuid.UUID(rid) for rid, _ in v.manifest["records"]]
    rows = {r.record_id: r for r in db.scalars(select(FieldRecord).where(FieldRecord.record_id.in_(ids)))}
    versions = db.scalars(
        select(ProjectVersion).where(
            ProjectVersion.project_id == v.project_id, ProjectVersion.version.in_(v.manifest["project_versions"])
        )
    ).all()
    store = get_store()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        lines = []
        for rid, digest in v.manifest["records"]:
            row = rows[uuid.UUID(rid)]
            if row.hash != digest:
                raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"record {rid} changed since verification")
            lines.append(json.dumps(row.body, ensure_ascii=False, sort_keys=True))
        _zip_entry(zf, "records.jsonl", ("\n".join(lines) + "\n").encode("utf-8"))
        for pv in versions:
            store_pkg = store.get(pv.package_key)
            with zipfile.ZipFile(io.BytesIO(store_pkg)) as pkg:
                for name in sorted(pkg.namelist()):
                    _zip_entry(zf, f"project/{pv.version}/{name}", pkg.read(name))
        for pid, digest in v.manifest["photos"]:
            photo = db.get(Photo, uuid.UUID(pid))
            data = store.get(photo.object_key)
            if file_hash(data) != digest:
                raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"photo {pid} failed its integrity check")
            _zip_entry(zf, f"photos/{pid}.{EXTENSIONS.get(photo.content_type, 'bin')}", data)
        _zip_entry(zf, "manifest.json", json.dumps(v.manifest, indent=2).encode("utf-8"))
        _zip_entry(
            zf,
            "verification.json",
            json.dumps(
                {
                    "verification_id": str(v.id),
                    "status": v.status,
                    "verified_at": v.created_at.isoformat(),
                    "manifest_hash": v.manifest_hash,
                    "record_count": v.record_count,
                    "photo_count": v.photo_count,
                    "warnings": [p for p in v.problems if p["severity"] == "warning"],
                },
                indent=2,
            ).encode("utf-8"),
        )
        _zip_entry(
            zf,
            "README.txt",
            (
                "HABITAT Insights official export\n\n"
                f"Verification {v.id}, manifest {v.manifest_hash}.\n"
                "records.jsonl holds the original, unmodified field records in upload order, including revision records.\n"
                "Apply revisions to originals to obtain current values; never edit records.jsonl.\n"
                "project/<version>/ holds the published project, protocol and checklist used.\n"
            ).encode(),
        )
    return buf.getvalue()


@router.get("/verifications/{verification_id}/export")
def official_export(project_id: uuid.UUID, verification_id: uuid.UUID, user: CurrentUser, db: DB) -> Response:
    """Official export. Exists only for a successful verification."""
    require(db, user, project_id, "export")
    v = db.get(Verification, verification_id)
    if v is None or v.project_id != project_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Verification not found")
    if v.status != "verified":
        raise HTTPException(status.HTTP_409_CONFLICT, "Official export is only available after successful verification")
    key = f"projects/{project_id}/exports/{v.id}.zip"
    store = get_store()
    if store.exists(key):
        data = store.get(key)
    else:
        data = build_export(db, v)
        store.put(key, data, "application/zip")
    audit(db, "dataset.exported", user.id, project_id, verification_id=v.id, export_hash=file_hash(data))
    db.commit()
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    return Response(
        data,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="habitat-export-{project_id}-{stamp}.zip"',
            "X-Manifest-Hash": v.manifest_hash,
            "X-Export-Hash": file_hash(data),
        },
    )


@router.get("/audit", response_model=list[AuditOut])
def audit_log(
    project_id: uuid.UUID, user: CurrentUser, db: DB, after_id: int = 0, limit: int = Query(100, ge=1, le=1000)
) -> list[AuditEvent]:
    require(db, user, project_id, "audit")
    return list(
        db.scalars(
            select(AuditEvent)
            .where(AuditEvent.project_id == project_id, AuditEvent.id > after_id)
            .order_by(AuditEvent.id)
            .limit(limit)
        )
    )
