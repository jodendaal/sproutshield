from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.notifications import notification_service
from app.core.webpush import b64url_decode, get_or_create_vapid_keys, validate_p256dh_key
from app.db.models import PushSubscription, User
from app.schemas import (
    PushSubscriptionCreate,
    PushSubscriptionOut,
    PushTestResponse,
    VapidPublicKeyOut,
)

router = APIRouter(prefix="/notifications", tags=["notifications"])


def _validate_endpoint_url(endpoint: str) -> str:
    cleaned = (endpoint or "").strip()
    parsed = urlsplit(cleaned)
    if parsed.scheme == "https" and parsed.netloc:
        return cleaned
    if parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"}:
        return cleaned
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Push endpoint must use https://",
    )


@router.get("/vapid-public-key", response_model=VapidPublicKeyOut)
def get_vapid_public_key(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _ = current_user
    _, public_key = get_or_create_vapid_keys(db)
    return VapidPublicKeyOut(public_key=public_key)


@router.get("/subscriptions", response_model=list[PushSubscriptionOut])
def list_push_subscriptions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return (
        db.query(PushSubscription)
        .filter(PushSubscription.user_id == current_user.id)
        .order_by(PushSubscription.created_at.desc())
        .all()
    )


@router.post("/subscriptions", response_model=PushSubscriptionOut)
def upsert_push_subscription(
    payload: PushSubscriptionCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    endpoint = _validate_endpoint_url(payload.endpoint)
    try:
        validate_p256dh_key(payload.keys.p256dh)
        auth_bytes = b64url_decode(payload.keys.auth)
        if len(auth_bytes) < 16:
            raise ValueError("auth key must be at least 16 bytes")
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    existing = db.query(PushSubscription).filter(PushSubscription.endpoint == endpoint).first()
    if existing is not None:
        existing.user_id = current_user.id
        existing.p256dh = payload.keys.p256dh.strip()
        existing.auth = payload.keys.auth.strip()
        existing.min_severity = payload.min_severity
        existing.user_agent = payload.user_agent
        db.commit()
        db.refresh(existing)
        return existing

    sub = PushSubscription(
        user_id=current_user.id,
        endpoint=endpoint,
        p256dh=payload.keys.p256dh.strip(),
        auth=payload.keys.auth.strip(),
        min_severity=payload.min_severity,
        user_agent=payload.user_agent,
    )
    db.add(sub)
    db.commit()
    db.refresh(sub)
    return sub


@router.delete("/subscriptions")
def delete_push_subscription(
    endpoint: str = Query(..., min_length=12, max_length=2048),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    deleted = (
        db.query(PushSubscription)
        .filter(
            PushSubscription.user_id == current_user.id,
            PushSubscription.endpoint == endpoint.strip(),
        )
        .delete(synchronize_session=False)
    )
    db.commit()
    return {"removed": deleted > 0}


@router.post("/test", response_model=PushTestResponse)
def send_test_push_notification(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    subs = db.query(PushSubscription).filter(PushSubscription.user_id == current_user.id).all()
    if not subs:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active push subscriptions for this account",
        )
    sent, removed = notification_service.send_test_push(db, current_user.id)
    return PushTestResponse(sent=sent, removed_stale=removed)
