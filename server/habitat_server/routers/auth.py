from __future__ import annotations

from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func, select

from ..audit import audit
from ..config import get_settings
from ..deps import DB, CurrentUser
from ..models import DeviceRegistration, User
from ..schemas import DeviceIn, DeviceOut, RefreshIn, RegisterIn, TokenOut, UserOut
from ..security import create_token, decode_token, hash_password, verify_password

router = APIRouter(tags=["accounts"])


@router.post("/auth/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(body: RegisterIn, db: DB) -> User:
    if not get_settings().allow_registration:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Registration is closed on this server")
    email = body.email.lower()
    if db.scalar(select(User).where(func.lower(User.email) == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    user = User(email=email, display_name=body.display_name, password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    audit(db, "user.registered", user.id)
    db.commit()
    return user


@router.post("/auth/token", response_model=TokenOut)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DB) -> TokenOut:
    user = db.scalar(select(User).where(func.lower(User.email) == form.username.lower()))
    if user is None or not user.is_active or not verify_password(user.password_hash, form.password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
    return TokenOut(access_token=create_token(user.id, "access"), refresh_token=create_token(user.id, "refresh"))


@router.post("/auth/refresh", response_model=TokenOut)
def refresh(body: RefreshIn, db: DB) -> TokenOut:
    try:
        user_id = decode_token(body.refresh_token, "refresh")
    except jwt.InvalidTokenError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired refresh token") from None
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired refresh token")
    return TokenOut(access_token=create_token(user.id, "access"), refresh_token=create_token(user.id, "refresh"))


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> User:
    return user


@router.post("/devices", response_model=DeviceOut, status_code=status.HTTP_201_CREATED)
def register_device(body: DeviceIn, user: CurrentUser, db: DB) -> DeviceRegistration:
    existing = db.get(DeviceRegistration, (body.device_id, user.id))
    if existing is not None:
        if existing.revoked_at is not None:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "This device was revoked for your account")
        return existing
    reg = DeviceRegistration(device_id=body.device_id, user_id=user.id, label=body.label)
    db.add(reg)
    audit(db, "device.registered", user.id, device_id=body.device_id, label=body.label)
    db.commit()
    return reg


@router.get("/devices", response_model=list[DeviceOut])
def list_devices(user: CurrentUser, db: DB) -> list[DeviceRegistration]:
    return list(
        db.scalars(
            select(DeviceRegistration).where(DeviceRegistration.user_id == user.id, DeviceRegistration.revoked_at.is_(None))
        )
    )
