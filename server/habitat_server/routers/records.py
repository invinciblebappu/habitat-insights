from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Header, HTTPException, Request, status
from geoalchemy2.shape import from_shape
from shapely.geometry import shape
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from habitat_contracts.canonical import file_hash
from habitat_contracts.validate import RecordChecker

from ..audit import audit
from ..config import get_settings
from ..deps import DB, PERMISSIONS, CurrentUser, require
from ..models import DeviceRegistration, FieldRecord, Membership, Photo, Plot, ProjectVersion, Verification
from ..schemas import PhotoOut, RecordResult, RecordsIn, RecordsOut, StatusOut, VerificationOut

router = APIRouter(prefix="/projects/{project_id}", tags=["field data"])

PHOTO_TYPES = {"image/jpeg", "image/heic", "image/png"}


def lock_project(db: Session, project_id: uuid.UUID) -> None:
    """Serialise writes per project so record order and duplicate checks are consistent."""
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": str(project_id)})


def load_checkers(db: Session, project_id: uuid.UUID) -> dict[str, RecordChecker]:
    """One checker per published version, all sharing the dataset state already on the server."""
    versions = db.scalars(select(ProjectVersion).where(ProjectVersion.project_id == project_id)).all()
    checkers = {v.version: RecordChecker(v.project_json, v.protocol_json, v.checklist_json) for v in versions}
    if not checkers:
        return checkers
    first = next(iter(checkers.values()))
    for body in db.scalars(select(FieldRecord.body).where(FieldRecord.project_id == project_id).order_by(FieldRecord.seq)):
        first.remember(body)
    for checker in checkers.values():
        checker.seen, checker.events, checker.species_keys = first.seen, first.events, first.species_keys
    return checkers


@router.post("/records", response_model=RecordsOut)
def upload_records(project_id: uuid.UUID, body: RecordsIn, user: CurrentUser, db: DB) -> RecordsOut:
    """Upload field records in the order they were made. Accepted records are stored unchanged and
    can never be edited or deleted. Re-sending an identical record is reported as a duplicate."""
    require(db, user, project_id, "collect")
    if len(body.records) > get_settings().max_records_per_upload:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"Send at most {get_settings().max_records_per_upload} records per request"
        )
    lock_project(db, project_id)
    checkers = load_checkers(db, project_id)
    collectors = {
        m.user_id
        for m in db.scalars(
            select(Membership).where(Membership.project_id == project_id, Membership.role.in_(PERMISSIONS["collect"]))
        )
    }
    devices = {
        (d.device_id, d.user_id) for d in db.scalars(select(DeviceRegistration).where(DeviceRegistration.revoked_at.is_(None)))
    }

    results: list[RecordResult] = []
    counts = {"accepted": 0, "duplicate": 0, "rejected": 0}
    for rec in body.records:
        rid = rec.get("record_id") if isinstance(rec.get("record_id"), str) else None
        stored = db.get(FieldRecord, uuid.UUID(rid)) if rid and _is_uuid(rid) else None
        if stored is not None:
            if stored.hash == rec.get("hash"):
                results.append(RecordResult(record_id=rid, status="duplicate"))
                counts["duplicate"] += 1
            else:
                results.append(
                    RecordResult(
                        record_id=rid,
                        status="rejected",
                        problems=[
                            "a different record with this record_id is already stored; "
                            "originals cannot be replaced, send a revision"
                        ],
                    )
                )
                counts["rejected"] += 1
            continue

        problems = _server_rules(rec, project_id, user.id, checkers, collectors, devices)
        if not problems:
            problems = checkers[rec["project_version"]].check(rec)
        if problems:
            results.append(RecordResult(record_id=rid, status="rejected", problems=problems))
            counts["rejected"] += 1
            continue
        db.add(_to_row(rec, project_id, user.id))
        db.flush()
        results.append(RecordResult(record_id=rid, status="accepted"))
        counts["accepted"] += 1

    audit(db, "records.uploaded", user.id, project_id, **counts)
    db.commit()
    return RecordsOut(accepted=counts["accepted"], duplicates=counts["duplicate"], rejected=counts["rejected"], results=results)


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
        return True
    except ValueError:
        return False


def _server_rules(
    rec: Any,
    project_id: uuid.UUID,
    uploader: uuid.UUID,
    checkers: dict[str, RecordChecker],
    collectors: set[uuid.UUID],
    devices: set[tuple[uuid.UUID, uuid.UUID]],
) -> list[str]:
    if not isinstance(rec, dict):
        return ["record must be a JSON object"]
    problems = []
    version = rec.get("project_version")
    if version not in checkers:
        problems.append(f"project_version {version!r} has not been published for this project")
    if rec.get("project_id") != str(project_id):
        problems.append("project_id does not match the project in the URL")
    try:
        recorded_by = uuid.UUID(rec.get("recorded_by", ""))
        device_id = uuid.UUID(rec.get("device_id", ""))
    except (ValueError, TypeError, AttributeError):
        return problems + ["recorded_by and device_id must be UUIDs"]
    if recorded_by not in collectors:
        problems.append("recorded_by is not a surveyor on this project")
    if (device_id, uploader) not in devices:
        problems.append("device_id is not registered to the uploading account")
    if (device_id, recorded_by) not in devices:
        problems.append("device_id is not registered to the surveyor who made the record")
    return problems


