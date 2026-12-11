from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import asc, desc, func, or_
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.api.v1.devices import default_settings_for_role, normalize_screen_time
from app.crud import (
    add_family_member,
    create_child_user,
    create_family,
    create_user,
    get_family,
    list_user_families,
    update_family,
)
from app.db.models import (
    AppUsage,
    Device,
    FamilyMember,
    FamilyPlace,
    PolicyProfile,
    PushSubscription,
    TimeRequest,
    User,
)
from app.schemas import (
    FamilyCreate,
    FamilyLocationSettingsOut,
    FamilyLocationSettingsUpdate,
    FamilyMemberLocationSharingOut,
    FamilyMemberLocationSharingUpdate,
    FamilyOut,
    FamilyPlaceCreate,
    FamilyPlaceOut,
    FamilyPlaceUpdate,
    LocationHistoryResponse,
    PolicyProfileCreate,
    PolicyProfileOut,
    PolicyProfileUpdate,
    TimeRequestOut,
    UsageAppsResponse,
    UsageEntriesResponse,
    UsageSummary,
    WebFilteringSettings,
)
from app.services.geofencing import resolve_effective_places
from app.services.location_history import (
    PrecisionFilter,
    build_device_location_history,
    classify_precision,
    format_utc_iso,
    get_latest_location,
    prune_family_location_history,
)
from app.services.policy_profiles import (
    ensure_default_profiles,
    ensure_device_policy_row,
    merge_profile_and_device_web_rules,
    normalize_shared_web_rules,
    serialize_profile,
)


