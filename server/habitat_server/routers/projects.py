from __future__ import annotations

import io
import json
import uuid
import zipfile
from typing import Annotated, Any

from fastapi import APIRouter, File, HTTPException, Response, UploadFile, status
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import shape
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from habitat_contracts.canonical import file_hash
from habitat_contracts.validate import check_bundle

from ..audit import audit
from ..deps import DB, CurrentUser, require
from ..models import Membership, Plot, Project, ProjectVersion, User
from ..schemas import MemberIn, MemberOut, ProjectOut, PublishOut, VersionOut
from ..storage import get_store

router = APIRouter(prefix="/projects", tags=["projects"])

# Positions are WGS 84 degrees; 1e-7 degrees is about 1 cm.
SAME_PLACE_DEG = 1e-7
MAX_BUNDLE_FILE_BYTES = 20 * 1024 * 1024


def semver_key(version: str) -> list[int]:
    return [int(p) for p in version.split(".")]


async def _read_json(upload: UploadFile, label: str) -> tuple[Any, bytes]:
    raw = await upload.read(MAX_BUNDLE_FILE_BYTES + 1)
    if len(raw) > MAX_BUNDLE_FILE_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"{label} file is too large")
    try:
        return json.loads(raw), raw
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {"problems": [f"{label}: not valid JSON ({exc})"]}) from None


