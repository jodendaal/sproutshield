import re
import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_device, get_current_user, get_db
from app.core.config import settings
from app.core.geoip import geoip_service
from app.core.notifications import AlertNotification, notification_service
from app.core.security import create_access_token, get_password_hash
from app.crud import get_family, update_device_child
from app.db.models import Device, User, utc_now
from app.schemas import (
    AlertPayload,
    AppUsageAggregate,
    AppUsagePayload,
    DeviceTriageRequest,
    DeviceTriageResponse,
    MlSettings,
    Policy,
)
from app.services.llm import LLMError, LLMNotConfiguredError, triage_screen_content

router = APIRouter(prefix="/devices", tags=["devices"])


def _derive_typed_rules(rules: list[dict]) -> tuple[list[dict], list[dict]]:
    """Convert legacy generic rules into typed app_rules/web_rules for agents."""
    app_rules: list[dict] = []
    web_rules: list[dict] = []
    for rule in rules or []:
        target = rule.get("target") or ""
        action = rule.get("action") or "block"
        details = rule.get("details") or {}
        if rule.get("type") == "app":
            app_rules.append(
                {"name": target, "executable": target, "action": action, "details": details}
            )
        elif rule.get("type") == "web":
            web_rules.append({"host": target, "action": action, "details": details})
    return app_rules, web_rules


class PairingCodeRequest(BaseModel):
    family_id: str
    name: str = Field(..., min_length=1, max_length=100)
    platform: str = "android"
    child_user_id: str | None = None


class PairingCodeResponse(BaseModel):
    pairing_code: str
    name: str
    expires_at: datetime


class PairDeviceRequest(BaseModel):
    pairing_code: str = Field(..., min_length=6, max_length=16)
    device_name: str = Field(..., min_length=1, max_length=100)


class PairDeviceResponse(BaseModel):
    device_id: str
    access_token: str
    family_id: str


class LocationUpdate(BaseModel):
    latitude: float
    longitude: float


def _generate_pairing_code() -> str:
    return secrets.token_hex(3).upper()