def _to_row(rec: dict, project_id: uuid.UUID, uploader: uuid.UUID) -> FieldRecord:
    gps = rec.get("gps")
    return FieldRecord(
        record_id=uuid.UUID(rec["record_id"]),
        project_id=project_id,
        record_type=rec["record_type"],
        project_version=rec["project_version"],
        event_id=uuid.UUID(rec["event_id"]) if rec.get("event_id") else None,
        plot_id=uuid.UUID(rec["plot_id"]) if rec.get("plot_id") else None,
        recorded_by=uuid.UUID(rec["recorded_by"]),
        device_id=uuid.UUID(rec["device_id"]),
        recorded_at=datetime.fromisoformat(rec["recorded_at"]),
        hash=rec["hash"],
        body=rec,
        gps=from_shape(shape(gps["location"]), srid=4326) if gps else None,
        received_by=uploader,
    )


@router.put("/photos/{photo_id}", response_model=PhotoOut)
async def upload_photo(
    project_id: uuid.UUID,
    photo_id: uuid.UUID,
    request: Request,
    user: CurrentUser,
    db: DB,
    content_type: Annotated[str, Header()],
) -> PhotoOut:
    """Upload the bytes of a photo that a stored record declares. The SHA-256 must match the record."""
    require(db, user, project_id, "collect")
    if content_type not in PHOTO_TYPES:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, f"Photos must be one of {sorted(PHOTO_TYPES)}")
    limit = get_settings().max_photo_bytes
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > limit:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"Photo exceeds {limit} bytes")
    declared = _declared_photo(db, project_id, photo_id)
    if declared is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No stored record declares this photo; upload the record first")
    digest = file_hash(bytes(data))
    if digest != declared["file_hash"]:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Photo bytes do not match the file_hash in its record")
    existing = db.get(Photo, photo_id)
    if existing is not None:
        return PhotoOut(photo_id=photo_id, file_hash=existing.file_hash, status="already_stored")
    key = f"projects/{project_id}/photos/{photo_id}"
    from ..storage import get_store

    get_store().put(key, bytes(data), content_type)
    db.add(
        Photo(
            photo_id=photo_id,
            project_id=project_id,
            file_hash=digest,
            object_key=key,
            size_bytes=len(data),
            content_type=content_type,
            uploaded_by=user.id,
        )
    )
    audit(db, "photo.uploaded", user.id, project_id, photo_id=photo_id, file_hash=digest)
    db.commit()
    return PhotoOut(photo_id=photo_id, file_hash=digest, status="stored")


def _declared_photo(db: Session, project_id: uuid.UUID, photo_id: uuid.UUID) -> dict | None:
    body = db.scalar(
        select(FieldRecord.body)
        .where(FieldRecord.project_id == project_id, FieldRecord.body["photos"].contains([{"photo_id": str(photo_id)}]))
        .limit(1)
    )
    if body is None:
        return None
    return next(p for p in body["photos"] if p["photo_id"] == str(photo_id))


def expected_photos(db: Session, project_id: uuid.UUID) -> dict[str, str]:
    """photo_id -> file_hash for every photo declared by a stored record."""
    out: dict[str, str] = {}
    for photos in db.scalars(
        select(FieldRecord.body["photos"]).where(FieldRecord.project_id == project_id, FieldRecord.body.has_key("photos"))
    ):
        for p in photos or []:
            out[p["photo_id"]] = p["file_hash"]
    return out


@router.get("/status", response_model=StatusOut)
def dataset_status(project_id: uuid.UUID, user: CurrentUser, db: DB) -> StatusOut:
    """Sync dashboard numbers. Every count reflects only what has reached the server."""
    require(db, user, project_id, "view")
    counts = dict(
        db.execute(
            select(FieldRecord.record_type, func.count())
            .where(FieldRecord.project_id == project_id)
            .group_by(FieldRecord.record_type)
        ).all()
    )
    planned = db.scalar(select(func.count()).select_from(Plot).where(Plot.project_id == project_id))
    visited = db.scalar(
        select(func.count(func.distinct(FieldRecord.plot_id))).where(
            FieldRecord.project_id == project_id, FieldRecord.record_type == "survey_event"
        )
    )
    received = db.scalar(select(func.count()).select_from(Photo).where(Photo.project_id == project_id))
    last = db.scalar(select(func.max(FieldRecord.received_at)).where(FieldRecord.project_id == project_id))
    latest = db.scalar(
        select(Verification).where(Verification.project_id == project_id).order_by(Verification.created_at.desc()).limit(1)
    )
    return StatusOut(
        project_id=project_id,
        records={k: counts.get(k, 0) for k in ("survey_event", "species_observation", "revision")},
        plots_planned=planned,
        plots_visited=visited,
        photos_expected=len(expected_photos(db, project_id)),
        photos_received=received,
        last_record_at=last,
        latest_verification=VerificationOut.model_validate(latest) if latest else None,
    )