def spatial_problems(project: dict) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) for plot placement against the study area, exclusions and strata."""
    errors: list[str] = []
    warnings: list[str] = []
    area = shape(project["study_area"]["geometry"])
    if not area.is_valid:
        errors.append("project: study_area geometry is not valid (self-intersecting or malformed)")
        return errors, warnings
    exclusions = [(z["zone_id"], shape(z["geometry"])) for z in project.get("exclusion_zones", [])]
    strata = {s["stratum_id"]: shape(s["geometry"]) for s in project.get("strata", [])}
    for plot in project["plots"]:
        if plot["status"] == "dropped":
            continue
        point = shape(plot["location"])
        code = plot["plot_code"]
        if not area.covers(point):
            errors.append(f"project: plot {code} lies outside the study area")
        for zone_id, zone in exclusions:
            if zone.covers(point):
                errors.append(f"project: plot {code} lies inside exclusion zone '{zone_id}'")
        stratum = plot.get("stratum_id")
        if stratum and stratum in strata and not strata[stratum].covers(point):
            warnings.append(f"project: plot {code} lies outside its stratum '{stratum}'")
    return errors, warnings


def build_package(project: dict, protocol_raw: bytes, checklist_raw: bytes, project_raw: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # Fixed timestamps keep the package bytes, and so its hash, reproducible.
        for name, data in (
            ("project.json", project_raw),
            (project["protocol_ref"]["file"], protocol_raw),
            (project["checklist_ref"]["file"], checklist_raw),
        ):
            info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data)
    return buf.getvalue()


def _latest(db: Session, project_id: uuid.UUID) -> ProjectVersion | None:
    versions = db.scalars(select(ProjectVersion).where(ProjectVersion.project_id == project_id)).all()
    return max(versions, key=lambda v: v.version_key, default=None)


@router.post("/publish", response_model=PublishOut, status_code=status.HTTP_201_CREATED)
async def publish(
    user: CurrentUser,
    db: DB,
    project_file: Annotated[UploadFile, File(alias="project")],
    protocol_file: Annotated[UploadFile, File(alias="protocol")],
    checklist_file: Annotated[UploadFile, File(alias="checklist")],
) -> PublishOut:
    """Publish a new project, or a new version of an existing one. Published versions never change."""
    project, project_raw = await _read_json(project_file, "project")
    protocol, protocol_raw = await _read_json(protocol_file, "protocol")
    checklist, checklist_raw = await _read_json(checklist_file, "checklist")

    problems = check_bundle(project, protocol, checklist, protocol_raw, checklist_raw)
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {"problems": problems})
    errors, warnings = spatial_problems(project)
    if errors:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {"problems": errors})

    project_id = uuid.UUID(project["project_id"])
    version = project["project_version"]
    row = db.get(Project, project_id)
    if row is None:
        row = Project(id=project_id, code=project.get("code"), name=project["name"], owner_id=user.id)
        db.add(row)
        db.flush()
        db.add(Membership(project_id=project_id, user_id=user.id, role="owner"))
        db.flush()
    else:
        require(db, user, project_id, "publish")
        latest = _latest(db, project_id)
        if latest is not None and semver_key(version) <= latest.version_key:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"Version {version} must be higher than the latest published version {latest.version}"
            )
        if row.code and project.get("code") != row.code:
            raise HTTPException(status.HTTP_409_CONFLICT, f"Project code cannot change from '{row.code}'")
        row.name = project["name"]

    plots_added = 0
    for plot in project["plots"]:
        pid = uuid.UUID(plot["plot_id"])
        lon, lat = plot["location"]["coordinates"]
        existing = db.get(Plot, pid)
        if existing is not None:
            if existing.project_id != project_id:
                raise HTTPException(status.HTTP_409_CONFLICT, f"plot_id {pid} belongs to another project")
            old = to_shape(existing.geom)
            if existing.plot_code != plot["plot_code"] or abs(old.x - lon) > SAME_PLACE_DEG or abs(old.y - lat) > SAME_PLACE_DEG:
                raise HTTPException(
                    status.HTTP_409_CONFLICT, f"Permanent plot {existing.plot_code} cannot change its code or location"
                )
            continue
        clash = db.scalar(select(Plot).where(Plot.project_id == project_id, Plot.plot_code == plot["plot_code"]))
        if clash is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, f"plot_code {plot['plot_code']} is already used by another plot")
        db.add(
            Plot(
                id=pid,
                project_id=project_id,
                plot_code=plot["plot_code"],
                stratum_id=plot.get("stratum_id"),
                geom=from_shape(shape(plot["location"]), srid=4326),
                first_version=version,
            )
        )
        plots_added += 1

    package = build_package(project, protocol_raw, checklist_raw, project_raw)
    package_hash = file_hash(package)
    key = f"projects/{project_id}/versions/{version}/package.zip"
    get_store().put(key, package, "application/zip")
    db.add(
        ProjectVersion(
            project_id=project_id,
            version=version,
            version_key=semver_key(version),
            project_json=project,
            protocol_json=protocol,
            checklist_json=checklist,
            package_key=key,
            package_hash=package_hash,
            study_area=from_shape(shape(project["study_area"]["geometry"]), srid=4326),
            published_by=user.id,
        )
    )
    audit(
        db,
        "project.published",
        user.id,
        project_id,
        version=version,
        package_hash=package_hash,
        plots_added=plots_added,
        warnings=warnings,
    )
    db.commit()
    return PublishOut(
        project_id=project_id, version=version, package_hash=package_hash, plots_added=plots_added, warnings=warnings
    )


@router.get("", response_model=list[ProjectOut])
def list_projects(user: CurrentUser, db: DB) -> list[ProjectOut]:
    rows = db.execute(
        select(Project, Membership.role)
        .join(Membership, Membership.project_id == Project.id)
        .where(Membership.user_id == user.id)
        .order_by(Project.name)
    ).all()
    out = []
    for project, role in rows:
        latest = _latest(db, project.id)
        out.append(
            ProjectOut(
                id=project.id, code=project.code, name=project.name, role=role, latest_version=latest.version if latest else None
            )
        )
    return out


@router.get("/{project_id}/versions", response_model=list[VersionOut])
def list_versions(project_id: uuid.UUID, user: CurrentUser, db: DB) -> list[VersionOut]:
    require(db, user, project_id, "view")
    versions = db.scalars(select(ProjectVersion).where(ProjectVersion.project_id == project_id)).all()
    return [
        VersionOut(
            version=v.version, published_at=v.published_at, package_hash=v.package_hash, plot_count=len(v.project_json["plots"])
        )
        for v in sorted(versions, key=lambda v: v.version_key, reverse=True)
    ]


@router.get("/{project_id}/versions/{version}/package")
def download_package(project_id: uuid.UUID, version: str, user: CurrentUser, db: DB) -> Response:
    """Project package for the Field app: project, protocol and checklist. Contains no field data."""
    require(db, user, project_id, "view")
    pv = db.scalar(select(ProjectVersion).where(ProjectVersion.project_id == project_id, ProjectVersion.version == version))
    if pv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Version not found")
    data = get_store().get(pv.package_key)
    if file_hash(data) != pv.package_hash:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Stored package failed its integrity check")
    audit(db, "project.package_downloaded", user.id, project_id, version=version)
    db.commit()
    return Response(
        data,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="project-{project_id}-{version}.zip"',
            "X-Package-Hash": pv.package_hash,
        },
    )


@router.get("/{project_id}/members", response_model=list[MemberOut])
def list_members(project_id: uuid.UUID, user: CurrentUser, db: DB) -> list[MemberOut]:
    require(db, user, project_id, "view")
    rows = db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.project_id == project_id)
        .order_by(User.display_name)
    ).all()
    return [MemberOut(user_id=u.id, email=u.email, display_name=u.display_name, role=m.role) for m, u in rows]


@router.put("/{project_id}/members", response_model=MemberOut)
def set_member(project_id: uuid.UUID, body: MemberIn, user: CurrentUser, db: DB) -> MemberOut:
    """Add a member or change their role. Only the owner can grant or change 'owner' and 'manager'."""
    require(db, user, project_id, "manage_members")
    caller = db.get(Membership, (project_id, user.id))
    if body.role in ("owner", "manager") and caller.role != "owner":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the owner can grant owner or manager roles")
    target = db.scalar(select(User).where(func.lower(User.email) == body.email.lower()))
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No account with that email; ask them to register first")
    membership = db.get(Membership, (project_id, target.id))
    if membership is not None and membership.role == "owner" and caller.user_id != target.id and caller.role != "owner":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the owner can change the owner's role")
    if membership is not None and membership.role == "owner" and body.role != "owner":
        owners = db.scalar(
            select(func.count()).select_from(Membership).where(Membership.project_id == project_id, Membership.role == "owner")
        )
        if owners <= 1:
            raise HTTPException(status.HTTP_409_CONFLICT, "A project must keep at least one owner")
    previous = membership.role if membership else None
    if membership is None:
        membership = Membership(project_id=project_id, user_id=target.id, role=body.role)
        db.add(membership)
    else:
        membership.role = body.role
    audit(db, "member.role_set", user.id, project_id, member=target.id, role=body.role, previous=previous)
    db.commit()
    return MemberOut(user_id=target.id, email=target.email, display_name=target.display_name, role=body.role)
