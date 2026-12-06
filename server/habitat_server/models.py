"""Database model. Field records, audit events and published project versions are
append-only: database triggers (see migrations) reject UPDATE and DELETE on them."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSONB, list[Any]: JSONB, uuid.UUID: UUID(as_uuid=True)}


def _now() -> Any:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


ROLES = ("owner", "manager", "surveyor", "analyst", "viewer")


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = _now()


class DeviceRegistration(Base):
    """A device may be used by several surveyors; each user registers the device once."""

    __tablename__ = "device_registrations"
    device_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    registered_at: Mapped[datetime] = _now()
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    code: Mapped[str | None] = mapped_column(String(10))
    name: Mapped[str] = mapped_column(String(500), nullable=False)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = _now()


class Membership(Base):
    __tablename__ = "memberships"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    added_at: Mapped[datetime] = _now()


class ProjectVersion(Base):
    __tablename__ = "project_versions"
    __table_args__ = (UniqueConstraint("project_id", "version"),)
    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), nullable=False)
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    version_key: Mapped[list[Any]] = mapped_column(nullable=False)  # [major, minor, patch] for ordering
    project_json: Mapped[dict[str, Any]] = mapped_column(nullable=False)
    protocol_json: Mapped[dict[str, Any]] = mapped_column(nullable=False)
    checklist_json: Mapped[dict[str, Any]] = mapped_column(nullable=False)
    package_key: Mapped[str] = mapped_column(Text, nullable=False)
    package_hash: Mapped[str] = mapped_column(String(80), nullable=False)
    study_area: Mapped[Any] = mapped_column(Geometry(srid=4326, spatial_index=True), nullable=False)
    published_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    published_at: Mapped[datetime] = _now()


class Plot(Base):
    """Permanent plots. A plot keeps its code and location across project versions."""

    __tablename__ = "plots"
    __table_args__ = (UniqueConstraint("project_id", "plot_code"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), nullable=False)
    plot_code: Mapped[str] = mapped_column(String(40), nullable=False)
    stratum_id: Mapped[str | None] = mapped_column(String(10))
    geom: Mapped[Any] = mapped_column(Geometry("POINT", srid=4326, spatial_index=True), nullable=False)
    first_version: Mapped[str] = mapped_column(String(40), nullable=False)


class FieldRecord(Base):
    __tablename__ = "field_records"
    __table_args__ = (
        Index("ix_field_records_project_seq", "project_id", "seq"),
        Index("ix_field_records_event", "event_id"),
    )
    record_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    seq: Mapped[int] = mapped_column(BigInteger, Identity(), unique=True, nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), nullable=False)
    record_type: Mapped[str] = mapped_column(String(30), nullable=False)
    project_version: Mapped[str] = mapped_column(String(40), nullable=False)
    event_id: Mapped[uuid.UUID | None] = mapped_column()
    plot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("plots.id"))
    recorded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    device_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    hash: Mapped[str] = mapped_column(String(80), nullable=False)
    body: Mapped[dict[str, Any]] = mapped_column(nullable=False)
    gps: Mapped[Any | None] = mapped_column(Geometry("POINT", srid=4326))
    received_at: Mapped[datetime] = _now()
    received_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)


class Photo(Base):
    __tablename__ = "photos"
    photo_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), nullable=False)
    file_hash: Mapped[str] = mapped_column(String(80), nullable=False)
    object_key: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    content_type: Mapped[str] = mapped_column(String(50), nullable=False)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    uploaded_at: Mapped[datetime] = _now()


class Verification(Base):
    __tablename__ = "verifications"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)  # verified | failed
    record_count: Mapped[int] = mapped_column(Integer, nullable=False)
    photo_count: Mapped[int] = mapped_column(Integer, nullable=False)
    problems: Mapped[list[Any]] = mapped_column(nullable=False)
    manifest: Mapped[dict[str, Any]] = mapped_column(nullable=False)
    manifest_hash: Mapped[str] = mapped_column(String(80), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = _now()


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    at: Mapped[datetime] = _now()
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("projects.id"), index=True)
    details: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)


APPEND_ONLY_TABLES = ("field_records", "audit_events", "project_versions", "verifications", "photos")
