from __future__ import annotations

import uuid
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from .db import get_db
from .models import Membership, Project, User
from .security import decode_token

oauth2 = OAuth2PasswordBearer(tokenUrl="/auth/token")
DB = Annotated[Session, Depends(get_db)]


def current_user(db: DB, token: Annotated[str, Depends(oauth2)]) -> User:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"})
    try:
        user_id = decode_token(token, "access")
    except jwt.InvalidTokenError:
        raise unauthorized from None
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise unauthorized
    return user


CurrentUser = Annotated[User, Depends(current_user)]

# What each role may do. Owner implies everything.
PERMISSIONS: dict[str, set[str]] = {
    "view": {"owner", "manager", "surveyor", "analyst", "viewer"},
    "collect": {"owner", "manager", "surveyor"},
    "publish": {"owner", "manager"},
    "manage_members": {"owner", "manager"},
    "verify": {"owner", "manager"},
    "export": {"owner", "manager", "analyst"},
    "audit": {"owner", "manager"},
}


def require(db: Session, user: User, project_id: uuid.UUID, permission: str) -> Project:
    project = db.get(Project, project_id)
    membership = db.get(Membership, (project_id, user.id)) if project else None
    if project is None or membership is None:
        # Same answer for "missing" and "not a member" so project IDs are not disclosed.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
    if membership.role not in PERMISSIONS[permission]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Role '{membership.role}' cannot {permission.replace('_', ' ')}")
    return project
