from collections.abc import Generator
from datetime import datetime

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app import crud
from app.core.config import settings
from app.core.security import decode_access_token, sha256_hex, verify_device_proof
from app.db.base import SessionLocal
from app.db.models import Device, utc_now

security = HTTPBearer(auto_error=False)


def get_db() -> Generator:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _get_token_payload(credentials: HTTPAuthorizationCredentials | None) -> dict:
    if not credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    payload = decode_access_token(credentials.credentials)
    if not payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    return payload


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    db: Session = Depends(get_db),
):
    raw_token = credentials.credentials if credentials else request.cookies.get(settings.auth_cookie_name)
    if not raw_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    payload = decode_access_token(raw_token)
    if not payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    user_id = payload.get("sub")
    if not user_id or payload.get("device"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    user = crud.get_user(db, user_id)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    if payload.get("tv") != user.token_version:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token has been revoked")
    return user


def record_device_contact(
    db: Session,
    device: Device,
    request: Request | None = None,
    *,
    commit: bool = True,
) -> datetime:
    now = utc_now()
    device.last_check_in = now
    if request is not None:
        reported_version = (request.headers.get("X-SproutShield-Version") or "").strip().lstrip("vV")
        if reported_version:
            device.app_version = reported_version[:32]
    if commit:
        db.commit()
        db.refresh(device)
    return now


def get_current_device(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    db: Session = Depends(get_db),
):
    payload = _get_token_payload(credentials)
    device_id = payload.get("sub")
    if not device_id or not payload.get("device"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid device token")

    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Device not found")

    if device.revoked_at is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Device access revoked")

    if not device.public_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Device key not registered; re-pairing required",
        )

    if payload.get("tv") != device.token_version:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Device token invalidated")

    assert credentials is not None
    token_hash = sha256_hex(credentials.credentials)
    now = utc_now()
    in_grace = (
        device.previous_access_token_hash is not None
        and token_hash == device.previous_access_token_hash
        and device.grace_expires_at is not None
        and device.grace_expires_at >= now
    )
    if token_hash != device.access_token_hash and not in_grace:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Device token invalidated")

    proof_header = request.headers.get("x-device-proof")
    if not proof_header:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing X-Device-Proof header")

    try:
        verify_device_proof(
            device_id=device.id,
            public_key_b64=device.public_key,
            proof_header=proof_header,
            method=request.method,
            path=request.url.path,
            token=credentials.credentials,
            max_skew_seconds=settings.device_proof_max_skew_seconds,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    path_device_id = request.path_params.get("device_id")
    if not path_device_id or path_device_id == device.id:
        record_device_contact(db, device, request, commit=True)

    return device
