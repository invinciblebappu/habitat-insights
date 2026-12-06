from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

Role = Literal["owner", "manager", "surveyor", "analyst", "viewer"]


class RegisterIn(BaseModel):
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=10, max_length=200)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: str
    display_name: str


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"


class RefreshIn(BaseModel):
    refresh_token: str


class DeviceIn(BaseModel):
    device_id: uuid.UUID
    label: str = Field(min_length=1, max_length=200)


class DeviceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    device_id: uuid.UUID
    label: str
    registered_at: datetime


class ProjectOut(BaseModel):
    id: uuid.UUID
    code: str | None
    name: str
    role: Role
    latest_version: str | None


class VersionOut(BaseModel):
    version: str
    published_at: datetime
    package_hash: str
    plot_count: int


class PublishOut(BaseModel):
    project_id: uuid.UUID
    version: str
    package_hash: str
    plots_added: int
    warnings: list[str]


class MemberIn(BaseModel):
    email: EmailStr
    role: Role


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    display_name: str
    role: Role


class RecordsIn(BaseModel):
    records: list[dict[str, Any]] = Field(min_length=1)


class RecordResult(BaseModel):
    record_id: str | None
    status: Literal["accepted", "duplicate", "rejected"]
    problems: list[str] = []


class RecordsOut(BaseModel):
    accepted: int
    duplicates: int
    rejected: int
    results: list[RecordResult]


class PhotoOut(BaseModel):
    photo_id: uuid.UUID
    file_hash: str
    status: Literal["stored", "already_stored"]


class StatusOut(BaseModel):
    project_id: uuid.UUID
    records: dict[str, int]
    plots_planned: int
    plots_visited: int
    photos_expected: int
    photos_received: int
    last_record_at: datetime | None
    latest_verification: VerificationOut | None


class VerificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    status: Literal["verified", "failed"]
    record_count: int
    photo_count: int
    problems: list[Any]
    manifest_hash: str
    created_at: datetime


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    at: datetime
    actor_id: uuid.UUID | None
    action: str
    details: dict[str, Any]


StatusOut.model_rebuild()