def _last_location(db: Session, device: Device) -> dict | None:
    latest = get_latest_location(db, device.id)
    if not latest:
        return None
    return {
        "latitude": latest.latitude,
        "longitude": latest.longitude,
        "updated_at": format_utc_iso(latest.timestamp),
        "source": latest.source,
        "precision": latest.precision or classify_precision(latest.source, latest.accuracy_meters),
        "accuracy_meters": latest.accuracy_meters,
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
        "location_history_retention_days": family.location_history_retention_days,
        "members": [
            {
                "id": m.id,
                "user_id": m.user_id,
                "role": m.role,
                "name": m.user.name,
                "email": m.user.email,
                "location_sharing_mode": m.location_sharing_mode or "off",
            }
            for m in family.members
        ],
        "devices": [
            {
                "id": d.id,
                "name": d.name,
                "platform": d.platform,
                "app_version": d.app_version,
                "child_user_id": d.child_user_id,
                "policy_profile_id": d.policy_profile_id,
                "policy_profile_name": d.policy_profile.name if d.policy_profile else None,
                "is_paired": bool(d.access_token_hash),
                "last_check_in": d.last_check_in.isoformat() if d.last_check_in else None,
                "protection_status": d.protection_status,
                "internet_paused": (
                    st := normalize_screen_time(d.policy.screen_time if d.policy else None)
                ).internet_paused,
                "pause_until": f"{st.pause_until.isoformat()}Z" if st.pause_until else None,
                "active_time_grants": [
                    {
                        **g.model_dump(mode="json"),
                        "granted_at": g.granted_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "expires_at": g.expires_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    }
                    for g in st.time_grants
                ],
                "last_location": _last_location(db, d),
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
                AppUsage.display_name.ilike(like),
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
                "display_name": r.display_name,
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
        base = base.filter(
            or_(
                AppUsage.process_name.ilike(f"%{q}%"),
                AppUsage.display_name.ilike(f"%{q}%"),
            )
        )

    total = int(base.with_entities(func.count(func.distinct(AppUsage.process_name))).scalar() or 0)

    query = (
        base.group_by(AppUsage.process_name)
        .with_entities(
            AppUsage.process_name,
            func.max(AppUsage.display_name).label("display_name"),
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
                "display_name": r.display_name,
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


class FamilyParentCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)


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
        "location_sharing_mode": member.location_sharing_mode or "off",
    }


def _require_family_member(db: Session, family_id: str, user_id: str):
    family = get_family(db, family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
    if user_id not in {m.user_id for m in family.members}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    return family


def _require_family_parent(db: Session, family_id: str, user_id: str):
    family = get_family(db, family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
    if not any(m.user_id == user_id and m.role == "parent" for m in family.members):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only family parents/admins can manage parent accounts",
        )
    return family


@router.post("/{family_id}/parents", status_code=status.HTTP_201_CREATED)
def add_parent(
    family_id: str,
    payload: FamilyParentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    family = _require_family_parent(db, family_id, current_user.id)

    clean_name = payload.name.strip()
    if not clean_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Name is required")

    normalized_email = str(payload.email).strip().lower()
    existing_user = db.query(User).filter(func.lower(User.email) == normalized_email).first()
    if existing_user:
        already_member = any(m.user_id == existing_user.id for m in family.members)
        if already_member:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This email is already a member of this family",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists",
        )

    user = create_user(db, normalized_email, payload.password, clean_name)
    member = add_family_member(db, family, user, "parent")
    return {
        "id": member.id,
        "user_id": user.id,
        "role": member.role,
        "name": user.name,
        "email": user.email,
        "location_sharing_mode": member.location_sharing_mode or "off",
    }


@router.delete("/{family_id}/parents/{member_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_parent(
    family_id: str,
    member_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    family = _require_family_parent(db, family_id, current_user.id)

    member = next((m for m in family.members if m.id == member_id and m.role == "parent"), None)
    if not member:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent member not found")
    if member.user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot remove your own parent account",
        )

    parent_count = sum(1 for m in family.members if m.role == "parent")
    if parent_count <= 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A family must have at least one parent/admin",
        )

    target_user_id = member.user_id
    db.delete(member)
    db.flush()

    remaining_memberships = db.query(FamilyMember).filter(FamilyMember.user_id == target_user_id).count()
    assigned_devices = db.query(Device).filter(Device.child_user_id == target_user_id).count()
    if remaining_memberships == 0 and assigned_devices == 0:
        db.query(PushSubscription).filter(PushSubscription.user_id == target_user_id).delete()
        target_user = db.query(User).filter(User.id == target_user_id).first()
        if target_user:
            db.delete(target_user)

    db.commit()
    return None


@router.put("/{family_id}/members/{member_id}/location-sharing", response_model=FamilyMemberLocationSharingOut)
def update_member_location_sharing(
    family_id: str,
    member_id: str,
    payload: FamilyMemberLocationSharingUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    family = _require_family_parent(db, family_id, current_user.id)
    member = next((m for m in family.members if m.id == member_id), None)
    if not member:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family member not found")

    member.location_sharing_mode = payload.location_sharing_mode
    db.commit()
    db.refresh(member)
    return FamilyMemberLocationSharingOut(
        id=member.id,
        user_id=member.user_id,
        location_sharing_mode=member.location_sharing_mode,
    )


@router.get("/{family_id}/profiles", response_model=list[PolicyProfileOut])
def list_family_profiles(
    family_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_family_member(db, family_id, current_user.id)
    profiles = ensure_default_profiles(db, family_id)
    return [serialize_profile(p) for p in profiles]


@router.post("/{family_id}/profiles", response_model=PolicyProfileOut, status_code=status.HTTP_201_CREATED)
def create_family_profile(
    family_id: str,
    payload: PolicyProfileCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_family_member(db, family_id, current_user.id)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Profile name is required")

    wf_data = payload.web_filtering.model_dump()
    web_rules_data = normalize_shared_web_rules(payload.web_rules)
    source_device: Device | None = None

    if payload.copy_from_device_id:
        source_device = (
            db.query(Device)
            .filter(Device.id == payload.copy_from_device_id, Device.family_id == family_id)
            .first()
        )
        if not source_device:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source device not found")
        if source_device.policy:
            wf_data = WebFilteringSettings(**(source_device.policy.web_filtering or {})).model_dump()
            raw_device_web = list(source_device.policy.web_rules or []) + [
                {"host": r.get("target") or "", "action": r.get("action") or "block", "details": r.get("details") or {}}
                for r in (source_device.policy.rules or [])
                if r.get("type") == "web"
            ]
            web_rules_data = normalize_shared_web_rules(raw_device_web)
        elif source_device.policy_profile:
            wf_data = WebFilteringSettings(**(source_device.policy_profile.web_filtering or {})).model_dump()
            web_rules_data = normalize_shared_web_rules(source_device.policy_profile.web_rules)

    profile = PolicyProfile(
        family_id=family_id,
        name=name,
        description=(payload.description or "").strip() or None,
        web_filtering=wf_data,
        web_rules=web_rules_data,
    )
    db.add(profile)
    db.flush()

    if source_device is not None:
        source_device.policy_profile_id = profile.id
        wf_def, ml_def = default_settings_for_role(None)
        policy = ensure_device_policy_row(db, source_device, ml_def.model_dump(), wf_def.model_dump())
        # Move web rules cleanly into the new profile so they don't linger as redundant overrides.
        policy.rules = [r for r in (policy.rules or []) if r.get("type") != "web"]
        policy.web_rules = []
        policy.override_shared_web_filtering = False
        policy.version += 1

    db.commit()
    db.refresh(profile)
    return serialize_profile(profile)


@router.put("/{family_id}/profiles/{profile_id}", response_model=PolicyProfileOut)
def update_family_profile(
    family_id: str,
    profile_id: str,
    payload: PolicyProfileUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_family_member(db, family_id, current_user.id)
    profile = (
        db.query(PolicyProfile)
        .filter(PolicyProfile.id == profile_id, PolicyProfile.family_id == family_id)
        .first()
    )
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Shared profile not found")

    if payload.name is not None:
        trimmed = payload.name.strip()
        if not trimmed:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Profile name cannot be empty")
        profile.name = trimmed
    if payload.description is not None:
        profile.description = payload.description.strip() or None
    if payload.web_filtering is not None:
        profile.web_filtering = payload.web_filtering.model_dump()
    if payload.web_rules is not None:
        profile.web_rules = normalize_shared_web_rules(payload.web_rules)

    wf_def, ml_def = default_settings_for_role(None)
    for dev in list(profile.devices):
        policy = ensure_device_policy_row(db, dev, ml_def.model_dump(), wf_def.model_dump())
        policy.version += 1

    db.commit()
    db.refresh(profile)
    return serialize_profile(profile)


@router.delete("/{family_id}/profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_family_profile(
    family_id: str,
    profile_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _require_family_member(db, family_id, current_user.id)
    profile = (
        db.query(PolicyProfile)
        .filter(PolicyProfile.id == profile_id, PolicyProfile.family_id == family_id)
        .first()
    )
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Shared profile not found")

    wf_def, ml_def = default_settings_for_role(None)
    for dev in list(profile.devices):
        policy = ensure_device_policy_row(db, dev, ml_def.model_dump(), wf_def.model_dump())
        # Preserve the active Web Safety configuration and shared rules onto unlinked devices.
        if not policy.override_shared_web_filtering:
            policy.web_filtering = WebFilteringSettings(**(profile.web_filtering or {})).model_dump()
        merged_rules, merged_web = merge_profile_and_device_web_rules(
            profile.web_rules,
            policy.rules,
            policy.web_rules,
        )
        policy.rules = merged_rules
        policy.web_rules = merged_web
        policy.override_shared_web_filtering = False
        policy.version += 1
        dev.policy_profile_id = None

    db.flush()
    db.delete(profile)
    db.commit()
    return None


def _assigned_device_ids_for_place(place: FamilyPlace, family) -> list[str]:
    explicit = set(place.device_ids or [])
    result: list[str] = []
    for dev in family.devices:
        is_mobile = (dev.platform or "").lower() != "windows"
        if (place.apply_to_all_mobile and is_mobile) or (dev.id in explicit):
            result.append(dev.id)
    return result


def _serialize_family_place(place: FamilyPlace, family) -> FamilyPlaceOut:
    valid_ids = {d.id for d in family.devices}
    explicit = [did for did in (place.device_ids or []) if did in valid_ids]
    return FamilyPlaceOut(
        id=place.id,
        family_id=place.family_id,
        name=place.name,
        latitude=place.latitude,
        longitude=place.longitude,
        radius_meters=place.radius_meters,
        notify_on_enter=place.notify_on_enter,
        notify_on_exit=place.notify_on_exit,
        apply_to_all_mobile=place.apply_to_all_mobile,
        device_ids=explicit,
        assigned_device_ids=_assigned_device_ids_for_place(place, family),
        updated_at=place.updated_at,
    )


def _bump_policy_versions_for_devices(family, device_ids: set[str]) -> None:
    for dev in family.devices:
        if dev.id in device_ids and dev.policy is not None:
            dev.policy.version += 1


def _validate_family_device_ids(family, device_ids: list[str]) -> list[str]:
    valid_ids = {d.id for d in family.devices}
    deduped: list[str] = []
    for did in device_ids:
        if did not in valid_ids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="One or more selected devices do not belong to this family",
            )
        if did not in deduped:
            deduped.append(did)
    return deduped


@router.get("/{family_id}/places", response_model=list[FamilyPlaceOut])
def list_family_places(
    family_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    family = _require_family_member(db, family_id, current_user.id)
    places = (
        db.query(FamilyPlace)
        .filter(FamilyPlace.family_id == family_id)
        .order_by(FamilyPlace.created_at.asc())
        .all()
    )
    return [_serialize_family_place(place, family) for place in places]


@router.post("/{family_id}/places", response_model=FamilyPlaceOut, status_code=status.HTTP_201_CREATED)
def create_family_place(
    family_id: str,
    payload: FamilyPlaceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    family = _require_family_member(db, family_id, current_user.id)
    clean_name = payload.name.strip()
    if not clean_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Place name is required")
    validated_device_ids = _validate_family_device_ids(family, payload.device_ids)

    place = FamilyPlace(
        family_id=family_id,
        name=clean_name,
        latitude=payload.latitude,
        longitude=payload.longitude,
        radius_meters=payload.radius_meters,
        notify_on_enter=payload.notify_on_enter,
        notify_on_exit=payload.notify_on_exit,
        apply_to_all_mobile=payload.apply_to_all_mobile,
        device_ids=validated_device_ids,
    )
    db.add(place)
    db.flush()
    _bump_policy_versions_for_devices(family, set(_assigned_device_ids_for_place(place, family)))
    db.commit()
    db.refresh(place)
    return _serialize_family_place(place, family)


@router.put("/{family_id}/places/{place_id}", response_model=FamilyPlaceOut)
def update_family_place(
    family_id: str,
    place_id: str,
    payload: FamilyPlaceUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    family = _require_family_member(db, family_id, current_user.id)
    place = (
        db.query(FamilyPlace)
        .filter(FamilyPlace.id == place_id, FamilyPlace.family_id == family_id)
        .first()
    )
    if not place:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Saved place not found")

    affected = set(_assigned_device_ids_for_place(place, family))

    if payload.name is not None:
        clean_name = payload.name.strip()
        if not clean_name:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Place name is required")
        place.name = clean_name
    if payload.latitude is not None:
        place.latitude = payload.latitude
    if payload.longitude is not None:
        place.longitude = payload.longitude
    if payload.radius_meters is not None:
        place.radius_meters = payload.radius_meters
    if payload.notify_on_enter is not None:
        place.notify_on_enter = payload.notify_on_enter
    if payload.notify_on_exit is not None:
        place.notify_on_exit = payload.notify_on_exit
    if payload.apply_to_all_mobile is not None:
        place.apply_to_all_mobile = payload.apply_to_all_mobile
    if payload.device_ids is not None:
        place.device_ids = _validate_family_device_ids(family, payload.device_ids)

    affected.update(_assigned_device_ids_for_place(place, family))
    _bump_policy_versions_for_devices(family, affected)
    db.commit()
    db.refresh(place)
    return _serialize_family_place(place, family)


@router.delete("/{family_id}/places/{place_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_family_place(
    family_id: str,
    place_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    family = _require_family_member(db, family_id, current_user.id)
    place = (
        db.query(FamilyPlace)
        .filter(FamilyPlace.id == place_id, FamilyPlace.family_id == family_id)
        .first()
    )
    if not place:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Saved place not found")

    affected = set(_assigned_device_ids_for_place(place, family))
    db.delete(place)
    _bump_policy_versions_for_devices(family, affected)
    db.commit()
    return None


@router.get("/{family_id}/locations/history", response_model=LocationHistoryResponse)
def get_family_location_history(
    family_id: str,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    device_ids: str | None = None,
    precision: PrecisionFilter = Query("all"),
    include_geoip: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.db.models import Location, utc_now

    family = _require_family_member(db, family_id, current_user.id)
    now = utc_now()
    start_dt = (
        from_date.astimezone(UTC).replace(tzinfo=None)
        if (from_date and from_date.tzinfo)
        else (from_date or (now - timedelta(hours=24)))
    )
    end_dt = (
        to_date.astimezone(UTC).replace(tzinfo=None)
        if (to_date and to_date.tzinfo)
        else (to_date or now)
    )

    if device_ids:
        requested_ids = {d.strip() for d in device_ids.split(",") if d.strip()}
        target_devices = [d for d in family.devices if d.id in requested_ids]
    else:
        mobile = [d for d in family.devices if (d.platform or "").lower() != "windows"]
        target_devices = mobile if mobile else list(family.devices)

    member_name_by_id = {m.user_id: (m.user.name if m.user else None) for m in family.members}

    device_histories = []
    all_places = []
    seen_place_ids: set[str] = set()

    for dev in target_devices:
        places = resolve_effective_places(dev)
        for p in places:
            if p.id not in seen_place_ids:
                seen_place_ids.add(p.id)
                all_places.append(p)

        rows = (
            db.query(Location)
            .filter(
                Location.device_id == dev.id,
                Location.timestamp >= start_dt,
                Location.timestamp <= end_dt,
            )
            .order_by(Location.timestamp.asc())
            .all()
        )
        person_name = member_name_by_id.get(dev.child_user_id) if dev.child_user_id else None
        device_histories.append(
            build_device_location_history(
                device=dev,
                rows=rows,
                places=places,
                person_name=person_name,
                precision_filter=precision,
                include_geoip=include_geoip,
            )
        )

    return LocationHistoryResponse(
        retention_days=family.location_history_retention_days,
        from_date=format_utc_iso(start_dt),
        to_date=format_utc_iso(end_dt),
        devices=device_histories,
        places=all_places,
    )


@router.put("/{family_id}/location-settings", response_model=FamilyLocationSettingsOut)
def update_family_location_settings(
    family_id: str,
    payload: FamilyLocationSettingsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.db.models import utc_now

    family = _require_family_parent(db, family_id, current_user.id)
    family.location_history_retention_days = payload.retention_days

    if payload.retention_days == 0:
        prune_family_location_history(db, family, keep_latest_only=True)
    elif payload.retention_days is not None and payload.retention_days > 0:
        cutoff = utc_now() - timedelta(days=payload.retention_days)
        prune_family_location_history(db, family, before_date=cutoff)

    db.commit()
    return FamilyLocationSettingsOut(retention_days=family.location_history_retention_days)


@router.delete("/{family_id}/locations/history")
def clear_family_location_history(
    family_id: str,
    device_id: str | None = None,
    before_date: datetime | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    family = _require_family_parent(db, family_id, current_user.id)
    if device_id and all(d.id != device_id for d in family.devices):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found in family")

    before_naive = (
        before_date.astimezone(UTC).replace(tzinfo=None)
        if (before_date and before_date.tzinfo)
        else before_date
    )
    deleted = prune_family_location_history(
        db,
        family,
        device_id=device_id,
        before_date=before_naive,
        keep_latest_only=(before_naive is None),
    )
    db.commit()
    return {"deleted": deleted}


@router.get("/{family_id}/time-requests", response_model=list[TimeRequestOut])
def list_family_time_requests(
    family_id: str,
    status_filter: Literal["pending", "all"] = Query("pending", alias="status"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    family = get_family(db, family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
    member_ids = {m.user_id for m in family.members}
    if current_user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    query = db.query(TimeRequest).filter(TimeRequest.family_id == family_id)
    if status_filter == "pending":
        query = query.filter(TimeRequest.status == "pending")
    rows = query.order_by(desc(TimeRequest.created_at)).limit(50).all()
    device_names = {d.id: d.name for d in family.devices}
    return [
        TimeRequestOut(
            id=r.id,
            device_id=r.device_id,
            device_name=device_names.get(r.device_id),
            family_id=r.family_id,
            scope=r.scope,
            target=r.target,
            requested_minutes=r.requested_minutes,
            granted_minutes=r.granted_minutes,
            reason=r.reason,
            status=r.status,
            parent_note=r.parent_note,
            created_at=r.created_at,
            resolved_at=r.resolved_at,
            resolved_by_user_id=r.resolved_by_user_id,
        )
        for r in rows
    ]