@router.post("/pairing-code", response_model=PairingCodeResponse, status_code=status.HTTP_201_CREATED)
def generate_pairing_code(
    payload: PairingCodeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    family = get_family(db, payload.family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")

    member_ids = {m.user_id for m in family.members}
    if current_user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    code = _generate_pairing_code()
    expires_at = utc_now() + timedelta(hours=24)

    child_user_id = payload.child_user_id or None
    if child_user_id is not None and child_user_id not in member_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Child is not a member of this family")

    device = Device(
        family_id=family.id,
        child_user_id=child_user_id,
        name=payload.name,
        platform=payload.platform,
        pairing_code=code,
        pairing_code_expires_at=expires_at,
    )
    db.add(device)
    db.commit()

    return {"pairing_code": code, "name": device.name, "expires_at": expires_at}


@router.post("/pair", response_model=PairDeviceResponse)
def pair_device(payload: PairDeviceRequest, db: Session = Depends(get_db)):
    device = db.query(Device).filter(Device.pairing_code == payload.pairing_code.upper()).first()
    if not device:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invalid pairing code")

    if device.pairing_code_expires_at and device.pairing_code_expires_at < utc_now():
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Pairing code expired")

    if device.access_token_hash:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Device already paired")

    device.name = payload.device_name
    device.pairing_code = None
    device.pairing_code_expires_at = None

    access_token = create_access_token(
        subject=device.id,
        extra_claims={"family_id": device.family_id, "device": True},
    )
    device.access_token_hash = get_password_hash(access_token)

    db.commit()
    db.refresh(device)

    return {"device_id": device.id, "access_token": access_token, "family_id": device.family_id}


@router.get("/{device_id}/location")
def get_location(device_id: str, device: Device = Depends(get_current_device)):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    latest = device.locations[-1] if device.locations else None
    if not latest:
        return {"latitude": 0.0, "longitude": 0.0, "updated_at": None}
    return {
        "latitude": latest.latitude,
        "longitude": latest.longitude,
        "updated_at": latest.timestamp.isoformat(),
    }


@router.post("/{device_id}/location")
def update_location(
    device_id: str,
    payload: LocationUpdate,
    request: Request,
    device: Device = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    from app.db.models import Location

    if payload.latitude == 0.0 and payload.longitude == 0.0:
        if not geoip_service.should_lookup_for_device(device.id):
            return {"received": True, "source": "throttled"}

        ip_loc = geoip_service.resolve_for_request(request, device.id)
        if ip_loc is None:
            return {"received": True, "source": "none"}

        location = Location(device_id=device.id, latitude=ip_loc.latitude, longitude=ip_loc.longitude)
        db.add(location)
        db.commit()
        return {"received": True, "source": ip_loc.source}

    location = Location(device_id=device.id, latitude=payload.latitude, longitude=payload.longitude)
    db.add(location)
    db.commit()
    return {"received": True, "source": "device"}


@router.get("/{device_id}/policy", response_model=Policy)
def get_policy(device_id: str, device: Device = Depends(get_current_device)):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    policy = device.policy
    if not policy:
        return Policy(version=1)

    derived_app_rules, derived_web_rules = _derive_typed_rules(policy.rules or [])
    app_rules = (policy.app_rules or []) + derived_app_rules
    web_rules = (policy.web_rules or []) + derived_web_rules

    return Policy(
        version=policy.version,
        rules=policy.rules or [],
        app_rules=app_rules,
        web_rules=web_rules,
        time_rules=policy.time_rules or [],
        location_rules=policy.location_rules or [],
        ml_settings=MlSettings(**(policy.ml_settings or {})),
    )


@router.get("/{device_id}/policy/parent", response_model=Policy)
def get_policy_as_parent(
    device_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")

    family = get_family(db, device.family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
    member_ids = {m.user_id for m in family.members}
    if current_user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    policy = device.policy
    if not policy:
        return Policy(version=1)

    derived_app_rules, derived_web_rules = _derive_typed_rules(policy.rules or [])
    app_rules = (policy.app_rules or []) + derived_app_rules
    web_rules = (policy.web_rules or []) + derived_web_rules

    return Policy(
        version=policy.version,
        rules=policy.rules or [],
        app_rules=app_rules,
        web_rules=web_rules,
        time_rules=policy.time_rules or [],
        location_rules=policy.location_rules or [],
        ml_settings=MlSettings(**(policy.ml_settings or {})),
    )


@router.put("/{device_id}/policy")
def update_policy(
    device_id: str,
    payload: Policy,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")

    family = get_family(db, device.family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
    member_ids = {m.user_id for m in family.members}
    if current_user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    from app.db.models import Policy as PolicyModel

    policy = device.policy
    if not policy:
        policy = PolicyModel(device_id=device.id, version=1)
        db.add(policy)
        db.flush()

    policy.version += 1
    policy.rules = [
        {"type": rule.type, "action": rule.action, "target": rule.target, "details": rule.details}
        for rule in payload.rules
    ]
    derived_app_rules, derived_web_rules = _derive_typed_rules(policy.rules)
    policy.app_rules = (payload.app_rules or []) + derived_app_rules
    policy.web_rules = (payload.web_rules or []) + derived_web_rules
    policy.time_rules = payload.time_rules or []
    policy.location_rules = payload.location_rules or []
    policy.ml_settings = payload.ml_settings.model_dump() if payload.ml_settings else {}

    db.commit()
    return {"version": policy.version}


@router.post("/{device_id}/alerts", status_code=status.HTTP_201_CREATED)
def ingest_alert(
    device_id: str,
    payload: AlertPayload,
    background_tasks: BackgroundTasks,
    device: Device = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    from app.db.models import Alert

    app_name = payload.app_name
    if not app_name:
        m = re.search(r"\bdetected in\s+([^\s]+)", payload.summary, re.IGNORECASE)
        if m:
            app_name = m.group(1).rstrip(".,;:")

    alert = Alert(
        family_id=device.family_id,
        device_id=device.id,
        category=payload.category,
        severity=payload.severity,
        summary=payload.summary,
        app_name=app_name,
        details=payload.details,
        confidence=payload.confidence,
    )
    db.add(alert)
    db.commit()
    db.refresh(alert)

    background_tasks.add_task(
        notification_service.notify_alert,
        AlertNotification(
            alert_id=alert.id,
            device_id=device.id,
            device_name=device.name,
            category=alert.category,
            severity=alert.severity,
            summary=alert.summary,
            confidence=alert.confidence,
        ),
    )

    return {"id": alert.id, "received": True}


@router.post("/{device_id}/triage", response_model=DeviceTriageResponse)
async def triage_device_content(
    device_id: str,
    payload: DeviceTriageRequest,
    background_tasks: BackgroundTasks,
    device: Device = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    if not settings.llm_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="LLM triage is not enabled on this server",
        )

    policy_ml = MlSettings(**(device.policy.ml_settings or {})) if device.policy else MlSettings()
    if not policy_ml.llm_analysis_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="LLM analysis is disabled in this device's policy",
        )

    try:
        verdict = await triage_screen_content(
            text=payload.text,
            source=payload.source,
            domain=payload.domain,
            local_category=payload.local_category,
            local_severity=payload.local_severity,
            local_confidence=payload.local_confidence,
        )
    except LLMNotConfiguredError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    from app.db.models import Alert

    should_create = verdict["should_alert"] and verdict["severity"] in {"review", "high"}
    if not should_create and not policy_ml.llm_suppress_false_positives:
        if (
            payload.local_severity in {"review", "high"}
            and (payload.local_confidence or 0.0) >= policy_ml.risk_threshold
        ):
            should_create = True
            verdict["category"] = payload.local_category or verdict["category"]
            verdict["severity"] = payload.local_severity
            verdict["confidence"] = payload.local_confidence or verdict["confidence"]
            domain_suffix = f" on {payload.domain}" if payload.domain else ""
            verdict["parent_summary"] = (
                f"{verdict['category'].replace('_', ' ').capitalize()} detected in {payload.source}{domain_suffix}"
            )

    if not should_create:
        return DeviceTriageResponse(
            triaged=True,
            alert_created=False,
            suppressed=True,
            category=verdict["category"],
            severity=verdict["severity"],
            confidence=verdict["confidence"],
        )

    detail_parts = [
        f"LLM triage ({verdict['model']})",
        f"severity: {verdict['severity']}",
        f"confidence: {verdict['confidence'] * 100:.1f}%",
    ]
    if payload.domain:
        detail_parts.append(f"domain: {payload.domain}")
    if payload.fingerprint:
        detail_parts.append(f"fingerprint: {payload.fingerprint}")

    alert = Alert(
        family_id=device.family_id,
        device_id=device.id,
        category=verdict["category"],
        severity=verdict["severity"],
        summary=verdict["parent_summary"],
        app_name=payload.source,
        details=", ".join(detail_parts),
        confidence=verdict["confidence"],
    )
    db.add(alert)
    db.commit()
    db.refresh(alert)

    background_tasks.add_task(
        notification_service.notify_alert,
        AlertNotification(
            alert_id=alert.id,
            device_id=device.id,
            device_name=device.name,
            category=alert.category,
            severity=alert.severity,
            summary=alert.summary,
            confidence=alert.confidence,
        ),
    )

    return DeviceTriageResponse(
        triaged=True,
        alert_created=True,
        suppressed=False,
        alert_id=alert.id,
        category=alert.category,
        severity=alert.severity,
        confidence=alert.confidence,
    )


@router.post("/{device_id}/check-in")
def check_in(
    device_id: str,
    request: Request,
    device: Device = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    now = utc_now()
    device.last_check_in = now

    reported_version = (request.headers.get("X-SproutShield-Version") or "").strip().lstrip("vV")
    if reported_version:
        device.app_version = reported_version[:32]

    latest = device.locations[-1] if device.locations else None
    has_recent_location = (
        latest is not None
        and (now - latest.timestamp).total_seconds() < settings.ip_geo_min_interval_seconds
    )
    if not has_recent_location and geoip_service.should_lookup_for_device(device.id):
        ip_loc = geoip_service.resolve_for_request(request, device.id)
        if ip_loc is not None:
            from app.db.models import Location

            db.add(Location(device_id=device.id, latitude=ip_loc.latitude, longitude=ip_loc.longitude))

    db.commit()
    return {"received": True}


@router.delete("/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_device(
    device_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")

    family = get_family(db, device.family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
    member_ids = {m.user_id for m in family.members}
    if current_user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    db.delete(device)
    db.commit()
    return None


@router.post("/{device_id}/usage", status_code=status.HTTP_201_CREATED)
def ingest_app_usage(
    device_id: str,
    payload: AppUsagePayload,
    device: Device = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    from app.db.models import AppUsage

    for entry in payload.entries:
        usage = AppUsage(
            device_id=device.id,
            process_name=entry.process_name,
            window_title=entry.window_title,
            started_at=entry.started_at,
            duration_seconds=entry.duration_seconds,
        )
        db.add(usage)

    db.commit()
    return {"received": True, "count": len(payload.entries)}


@router.get("/{device_id}/usage", response_model=list[AppUsageAggregate])
def get_app_usage(
    device_id: str,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    device: Device = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    from sqlalchemy import func

    from app.db.models import AppUsage

    query = db.query(AppUsage).filter(AppUsage.device_id == device.id)
    if from_date:
        query = query.filter(AppUsage.started_at >= from_date)
    if to_date:
        query = query.filter(AppUsage.started_at <= to_date)

    rows = (
        query.group_by(AppUsage.process_name)
        .order_by(func.sum(AppUsage.duration_seconds).desc())
        .with_entities(
            AppUsage.process_name,
            func.coalesce(func.sum(AppUsage.duration_seconds), 0).label("total_seconds"),
            func.count(AppUsage.id).label("sessions"),
        )
        .all()
    )

    return [
        AppUsageAggregate(process_name=r.process_name, total_seconds=int(r.total_seconds), sessions=int(r.sessions))
        for r in rows
    ]


@router.get("/{device_id}/usage/parent", response_model=list[AppUsageAggregate])
def get_app_usage_as_parent(
    device_id: str,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")

    family = get_family(db, device.family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
    member_ids = {m.user_id for m in family.members}
    if current_user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    from sqlalchemy import func

    from app.db.models import AppUsage

    query = db.query(AppUsage).filter(AppUsage.device_id == device.id)
    if from_date:
        query = query.filter(AppUsage.started_at >= from_date)
    if to_date:
        query = query.filter(AppUsage.started_at <= to_date)

    rows = (
        query.group_by(AppUsage.process_name)
        .order_by(func.sum(AppUsage.duration_seconds).desc())
        .with_entities(
            AppUsage.process_name,
            func.coalesce(func.sum(AppUsage.duration_seconds), 0).label("total_seconds"),
            func.count(AppUsage.id).label("sessions"),
        )
        .all()
    )

    return [
        AppUsageAggregate(process_name=r.process_name, total_seconds=int(r.total_seconds), sessions=int(r.sessions))
        for r in rows
    ]


class AssignChildRequest(BaseModel):
    child_user_id: str | None = None


@router.put("/{device_id}/child")
def assign_child_to_device(
    device_id: str,
    payload: AssignChildRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")

    family = get_family(db, device.family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
    member_ids = {m.user_id for m in family.members}
    if current_user.id not in member_ids:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    if payload.child_user_id:
        child_member = next(
            (m for m in family.members if m.user_id == payload.child_user_id and m.role == "child"), None
        )
        if not child_member:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Child is not a member of this family")

    update_device_child(db, device, payload.child_user_id)
    return {"id": device.id, "child_user_id": device.child_user_id}
