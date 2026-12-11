from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import asc, desc, func, or_
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.crud import get_family
from app.db.models import Alert, User

router = APIRouter(prefix="/families", tags=["alerts"])

POLICY_BLOCK_CATEGORIES = ("app_blocked", "web_blocked", "screen_time")
INFORMATIONAL_CATEGORIES = ("geofence", "check_in")
NON_SAFETY_CATEGORIES = POLICY_BLOCK_CATEGORIES + INFORMATIONAL_CATEGORIES


class BulkAlertAction(BaseModel):
    alert_ids: list[str] | None = None


@router.get("/{family_id}/alerts")
def list_alerts(
    family_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    skip: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=200),
    category: str | None = None,
    severity: str | None = None,
    device_id: str | None = None,
    confidence_min: float | None = Query(None, ge=0.0, le=1.0),
    confidence_max: float | None = Query(None, ge=0.0, le=1.0),
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    sort_by: str = Query("created_at", pattern="^(created_at|category|severity|confidence|device_id)$"),
    sort_order: str = Query("desc", pattern="^(asc|desc)$"),
    q: str | None = None,
    unacknowledged_only: bool = False,
    bucket: str | None = Query(None, pattern="^(safety|location|blocked|all)$"),
):
    family = get_family(db, family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")

    member_ids = {m.user_id for m in family.members}
    if current_user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    query = db.query(Alert).filter(Alert.family_id == family_id)

    if category:
        query = query.filter(Alert.category.ilike(f"%{category}%"))
    if severity:
        query = query.filter(Alert.severity.ilike(f"%{severity}%"))
    if device_id:
        query = query.filter(Alert.device_id.ilike(f"%{device_id}%"))
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                Alert.category.ilike(like),
                Alert.severity.ilike(like),
                Alert.summary.ilike(like),
                Alert.app_name.ilike(like),
                Alert.device_id.ilike(like),
            )
        )
    if confidence_min is not None:
        query = query.filter(Alert.confidence >= confidence_min)
    if confidence_max is not None:
        query = query.filter(Alert.confidence <= confidence_max)
    if from_date:
        query = query.filter(Alert.created_at >= from_date)
    if to_date:
        query = query.filter(Alert.created_at <= to_date)
    if unacknowledged_only:
        query = query.filter(Alert.acknowledged_at.is_(None))
    if bucket == "safety":
        query = query.filter(~func.lower(Alert.category).in_(NON_SAFETY_CATEGORIES))
    elif bucket == "location":
        query = query.filter(func.lower(Alert.category).in_(INFORMATIONAL_CATEGORIES))
    elif bucket == "blocked":
        query = query.filter(func.lower(Alert.category).in_(POLICY_BLOCK_CATEGORIES))

    total = query.with_entities(func.count(Alert.id)).scalar()

    sort_column = getattr(Alert, sort_by, Alert.created_at)
    query = query.order_by(desc(sort_column) if sort_order == "desc" else asc(sort_column))

    alerts = query.offset(skip).limit(limit).all()

    return {
        "items": [
            {
                "id": a.id,
                "category": a.category,
                "severity": a.severity,
                "summary": a.summary,
                "app_name": a.app_name,
                "details": a.details,
                "llm_triaged": bool(a.details and a.details.startswith("LLM triage")),
                "local_override": bool(a.details and "local override" in a.details),
                "confidence": a.confidence,
                "created_at": a.created_at.isoformat() if a.created_at else None,
                "acknowledged_at": a.acknowledged_at.isoformat() if a.acknowledged_at else None,
                "device_id": a.device_id,
            }
            for a in alerts
        ],
        "total": total,
    }


@router.put("/{family_id}/alerts/{alert_id}/acknowledge")
def acknowledge_alert(
    family_id: str,
    alert_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    family = get_family(db, family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")

    member_ids = {m.user_id for m in family.members}
    if current_user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    alert = db.query(Alert).filter(Alert.id == alert_id, Alert.family_id == family_id).first()
    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")

    alert.acknowledged_at = datetime.now(UTC).replace(tzinfo=None)
    db.commit()
    return {"id": alert.id, "acknowledged_at": alert.acknowledged_at.isoformat()}


@router.put("/{family_id}/alerts/acknowledge")
def bulk_acknowledge_alerts(
    family_id: str,
    payload: BulkAlertAction | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    family = get_family(db, family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")

    member_ids = {m.user_id for m in family.members}
    if current_user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    query = db.query(Alert).filter(Alert.family_id == family_id, Alert.acknowledged_at.is_(None))
    if payload and payload.alert_ids:
        query = query.filter(Alert.id.in_(payload.alert_ids))

    now = datetime.now(UTC).replace(tzinfo=None)
    updated = query.update({Alert.acknowledged_at: now}, synchronize_session=False)
    db.commit()
    return {"updated": updated}


@router.delete("/{family_id}/alerts")
def bulk_delete_alerts(
    family_id: str,
    payload: BulkAlertAction | None = None,
    delete_all: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    family = get_family(db, family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")

    member_ids = {m.user_id for m in family.members}
    if current_user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    query = db.query(Alert).filter(Alert.family_id == family_id)
    if payload and payload.alert_ids:
        query = query.filter(Alert.id.in_(payload.alert_ids))
    elif not delete_all:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide alert_ids or set delete_all=true",
        )

    deleted = query.delete(synchronize_session=False)
    db.commit()
    return {"deleted": deleted}
