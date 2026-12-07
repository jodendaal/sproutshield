from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import asc, desc, func, or_
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.crud import (
    add_family_member,
    create_child_user,
    create_family,
    get_family,
    list_user_families,
    update_family,
)
from app.db.models import AppUsage, Device, User
from app.schemas import FamilyCreate, FamilyOut, UsageAppsResponse, UsageEntriesResponse, UsageSummary


def _last_location(device: Device) -> dict | None:
    latest = device.locations[-1] if device.locations else None
    if not latest:
        return None
    return {
        "latitude": latest.latitude,
        "longitude": latest.longitude,
        "updated_at": latest.timestamp.isoformat(),
    }


router = APIRouter(prefix="/families", tags=["families"])


@router.get("", response_model=list[FamilyOut])
def list_families(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    families = list_user_families(db, current_user.id)
    return families


@router.post("", response_model=FamilyOut, status_code=status.HTTP_201_CREATED)
def create_new_family(
    payload: FamilyCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    family = create_family(db, payload.name, current_user.id)
    return family


@router.get("/{family_id}")
def get_family_details(
    family_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    family = get_family(db, family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")

    member_ids = {m.user_id for m in family.members}
    if current_user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    return {
        "id": family.id,
        "name": family.name,
        "members": [
            {"id": m.id, "user_id": m.user_id, "role": m.role, "name": m.user.name, "email": m.user.email}
            for m in family.members
        ],
        "devices": [
            {
                "id": d.id,
                "name": d.name,
                "platform": d.platform,
                "app_version": d.app_version,
                "child_user_id": d.child_user_id,
                "is_paired": bool(d.access_token_hash),
                "last_check_in": d.last_check_in.isoformat() if d.last_check_in else None,
                "protection_status": d.protection_status,
                "last_location": _last_location(d),
            }
            for d in family.devices
        ],
    }


@router.get("/{family_id}/usage", response_model=UsageEntriesResponse)
def list_family_usage(
    family_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    skip: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=200),
    process_name: str | None = None,
    window_title: str | None = None,
    device_id: str | None = None,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    sort_by: str = Query("started_at", pattern="^(started_at|process_name|duration_seconds|device_id)$"),
    sort_order: str = Query("desc", pattern="^(asc|desc)$"),
    q: str | None = None,
):
    family = get_family(db, family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")

    member_ids = {m.user_id for m in family.members}
    if current_user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    query = db.query(AppUsage).join(Device).filter(Device.family_id == family_id)
    if process_name:
        query = query.filter(AppUsage.process_name.ilike(f"%{process_name}%"))
    if window_title:
        query = query.filter(AppUsage.window_title.ilike(f"%{window_title}%"))
    if device_id:
        query = query.filter(AppUsage.device_id == device_id)
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                AppUsage.process_name.ilike(like),
                AppUsage.window_title.ilike(like),
                Device.name.ilike(like),
            )
        )
    if from_date:
        query = query.filter(AppUsage.started_at >= from_date)
    if to_date:
        query = query.filter(AppUsage.started_at <= to_date)

    total = query.with_entities(func.count(AppUsage.id)).scalar()

    sort_column = getattr(AppUsage, sort_by, AppUsage.started_at)
    query = query.order_by(desc(sort_column) if sort_order == "desc" else asc(sort_column))

    rows = query.offset(skip).limit(limit).all()

    return {
        "items": [
            {
                "id": r.id,
                "device_id": r.device_id,
                "device_name": r.device.name if r.device else "Unknown",
                "process_name": r.process_name,
                "window_title": r.window_title,
                "started_at": r.started_at.isoformat() if r.started_at else None,
                "duration_seconds": r.duration_seconds,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
        "total": total,
    }


def _apply_usage_scope_filters(
    base,
    device_id: str | None = None,
    device_ids: str | None = None,
    child_user_id: str | None = None,
):
    if child_user_id:
        base = base.filter(Device.child_user_id == child_user_id)
    if device_ids:
        parsed = [d.strip() for d in device_ids.split(",") if d.strip()]
        if parsed:
            base = base.filter(AppUsage.device_id.in_(parsed))
    elif device_id:
        base = base.filter(AppUsage.device_id == device_id)
    return base


@router.get("/{family_id}/usage/apps", response_model=UsageAppsResponse)
def list_family_usage_apps(
    family_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    skip: int = Query(0, ge=0),
    limit: int = Query(25, ge=1, le=200),
    device_id: str | None = None,
    device_ids: str | None = None,
    child_user_id: str | None = None,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    sort_by: str = Query("total_seconds", pattern="^(process_name|total_seconds|sessions)$"),
    sort_order: str = Query("desc", pattern="^(asc|desc)$"),
    q: str | None = None,
):
    family = get_family(db, family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")

    member_ids = {m.user_id for m in family.members}
    if current_user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    base = db.query(AppUsage).join(Device).filter(Device.family_id == family_id)
    base = _apply_usage_scope_filters(base, device_id=device_id, device_ids=device_ids, child_user_id=child_user_id)
    if from_date:
        base = base.filter(AppUsage.started_at >= from_date)
    if to_date:
        base = base.filter(AppUsage.started_at <= to_date)
    if q:
        base = base.filter(AppUsage.process_name.ilike(f"%{q}%"))

    total = int(base.with_entities(func.count(func.distinct(AppUsage.process_name))).scalar() or 0)

    query = (
        base.group_by(AppUsage.process_name)
        .with_entities(
            AppUsage.process_name,
            func.coalesce(func.sum(AppUsage.duration_seconds), 0).label("total_seconds"),
            func.count(AppUsage.id).label("sessions"),
        )
    )

    sort_column = {
        "process_name": AppUsage.process_name,
        "total_seconds": func.sum(AppUsage.duration_seconds),
        "sessions": func.count(AppUsage.id),
    }.get(sort_by, func.sum(AppUsage.duration_seconds))
    query = query.order_by(desc(sort_column) if sort_order == "desc" else asc(sort_column))

    rows = query.offset(skip).limit(limit).all()

    return {
        "items": [
            {
                "process_name": r.process_name,
                "total_seconds": int(r.total_seconds),
                "sessions": int(r.sessions),
            }
            for r in rows
        ],
        "total": total,
    }


@router.get("/{family_id}/usage/summary", response_model=UsageSummary)
def get_family_usage_summary(
    family_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    device_id: str | None = None,
    device_ids: str | None = None,
    child_user_id: str | None = None,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
):
    family = get_family(db, family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")

    member_ids = {m.user_id for m in family.members}
    if current_user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    base = db.query(AppUsage).join(Device).filter(Device.family_id == family_id)
    base = _apply_usage_scope_filters(base, device_id=device_id, device_ids=device_ids, child_user_id=child_user_id)
    if from_date:
        base = base.filter(AppUsage.started_at >= from_date)
    if to_date:
        base = base.filter(AppUsage.started_at <= to_date)

    total_seconds = int(base.with_entities(func.coalesce(func.sum(AppUsage.duration_seconds), 0)).scalar() or 0)
    total_sessions = int(base.with_entities(func.count(AppUsage.id)).scalar() or 0)

    top_apps = (
        base.group_by(AppUsage.process_name)
        .order_by(func.sum(AppUsage.duration_seconds).desc())
        .with_entities(
            AppUsage.process_name,
            func.coalesce(func.sum(AppUsage.duration_seconds), 0).label("total_seconds"),
            func.count(AppUsage.id).label("sessions"),
        )
        .limit(10)
        .all()
    )

    daily_totals = (
        base.group_by(func.date(AppUsage.started_at))
        .order_by(func.date(AppUsage.started_at))
        .with_entities(
            func.date(AppUsage.started_at).label("date"),
            func.coalesce(func.sum(AppUsage.duration_seconds), 0).label("total_seconds"),
        )
        .all()
    )

    device_totals = (
        base.group_by(AppUsage.device_id)
        .order_by(func.sum(AppUsage.duration_seconds).desc())
        .with_entities(
            AppUsage.device_id,
            func.coalesce(func.sum(AppUsage.duration_seconds), 0).label("total_seconds"),
            func.count(AppUsage.id).label("sessions"),
        )
        .all()
    )

    device_names = {d.id: d.name for d in family.devices}

    return {
        "total_seconds": total_seconds,
        "total_sessions": total_sessions,
        "top_apps": [
            {"process_name": r.process_name, "total_seconds": int(r.total_seconds), "sessions": int(r.sessions)}
            for r in top_apps
        ],
        "daily_totals": [
            {"date": str(r.date), "total_seconds": int(r.total_seconds)} for r in daily_totals
        ],
        "device_totals": [
            {
                "device_id": r.device_id,
                "device_name": device_names.get(r.device_id, "Unknown"),
                "total_seconds": int(r.total_seconds),
                "sessions": int(r.sessions),
            }
            for r in device_totals
        ],
    }


class FamilyUpdate(BaseModel):
    name: str


class ChildCreate(BaseModel):
    name: str
    role: Literal["child", "teen", "elder"] = "child"


@router.put("/{family_id}", response_model=FamilyOut)
def rename_family(
    family_id: str,
    payload: FamilyUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    family = get_family(db, family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
    member_ids = {m.user_id for m in family.members}
    if current_user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    return update_family(db, family, payload.name)


@router.post("/{family_id}/children", status_code=status.HTTP_201_CREATED)
def add_child(
    family_id: str,
    payload: ChildCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    family = get_family(db, family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
    member_ids = {m.user_id for m in family.members}
    if current_user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    child = create_child_user(db, payload.name)
    member = add_family_member(db, family, child, payload.role)
    return {
        "id": member.id,
        "user_id": child.id,
        "role": member.role,
        "name": child.name,
        "email": child.email,
    }

