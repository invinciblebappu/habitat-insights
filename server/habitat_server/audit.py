from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from .models import AuditEvent


def audit(db: Session, action: str, actor: uuid.UUID | None, project: uuid.UUID | None = None, **details: Any) -> None:
    db.add(AuditEvent(action=action, actor_id=actor, project_id=project, details=_jsonable(details)))


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, uuid.UUID):
        return str(value)
    return value
