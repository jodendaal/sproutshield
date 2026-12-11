import hashlib
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_device, get_current_user, get_db, record_device_contact
from app.core.config import settings
from app.core.geoip import geoip_service
from app.core.notifications import AlertNotification, notification_service
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    pair_rate_limiter,
    sha256_hex,
    validate_device_public_key,
    verify_device_proof,
)
from app.crud import get_family, update_device_child
from app.db.models import Device, FamilyMember, PolicyProfile, TimeRequest, User, utc_now
from app.db.models import Policy as PolicyModel
from app.schemas import (
    AlertPayload,
    AppUsageAggregate,
    AppUsageDaily,
    AppUsageDailyApp,
    AppUsagePayload,
    BonusTimeGrantRequest,
    BonusTimeGrantResponse,
    CategoryRiskSetting,
    CheckInPayload,
    ChildCheckInRequest,
    ChildCheckInResponse,
    DeviceGeofencesUpdate,
    DevicePauseRequest,
    DevicePauseResponse,
    DeviceTriageRequest,
    DeviceTriageResponse,
    FamilyLiveLocationsResponse,
    FamilyMemberLiveLocationOut,
    FamilyMemberLocationDeviceOut,
    LocationHistoryResponse,
    LocationSettings,
    MlSettings,
    Policy,
    PolicyParentOut,
    PolicyUpdatePayload,
    SavedPlace,
    ScreenTimeSettings,
    TimeGrant,
    TimeRequestCreate,
    TimeRequestOut,
    TimeRequestResolveRequest,
    WebFilteringSettings,
)
from app.services.geofencing import (
    evaluate_geofences,
    find_matching_place,
    parse_saved_places,
    resolve_device_actor_name,
    resolve_effective_places,
)
from app.services.llm import (
    LLMError,
    LLMNotConfiguredError,
    LLMOverloadedError,
    LLMUpstreamUnavailableError,
    triage_screen_content,
)
from app.services.location_history import (
    PrecisionFilter,
    build_device_location_history,
    classify_precision,
    enforce_device_location_retention,
    format_utc_iso,
    get_latest_location,
)
from app.services.policy_profiles import (
    ensure_device_policy_row,
    merge_profile_and_device_web_rules,
    serialize_profile,
)
from app.services.training_feedback import record_triage_training_feedback

router = APIRouter(prefix="/devices", tags=["devices"])


def _is_mobile_platform(platform: str | None) -> bool:
    return (platform or "").strip().lower() in {"android", "ios"}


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


def _merge_typed_rules(
    rules: list[dict] | None,
    explicit_app_rules: list[dict] | None,
    explicit_web_rules: list[dict] | None,
) -> tuple[list[dict], list[dict]]:
    """Merge explicit typed rules with rules derived from flat `rules`, deduplicating."""
    derived_app, derived_web = _derive_typed_rules(rules or [])

    merged_app: list[dict] = []
    seen_app: set[tuple[str, str]] = set()
    for rule in (explicit_app_rules or []) + derived_app:
        key_name = str(rule.get("executable") or rule.get("name") or rule.get("target") or "").strip().lower()
        key_action = str(rule.get("action") or "block").strip().lower()
        key = (key_name, key_action)
        if key_name and key in seen_app:
            continue
        if key_name:
            seen_app.add(key)
        merged_app.append(rule)

    merged_web: list[dict] = []
    seen_web: set[tuple[str, str]] = set()
    for rule in (explicit_web_rules or []) + derived_web:
        key_host = str(rule.get("host") or rule.get("target") or rule.get("category") or "").strip().lower()
        key_action = str(rule.get("action") or "block").strip().lower()
        key = (key_host, key_action)
        if key_host and key in seen_web:
            continue
        if key_host:
            seen_web.add(key)
        merged_web.append(rule)

    return merged_app, merged_web


def default_settings_for_role(role: str | None) -> tuple[WebFilteringSettings, MlSettings]:
    """Return initial zero-config web filtering and ML defaults for a family role."""
    normalized = (role or "child").strip().lower()
    if normalized == "elder":
        return (
            WebFilteringSettings(
                enabled=True,
                dns_profile="malware",
                blocked_categories=["malware_phishing"],
                safesearch_enabled=False,
                youtube_restricted_mode="off",
                block_doh_bypass=True,
                friendly_block_alerts=True,
            ),
            MlSettings(
                show_scam_warning_banner=True,
                category_settings={
                    "scams": CategoryRiskSetting(enabled=True, threshold=0.65),
                    "privacy-threats": CategoryRiskSetting(enabled=True, threshold=0.7),
                },
            ),
        )
    return (
        WebFilteringSettings(
            enabled=True,
            dns_profile="family",
            blocked_categories=["adult", "malware_phishing", "gambling"],
            safesearch_enabled=True,
            youtube_restricted_mode="off",
            block_doh_bypass=True,
            friendly_block_alerts=True,
        ),
        MlSettings(),
    )


def _member_role_for_device(db: Session, device: Device) -> str | None:
    if not device.child_user_id:
        return None
    member = (
        db.query(FamilyMember)
        .filter(FamilyMember.family_id == device.family_id, FamilyMember.user_id == device.child_user_id)
        .first()
    )
    return member.role if member else None


def _to_naive_utc(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(UTC).replace(tzinfo=None)
    return dt


def normalize_screen_time(raw: dict | ScreenTimeSettings | None) -> ScreenTimeSettings:
    """Parse ScreenTimeSettings, auto-clear expired pause_until, and prune expired time_grants."""
    if raw is None:
        return ScreenTimeSettings()
    st = raw if isinstance(raw, ScreenTimeSettings) else ScreenTimeSettings(**raw)
    now = utc_now()
    pause_until = _to_naive_utc(st.pause_until) if st.pause_until is not None else None
    internet_paused = st.internet_paused
    if internet_paused and pause_until is not None and pause_until <= now:
        internet_paused = False
        pause_until = None

    active_grants: list[TimeGrant] = []
    for grant in st.time_grants or []:
        g_at = _to_naive_utc(grant.granted_at)
        e_at = _to_naive_utc(grant.expires_at)
        if e_at > now:
            active_grants.append(grant.model_copy(update={"granted_at": g_at, "expires_at": e_at}))

    return st.model_copy(
        update={
            "internet_paused": internet_paused,
            "pause_until": pause_until,
            "time_grants": active_grants,
        }
    )


def dump_screen_time_json(st: ScreenTimeSettings) -> dict:
    """Serialize ScreenTimeSettings for SQLite JSON storage with explicit UTC 'Z' suffix."""
    normalized = normalize_screen_time(st)
    data = normalized.model_dump(mode="json")
    if normalized.pause_until is not None:
        data["pause_until"] = normalized.pause_until.strftime("%Y-%m-%dT%H:%M:%SZ")
    if normalized.time_grants:
        data["time_grants"] = [
            {
                **g.model_dump(mode="json"),
                "granted_at": g.granted_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "expires_at": g.expires_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            for g in normalized.time_grants
        ]
    return data


def _build_time_grant(
    scope: Literal["device", "app", "schedule"],
    target: str | None,
    bonus_minutes: int,
    note: str | None = None,
) -> TimeGrant:
    now = utc_now()
    expires_at = (
        now + timedelta(minutes=bonus_minutes)
        if scope == "schedule"
        else now + timedelta(hours=24)
    )
    cleaned_target = (target or "").strip() or None
    cleaned_note = (note or "").strip() or None
    return TimeGrant(
        id=secrets.token_hex(8),
        scope=scope,
        target=cleaned_target,
        bonus_minutes=bonus_minutes,
        granted_at=now,
        expires_at=expires_at,
        note=cleaned_note,
    )


def _serialize_time_request(req: TimeRequest, device_name: str | None = None) -> TimeRequestOut:
    return TimeRequestOut(
        id=req.id,
        device_id=req.device_id,
        device_name=device_name or (req.device.name if req.device else None),
        family_id=req.family_id,
        scope=req.scope,
        target=req.target,
        requested_minutes=req.requested_minutes,
        granted_minutes=req.granted_minutes,
        reason=req.reason,
        status=req.status,
        parent_note=req.parent_note,
        created_at=req.created_at,
        resolved_at=req.resolved_at,
        resolved_by_user_id=req.resolved_by_user_id,
    )


def _ensure_role_default_policy(db: Session, device: Device) -> PolicyModel:
    role = _member_role_for_device(db, device)
    wf_defaults, ml_defaults = default_settings_for_role(role)
    policy = device.policy
    if policy is None:
        policy = PolicyModel(
            device_id=device.id,
            version=1,
            rules=[],
            app_rules=[],
            web_rules=[],
            time_rules=[],
            location_rules=[],
            ml_settings=ml_defaults.model_dump(),
            web_filtering=wf_defaults.model_dump(),
            screen_time=dump_screen_time_json(ScreenTimeSettings()),
            location_settings=LocationSettings().model_dump(),
        )
        db.add(policy)
        db.flush()
    elif policy.version == 1 and not policy.rules and not policy.app_rules and not policy.web_rules:
        policy.ml_settings = ml_defaults.model_dump()
        policy.web_filtering = wf_defaults.model_dump()
    return policy


def _serialize_policy(device: Device, db: Session | None = None) -> Policy:
    """Serialize effective merged policy delivered to Windows/Android child agents."""
    policy = device.policy
    role = _member_role_for_device(db, device) if db is not None else None
    wf_defaults, ml_defaults = default_settings_for_role(role)

    base_rules = list(policy.rules or []) if policy else []
    base_app = list(policy.app_rules or []) if policy else []
    base_web = list(policy.web_rules or []) if policy else []
    merged_app, merged_web = _merge_typed_rules(base_rules, base_app, base_web)

    profile = device.policy_profile
    if profile is not None:
        effective_rules, effective_web_rules = merge_profile_and_device_web_rules(
            profile.web_rules,
            base_rules,
            merged_web,
        )
        override_wf = bool(policy and policy.override_shared_web_filtering)
        effective_wf_dict = (
            (policy.web_filtering or {}) if override_wf else (profile.web_filtering or wf_defaults.model_dump())
        )
    else:
        effective_rules = base_rules
        effective_web_rules = merged_web
        effective_wf_dict = (policy.web_filtering or wf_defaults.model_dump()) if policy else wf_defaults.model_dump()

    return Policy(
        version=policy.version if policy else 1,
        rules=effective_rules,
        app_rules=merged_app,
        web_rules=effective_web_rules,
        time_rules=(policy.time_rules or []) if policy else [],
        location_rules=[p.model_dump() for p in resolve_effective_places(device)],
        ml_settings=MlSettings(**(policy.ml_settings or ml_defaults.model_dump())) if policy else ml_defaults,
        web_filtering=WebFilteringSettings(**effective_wf_dict),
        screen_time=normalize_screen_time(policy.screen_time if policy else None),
        location_settings=LocationSettings(**(policy.location_settings or {})) if policy else LocationSettings(),
    )


def _policy_etag(policy_out: Policy) -> str:
    canonical = json.dumps(policy_out.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return f'"{hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]}"'


def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    if not if_none_match:
        return False
    for raw_tag in if_none_match.split(","):
        tag = raw_tag.strip()
        if tag.startswith("W/"):
            tag = tag[2:].strip()
        if tag == "*" or tag == etag:
            return True
    return False


def _serialize_parent_policy(device: Device, db: Session | None = None) -> PolicyParentOut:
    """Serialize device policy with unmerged device rules plus linked shared profile metadata for UI."""
    policy = device.policy
    role = _member_role_for_device(db, device) if db is not None else None
    wf_defaults, ml_defaults = default_settings_for_role(role)

    if policy:
        app_rules, web_rules = _merge_typed_rules(policy.rules, policy.app_rules, policy.web_rules)
        base_fields = {
            "version": policy.version,
            "rules": policy.rules or [],
            "app_rules": app_rules,
            "web_rules": web_rules,
            "time_rules": policy.time_rules or [],
            "location_rules": policy.location_rules or [],
            "ml_settings": MlSettings(**(policy.ml_settings or ml_defaults.model_dump())),
            "web_filtering": WebFilteringSettings(**(policy.web_filtering or wf_defaults.model_dump())),
            "screen_time": normalize_screen_time(policy.screen_time),
            "location_settings": LocationSettings(**(policy.location_settings or {})),
            "override_shared_web_filtering": bool(policy.override_shared_web_filtering),
        }
    else:
        base_fields = {
            "version": 1,
            "rules": [],
            "app_rules": [],
            "web_rules": [],
            "time_rules": [],
            "location_rules": [],
            "ml_settings": ml_defaults,
            "web_filtering": wf_defaults,
            "screen_time": ScreenTimeSettings(),
            "location_settings": LocationSettings(),
            "override_shared_web_filtering": False,
        }

    profile_out = serialize_profile(device.policy_profile) if device.policy_profile else None
    return PolicyParentOut(
        **base_fields,
        policy_profile_id=device.policy_profile_id,
        policy_profile=profile_out,
    )


class PairingCodeRequest(BaseModel):
    family_id: str
    name: str = Field(..., min_length=1, max_length=100)
    platform: str = "android"
    child_user_id: str | None = None
    policy_profile_id: str | None = None


class PairingCodeResponse(BaseModel):
    pairing_code: str
    name: str
    expires_at: datetime


class PairDeviceRequest(BaseModel):
    pairing_code: str = Field(..., min_length=6, max_length=16)
    device_name: str = Field(..., min_length=1, max_length=100)
    public_key: str = Field(..., min_length=32, max_length=512)


class PairDeviceResponse(BaseModel):
    device_id: str
    access_token: str
    refresh_token: str
    expires_in: int
    family_id: str


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(..., min_length=16, max_length=256)


class RefreshTokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    expires_in: int


class RevokeDeviceResponse(BaseModel):
    device_id: str
    revoked: bool
    pairing_code: str
    expires_at: datetime


class LocationUpdate(BaseModel):
    latitude: float
    longitude: float
    accuracy_meters: float | None = Field(None, ge=0.0, le=100000.0)
    source: str | None = Field(None, max_length=32)
    precision: Literal["precise", "approximate", "ip"] | None = None
    recorded_at: datetime | None = None


class LocationBatchRequest(BaseModel):
    points: list[LocationUpdate] = Field(..., min_length=1, max_length=200)


class LocationBatchResponse(BaseModel):
    received: bool = True
    accepted: int
    skipped: int


STALE_GEOFENCE_NOTIFICATION_SECONDS = 900
MAX_HISTORICAL_LOCATION_AGE_DAYS = 30


def _resolve_recorded_at(recorded_at: datetime | None, now: datetime) -> datetime:
    if recorded_at is None:
        return now
    dt = recorded_at.astimezone(UTC).replace(tzinfo=None) if recorded_at.tzinfo is not None else recorded_at
    if dt > now + timedelta(minutes=5):
        return now
    return dt


def _schedule_alert_notifications(
    background_tasks: BackgroundTasks,
    db: Session,
    device: Device,
    created_alerts: list,
) -> None:
    for alert in created_alerts:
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
                family_id=device.family_id,
            ),
        )


def _generate_pairing_code() -> str:
    return secrets.token_hex(4).upper()


def _validate_family_profile(db: Session, family_id: str, policy_profile_id: str | None) -> PolicyProfile | None:
    if not policy_profile_id:
        return None
    profile = (
        db.query(PolicyProfile)
        .filter(PolicyProfile.id == policy_profile_id, PolicyProfile.family_id == family_id)
        .first()
    )
    if not profile:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Shared profile not found in this family",
        )
    return profile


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
    expires_at = utc_now() + timedelta(minutes=settings.pairing_code_ttl_minutes)

    child_user_id = payload.child_user_id or None
    if child_user_id is not None and child_user_id not in member_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Child is not a member of this family")

    policy_profile_id = payload.policy_profile_id or None
    _validate_family_profile(db, family.id, policy_profile_id)

    device = Device(
        family_id=family.id,
        child_user_id=child_user_id,
        policy_profile_id=policy_profile_id,
        name=payload.name,
        platform=payload.platform,
        pairing_code=code,
        pairing_code_expires_at=expires_at,
    )
    db.add(device)
    db.flush()
    _ensure_role_default_policy(db, device)
    db.commit()

    return {"pairing_code": code, "name": device.name, "expires_at": expires_at}


def _issue_device_tokens(device: Device) -> tuple[str, str, int]:
    expires_minutes = settings.device_access_token_minutes
    access_token = create_access_token(
        subject=device.id,
        extra_claims={
            "family_id": device.family_id,
            "device": True,
            "tv": device.token_version,
            "jti": secrets.token_hex(8),
        },
        expires_delta=timedelta(minutes=expires_minutes),
    )
    refresh_token = generate_refresh_token()
    return access_token, refresh_token, expires_minutes * 60


@router.post("/pair", response_model=PairDeviceResponse)
def pair_device(payload: PairDeviceRequest, request: Request, db: Session = Depends(get_db)):
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    client_ip = forwarded or (request.client.host if request.client else "unknown")
    if not pair_rate_limiter.check_and_record(client_ip):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many pairing attempts; try again later",
        )

    try:
        canonical_public_key = validate_device_public_key(payload.public_key)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    device = db.query(Device).filter(Device.pairing_code == payload.pairing_code.upper()).first()
    if not device:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invalid pairing code")

    if device.pairing_code_expires_at and device.pairing_code_expires_at < utc_now():
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="Pairing code expired")

    if device.access_token_hash or device.public_key:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Device already paired")

    device.name = payload.device_name
    device.pairing_code = None
    device.pairing_code_expires_at = None
    device.public_key = canonical_public_key
    device.revoked_at = None
    device.previous_access_token_hash = None
    device.previous_refresh_token_hash = None
    device.grace_expires_at = None
    device.token_version = device.token_version or 1

    access_token, refresh_token, expires_in = _issue_device_tokens(device)
    device.access_token_hash = sha256_hex(access_token)
    device.refresh_token_hash = sha256_hex(refresh_token)
    device.refresh_token_expires_at = utc_now() + timedelta(days=settings.device_refresh_token_days)
    _ensure_role_default_policy(db, device)
    record_device_contact(db, device, request, commit=False)

    db.commit()
    db.refresh(device)

    return {
        "device_id": device.id,
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_in": expires_in,
        "family_id": device.family_id,
    }


@router.post("/{device_id}/token/refresh", response_model=RefreshTokenResponse)
def refresh_device_token(
    device_id: str,
    payload: RefreshTokenRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Device not found")

    if device.revoked_at is not None or not device.public_key:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Device access revoked")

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
            token=payload.refresh_token,
            max_skew_seconds=settings.device_proof_max_skew_seconds,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    now = utc_now()
    incoming_hash = sha256_hex(payload.refresh_token)
    matches_current = device.refresh_token_hash is not None and incoming_hash == device.refresh_token_hash
    matches_previous = (
        device.previous_refresh_token_hash is not None and incoming_hash == device.previous_refresh_token_hash
    )
    in_grace = matches_previous and device.grace_expires_at is not None and device.grace_expires_at >= now

    if not matches_current and not in_grace:
        if matches_previous:
            # Refresh token replay detected outside grace window: revoke device immediately
            device.revoked_at = now
            device.token_version = (device.token_version or 1) + 1
            device.access_token_hash = None
            device.refresh_token_hash = None
            device.previous_access_token_hash = None
            device.previous_refresh_token_hash = None
            device.grace_expires_at = None
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token reused; device revoked",
            )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")

    if device.refresh_token_expires_at and device.refresh_token_expires_at < now:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token expired")

    if matches_current:
        device.previous_access_token_hash = device.access_token_hash
        device.previous_refresh_token_hash = device.refresh_token_hash
        device.grace_expires_at = now + timedelta(seconds=settings.device_refresh_grace_seconds)

    access_token, refresh_token, expires_in = _issue_device_tokens(device)
    device.access_token_hash = sha256_hex(access_token)
    device.refresh_token_hash = sha256_hex(refresh_token)
    device.refresh_token_expires_at = now + timedelta(days=settings.device_refresh_token_days)
    record_device_contact(db, device, request, commit=False)

    db.commit()
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_in": expires_in,
    }


@router.post("/{device_id}/revoke", response_model=RevokeDeviceResponse)
def revoke_device(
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

    code = _generate_pairing_code()
    expires_at = utc_now() + timedelta(minutes=settings.pairing_code_ttl_minutes)

    device.revoked_at = utc_now()
    device.token_version = (device.token_version or 1) + 1
    device.access_token_hash = None
    device.refresh_token_hash = None
    device.refresh_token_expires_at = None
    device.previous_access_token_hash = None
    device.previous_refresh_token_hash = None
    device.grace_expires_at = None
    device.public_key = None
    device.pairing_code = code
    device.pairing_code_expires_at = expires_at

    db.commit()
    return {
        "device_id": device.id,
        "revoked": True,
        "pairing_code": code,
        "expires_at": expires_at,
    }


@router.get("/{device_id}/location")
def get_location(
    device_id: str,
    device: Device = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    latest = get_latest_location(db, device.id)
    if not latest:
        return {
            "latitude": 0.0,
            "longitude": 0.0,
            "updated_at": None,
            "source": None,
            "precision": None,
            "accuracy_meters": None,
        }
    return {
        "latitude": latest.latitude,
        "longitude": latest.longitude,
        "updated_at": format_utc_iso(latest.timestamp),
        "source": latest.source,
        "precision": latest.precision or classify_precision(latest.source, latest.accuracy_meters),
        "accuracy_meters": latest.accuracy_meters,
    }


@router.get("/{device_id}/location/family", response_model=FamilyLiveLocationsResponse)
def get_family_live_locations(
    device_id: str,
    device: Device = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    if not device.family:
        return FamilyLiveLocationsResponse()

    all_places: list[SavedPlace] = []
    seen_place_ids: set[str] = set()
    for p in resolve_effective_places(device):
        if p.id not in seen_place_ids:
            seen_place_ids.add(p.id)
            all_places.append(p)
    for fp in getattr(device.family, "places", None) or []:
        if fp.id not in seen_place_ids:
            seen_place_ids.add(fp.id)
            all_places.append(
                SavedPlace(
                    id=fp.id,
                    name=fp.name,
                    latitude=fp.latitude,
                    longitude=fp.longitude,
                    radius_meters=fp.radius_meters,
                    notify_on_enter=fp.notify_on_enter,
                    notify_on_exit=fp.notify_on_exit,
                )
            )

    family_devices = db.query(Device).filter(Device.family_id == device.family_id).all()
    devices_by_user: dict[str, list[Device]] = {}
    for fam_dev in family_devices:
        if fam_dev.child_user_id:
            devices_by_user.setdefault(fam_dev.child_user_id, []).append(fam_dev)

    members_out: list[FamilyMemberLiveLocationOut] = []
    for member in device.family.members:
        sharing_mode = member.location_sharing_mode or "off"
        is_self = bool(device.child_user_id and member.user_id == device.child_user_id)
        if not is_self and sharing_mode not in ("live_only", "live_and_history"):
            continue

        member_devices = devices_by_user.get(member.user_id, [])
        device_entries: list[tuple[datetime, FamilyMemberLocationDeviceOut]] = []
        for dev in member_devices:
            latest = get_latest_location(db, dev.id)
            if not latest:
                continue
            dev_places = resolve_effective_places(dev)
            matched_place = find_matching_place(latest.latitude, latest.longitude, dev_places)
            place_name = latest.place_name or (matched_place.name if matched_place else None)
            device_entries.append(
                (
                    latest.timestamp,
                    FamilyMemberLocationDeviceOut(
                        device_id=dev.id,
                        device_name=dev.name,
                        platform=dev.platform,
                        latitude=latest.latitude,
                        longitude=latest.longitude,
                        updated_at=format_utc_iso(latest.timestamp),
                        source=latest.source,
                        precision=latest.precision or classify_precision(latest.source, latest.accuracy_meters),
                        accuracy_meters=latest.accuracy_meters,
                        place_name=place_name,
                    ),
                )
            )

        device_entries.sort(key=lambda item: item[0], reverse=True)
        members_out.append(
            FamilyMemberLiveLocationOut(
                member_id=member.id,
                user_id=member.user_id,
                name=member.user.name if member.user else "",
                role=member.role,
                location_sharing_mode=sharing_mode,
                is_self=is_self,
                devices=[entry for _, entry in device_entries],
            )
        )

    members_out.sort(key=lambda m: (not m.is_self, (m.name or "").lower()))
    return FamilyLiveLocationsResponse(members=members_out, places=all_places)


@router.get("/{device_id}/location/history", response_model=LocationHistoryResponse)
def get_device_location_history(
    device_id: str,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    target_device_id: str | None = None,
    precision: PrecisionFilter = Query("all"),
    include_geoip: bool = False,
    include_family: bool = False,
    device: Device = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    from app.db.models import Location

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

    if device.child_user_id:
        scoped_devices = (
            db.query(Device)
            .filter(
                Device.family_id == device.family_id,
                Device.child_user_id == device.child_user_id,
            )
            .all()
        )
    else:
        scoped_devices = [device]

    if include_family and device.family:
        history_shared_user_ids = {
            m.user_id
            for m in device.family.members
            if (m.location_sharing_mode or "off") == "live_and_history"
        }
        if history_shared_user_ids:
            shared_devices = (
                db.query(Device)
                .filter(
                    Device.family_id == device.family_id,
                    Device.child_user_id.in_(history_shared_user_ids),
                )
                .all()
            )
            seen_device_ids = {d.id for d in scoped_devices}
            for shared_dev in shared_devices:
                if shared_dev.id not in seen_device_ids:
                    seen_device_ids.add(shared_dev.id)
                    scoped_devices.append(shared_dev)

    if target_device_id:
        allowed_ids = {d.id for d in scoped_devices}
        if target_device_id not in allowed_ids:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
        scoped_devices = [d for d in scoped_devices if d.id == target_device_id]

    member_name_by_user_id: dict[str, str | None] = {}
    if device.family:
        member_name_by_user_id = {
            m.user_id: (m.user.name if m.user else None)
            for m in device.family.members
        }

    device_histories = []
    all_places: list[SavedPlace] = []
    seen_place_ids: set[str] = set()

    for dev in scoped_devices:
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
        dev_is_self = (dev.id == device.id) or (
            device.child_user_id is not None and dev.child_user_id == device.child_user_id
        )
        device_histories.append(
            build_device_location_history(
                device=dev,
                rows=rows,
                places=places,
                person_id=dev.child_user_id,
                person_name=member_name_by_user_id.get(dev.child_user_id) if dev.child_user_id else None,
                is_self=dev_is_self,
                precision_filter=precision,
                include_geoip=include_geoip,
            )
        )

    retention_days = device.family.location_history_retention_days if device.family else None
    return LocationHistoryResponse(
        retention_days=retention_days,
        from_date=format_utc_iso(start_dt),
        to_date=format_utc_iso(end_dt),
        devices=device_histories,
        places=all_places,
    )


@router.post("/{device_id}/location")
def update_location(
    device_id: str,
    payload: LocationUpdate,
    request: Request,
    background_tasks: BackgroundTasks,
    device: Device = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    from app.db.models import Alert

    if payload.latitude == 0.0 and payload.longitude == 0.0:
        if _is_mobile_platform(device.platform):
            return {"received": True, "source": "disabled_for_mobile"}

        if not geoip_service.should_lookup_for_device(device.id):
            return {"received": True, "source": "throttled"}

        ip_loc = geoip_service.resolve_for_request(request, device.id)
        if ip_loc is None:
            return {"received": True, "source": "none"}

        enforce_device_location_retention(
            db,
            device,
            ip_loc.latitude,
            ip_loc.longitude,
            source="geoip",
            precision="ip",
            accuracy_meters=None,
        )
        db.commit()
        return {"received": True, "source": ip_loc.source}

    now = utc_now()
    ts = _resolve_recorded_at(payload.recorded_at, now)
    src = (payload.source or "gps").strip().lower() or "gps"
    prec = classify_precision(src, payload.accuracy_meters, payload.precision)
    places = resolve_effective_places(device)
    matched = find_matching_place(payload.latitude, payload.longitude, places) if prec != "ip" else None

    enforce_device_location_retention(
        db,
        device,
        payload.latitude,
        payload.longitude,
        source=src,
        precision=prec,
        accuracy_meters=payload.accuracy_meters,
        place_name=matched.name if matched else None,
        timestamp=ts,
    )

    if prec != "ip":
        next_state, transitions = evaluate_geofences(device, payload.latitude, payload.longitude, ts)
        device.geofence_state = dict(next_state)
    else:
        transitions = []

    is_recent = (now - ts).total_seconds() <= STALE_GEOFENCE_NOTIFICATION_SECONDS
    created_alerts: list[Alert] = []
    if is_recent:
        for tr in transitions:
            alert = Alert(
                family_id=device.family_id,
                device_id=device.id,
                category="geofence",
                severity=tr["severity"],
                summary=tr["summary"],
                details=tr["details"],
                acknowledged_at=now,
            )
            db.add(alert)
            created_alerts.append(alert)

    db.commit()
    _schedule_alert_notifications(background_tasks, db, device, created_alerts)
    return {"received": True, "source": "device", "precision": prec}


@router.post("/{device_id}/locations/batch", response_model=LocationBatchResponse)
def upload_location_batch(
    device_id: str,
    payload: LocationBatchRequest,
    background_tasks: BackgroundTasks,
    device: Device = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    from app.db.models import Alert, Location

    now = utc_now()
    places = resolve_effective_places(device)
    max_age_seconds = MAX_HISTORICAL_LOCATION_AGE_DAYS * 86400

    valid_points: list[tuple[datetime, LocationUpdate]] = []
    skipped = 0
    for pt in payload.points:
        if pt.latitude == 0.0 and pt.longitude == 0.0:
            skipped += 1
            continue
        ts = _resolve_recorded_at(pt.recorded_at, now)
        if (now - ts).total_seconds() > max_age_seconds:
            skipped += 1
            continue
        valid_points.append((ts, pt))

    valid_points.sort(key=lambda item: item[0])

    accepted = 0
    created_alerts: list[Alert] = []
    for ts, pt in valid_points:
        exists = (
            db.query(Location.id)
            .filter(Location.device_id == device.id, Location.timestamp == ts)
            .first()
        )
        if exists is not None:
            skipped += 1
            continue

        src = (pt.source or "gps").strip().lower() or "gps"
        prec = classify_precision(src, pt.accuracy_meters, pt.precision)
        matched = find_matching_place(pt.latitude, pt.longitude, places) if prec != "ip" else None

        enforce_device_location_retention(
            db,
            device,
            pt.latitude,
            pt.longitude,
            source=src,
            precision=prec,
            accuracy_meters=pt.accuracy_meters,
            place_name=matched.name if matched else None,
            timestamp=ts,
        )

        if prec != "ip":
            next_state, transitions = evaluate_geofences(device, pt.latitude, pt.longitude, ts)
            device.geofence_state = dict(next_state)
            if (now - ts).total_seconds() <= STALE_GEOFENCE_NOTIFICATION_SECONDS:
                for tr in transitions:
                    alert = Alert(
                        family_id=device.family_id,
                        device_id=device.id,
                        category="geofence",
                        severity=tr["severity"],
                        summary=tr["summary"],
                        details=tr["details"],
                        acknowledged_at=now,
                    )
                    db.add(alert)
                    created_alerts.append(alert)

        accepted += 1

    db.commit()
    _schedule_alert_notifications(background_tasks, db, device, created_alerts)
    return LocationBatchResponse(received=True, accepted=accepted, skipped=skipped)


@router.get("/{device_id}/geofences", response_model=list[SavedPlace])
def get_device_geofences(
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
    if current_user.id not in {m.user_id for m in family.members}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    return parse_saved_places(device.policy.location_rules if device.policy else None)


@router.put("/{device_id}/geofences", response_model=list[SavedPlace])
def update_device_geofences(
    device_id: str,
    payload: DeviceGeofencesUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
    family = get_family(db, device.family_id)
    if not family:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Family not found")
    if current_user.id not in {m.user_id for m in family.members}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    policy = _ensure_role_default_policy(db, device)
    policy.location_rules = [p.model_dump() for p in payload.places]
    policy.version += 1

    valid_ids = {p.id for p in payload.places}
    device.geofence_state = {
        k: v for k, v in (device.geofence_state or {}).items() if k in valid_ids
    }
    db.commit()
    return payload.places


@router.post("/{device_id}/location/check-in", response_model=ChildCheckInResponse)
def child_location_check_in(
    device_id: str,
    payload: ChildCheckInRequest,
    background_tasks: BackgroundTasks,
    device: Device = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    from app.db.models import Alert

    now = utc_now()
    note = (payload.note or "").strip() or None
    has_coords = (
        payload.latitude is not None
        and payload.longitude is not None
        and (payload.latitude != 0.0 or payload.longitude != 0.0)
    )
    matched_place_name: str | None = None
    if has_coords:
        lat = float(payload.latitude)
        lon = float(payload.longitude)
        places = resolve_effective_places(device)
        matched = find_matching_place(lat, lon, places)
        matched_place_name = matched.name if matched else None
        prec = classify_precision(payload.source or "gps", payload.accuracy_meters, payload.precision)
        enforce_device_location_retention(
            db,
            device,
            lat,
            lon,
            source="check_in",
            precision=prec,
            accuracy_meters=payload.accuracy_meters,
            place_name=matched_place_name,
            note=note,
            timestamp=now,
        )
        next_state, _ = evaluate_geofences(device, lat, lon, now)
        device.geofence_state = dict(next_state)

    actor = resolve_device_actor_name(device)
    if matched_place_name and note:
        summary = f"{actor} checked in at {matched_place_name}: {note}"
    elif matched_place_name:
        summary = f"{actor} checked in at {matched_place_name}"
    elif note:
        summary = f"{actor} checked in: {note}"
    else:
        summary = f"{actor} sent a location check-in"

    detail_parts: list[str] = []
    if has_coords:
        detail_parts.append(f"Coordinates: {payload.latitude:.5f}, {payload.longitude:.5f}")
    if matched_place_name:
        detail_parts.append(f"Place: {matched_place_name}")
    if note:
        detail_parts.append(f"Note: {note}")

    alert = Alert(
        family_id=device.family_id,
        device_id=device.id,
        category="check_in",
        severity="low",
        summary=summary,
        details=", ".join(detail_parts) if detail_parts else None,
        acknowledged_at=now,
    )
    device.last_check_in = now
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
            confidence=None,
            family_id=device.family_id,
        ),
    )

    return ChildCheckInResponse(
        received=True,
        alert_id=alert.id,
        matched_place=matched_place_name,
        summary=summary,
    )


@router.get("/{device_id}/policy", response_model=Policy)
def get_policy(
    device_id: str,
    request: Request,
    response: Response,
    device: Device = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    policy_out = _serialize_policy(device, db)
    etag = _policy_etag(policy_out)
    if _etag_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers={"ETag": etag})
    response.headers["ETag"] = etag
    return policy_out


@router.get("/{device_id}/policy/parent", response_model=PolicyParentOut)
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

    return _serialize_parent_policy(device, db)


@router.put("/{device_id}/policy")
def update_policy(
    device_id: str,
    payload: PolicyUpdatePayload,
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
        policy = PolicyModel(device_id=device.id, version=1)
        db.add(policy)
        db.flush()

    policy.version += 1
    policy.rules = [
        {"type": rule.type, "action": rule.action, "target": rule.target, "details": rule.details}
        for rule in payload.rules
    ]
    merged_app_rules, merged_web_rules = _merge_typed_rules(policy.rules, payload.app_rules, payload.web_rules)
    policy.app_rules = merged_app_rules
    policy.web_rules = merged_web_rules
    policy.time_rules = payload.time_rules or []
    if payload.location_rules is not None:
        policy.location_rules = payload.location_rules
    policy.ml_settings = payload.ml_settings.model_dump() if payload.ml_settings else {}
    policy.web_filtering = payload.web_filtering.model_dump() if payload.web_filtering else {}
    if payload.screen_time is not None:
        policy.screen_time = dump_screen_time_json(payload.screen_time)
    if payload.location_settings is not None:
        policy.location_settings = payload.location_settings.model_dump()
    policy.override_shared_web_filtering = bool(payload.override_shared_web_filtering)

    db.commit()
    return {"version": policy.version}


@router.post("/{device_id}/pause", response_model=DevicePauseResponse)
def pause_device_internet(
    device_id: str,
    payload: DevicePauseRequest,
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

    policy = _ensure_role_default_policy(db, device)
    current_st = normalize_screen_time(policy.screen_time)
    pause_until = (
        utc_now() + timedelta(minutes=payload.duration_minutes)
        if (payload.paused and payload.duration_minutes)
        else None
    )
    next_st = current_st.model_copy(
        update={"internet_paused": payload.paused, "pause_until": pause_until}
    )
    policy.version += 1
    policy.screen_time = dump_screen_time_json(next_st)
    db.commit()

    return DevicePauseResponse(
        device_id=device.id,
        internet_paused=next_st.internet_paused,
        pause_until=next_st.pause_until,
        policy_version=policy.version,
    )


@router.post("/{device_id}/time-requests", response_model=TimeRequestOut, status_code=status.HTTP_201_CREATED)
def create_time_request(
    device_id: str,
    payload: TimeRequestCreate,
    background_tasks: BackgroundTasks,
    device: Device = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Device mismatch")

    record_device_contact(db, device)
    policy = _ensure_role_default_policy(db, device)
    current_st = normalize_screen_time(policy.screen_time)
    if not current_st.allow_time_requests:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Time requests are disabled by family policy",
        )

    cleaned_target = (payload.target or "").strip() or None
    cleaned_reason = (payload.reason or "").strip() or None

    # Deduplicate: return existing pending request for the same scope/target within the last 6 hours.
    cutoff = utc_now() - timedelta(hours=6)
    existing = (
        db.query(TimeRequest)
        .filter(
            TimeRequest.device_id == device.id,
            TimeRequest.status == "pending",
            TimeRequest.scope == payload.scope,
            TimeRequest.target == cleaned_target,
            TimeRequest.created_at >= cutoff,
        )
        .order_by(TimeRequest.created_at.desc())
        .first()
    )
    if existing:
        existing.requested_minutes = payload.requested_minutes
        if cleaned_reason:
            existing.reason = cleaned_reason
        db.commit()
        db.refresh(existing)
        return _serialize_time_request(existing, device_name=device.name)

    req = TimeRequest(
        device_id=device.id,
        family_id=device.family_id,
        scope=payload.scope,
        target=cleaned_target,
        requested_minutes=payload.requested_minutes,
        reason=cleaned_reason,
        status="pending",
    )
    db.add(req)
    db.commit()
    db.refresh(req)

    scope_desc = (
        f"for {cleaned_target}"
        if cleaned_target
        else ("for this schedule" if payload.scope == "schedule" else "of screen time")
    )
    reason_suffix = f' — "{cleaned_reason}"' if cleaned_reason else ""
    summary = f"Asked for +{payload.requested_minutes}m {scope_desc}{reason_suffix}."
    background_tasks.add_task(
        notification_service.notify_alert,
        AlertNotification(
            alert_id=req.id,
            device_id=device.id,
            device_name=device.name,
            category="time_request",
            severity="medium",
            summary=summary,
            family_id=device.family_id,
        ),
    )

    return _serialize_time_request(req, device_name=device.name)


@router.get("/{device_id}/time-requests/recent", response_model=list[TimeRequestOut])
def list_recent_device_time_requests(
    device_id: str,
    device: Device = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Device mismatch")

    cutoff = utc_now() - timedelta(hours=24)
    rows = (
        db.query(TimeRequest)
        .filter(TimeRequest.device_id == device.id, TimeRequest.created_at >= cutoff)
        .order_by(TimeRequest.created_at.desc())
        .limit(10)
        .all()
    )
    return [_serialize_time_request(r, device_name=device.name) for r in rows]


@router.post("/{device_id}/time-requests/{request_id}/resolve", response_model=TimeRequestOut)
def resolve_time_request(
    device_id: str,
    request_id: str,
    payload: TimeRequestResolveRequest,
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

    req = (
        db.query(TimeRequest)
        .filter(TimeRequest.id == request_id, TimeRequest.device_id == device.id)
        .first()
    )
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Time request not found")

    now = utc_now()
    req.resolved_at = now
    req.resolved_by_user_id = current_user.id
    req.parent_note = (payload.note or "").strip() or None

    if payload.action == "approve":
        minutes = payload.granted_minutes or req.requested_minutes
        req.status = "approved"
        req.granted_minutes = minutes

        policy = _ensure_role_default_policy(db, device)
        current_st = normalize_screen_time(policy.screen_time)
        grant = _build_time_grant(
            scope=req.scope,
            target=req.target,
            bonus_minutes=minutes,
            note=req.parent_note or req.reason,
        )
        next_grants = [*current_st.time_grants, grant]
        next_st = current_st.model_copy(update={"time_grants": next_grants})
        policy.version += 1
        policy.screen_time = dump_screen_time_json(next_st)
    else:
        req.status = "denied"
        req.granted_minutes = 0

    db.commit()
    db.refresh(req)
    return _serialize_time_request(req, device_name=device.name)


@router.post("/{device_id}/bonus-time", response_model=BonusTimeGrantResponse)
def grant_bonus_time(
    device_id: str,
    payload: BonusTimeGrantRequest,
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

    policy = _ensure_role_default_policy(db, device)
    current_st = normalize_screen_time(policy.screen_time)
    grant = _build_time_grant(
        scope=payload.scope,
        target=payload.target,
        bonus_minutes=payload.bonus_minutes,
        note=payload.note,
    )
    next_st = current_st.model_copy(update={"time_grants": [*current_st.time_grants, grant]})
    policy.version += 1
    policy.screen_time = dump_screen_time_json(next_st)
    db.commit()

    return BonusTimeGrantResponse(
        device_id=device.id,
        grant=grant,
        policy_version=policy.version,
    )


@router.delete("/{device_id}/bonus-time/{grant_id}")
def revoke_bonus_time(
    device_id: str,
    grant_id: str,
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

    policy = _ensure_role_default_policy(db, device)
    current_st = normalize_screen_time(policy.screen_time)
    remaining = [g for g in current_st.time_grants if g.id != grant_id]
    if len(remaining) == len(current_st.time_grants):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bonus grant not found")

    next_st = current_st.model_copy(update={"time_grants": remaining})
    policy.version += 1
    policy.screen_time = dump_screen_time_json(next_st)
    db.commit()
    return {"revoked": True, "policy_version": policy.version}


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

    category_lower = (payload.category or "").strip().lower()
    is_policy_block = category_lower in {
        "app_blocked",
        "web_blocked",
        "screen_time",
    }
    is_informational = category_lower in {"geofence", "check_in"}

    alert = Alert(
        family_id=device.family_id,
        device_id=device.id,
        category=payload.category,
        severity="low" if is_policy_block else payload.severity,
        summary=payload.summary,
        app_name=app_name,
        details=payload.details,
        confidence=payload.confidence,
        acknowledged_at=datetime.now(UTC) if (is_policy_block or is_informational) else None,
    )
    db.add(alert)
    db.commit()
    db.refresh(alert)

    if not is_policy_block:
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
                family_id=device.family_id,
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
            include_anonymized_text=settings.llm_log_training_feedback,
        )
    except LLMNotConfiguredError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except LLMOverloadedError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    except LLMUpstreamUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    except LLMError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
            headers={"Retry-After": "15"},
        ) from exc

    from app.db.models import Alert

    # Preserve the unmodified LLM verdict for training feedback logging so local_override
    # mutations below never overwrite the LLM's actual category/severity/confidence.
    llm_verdict = dict(verdict)
    local_override = False
    should_create = verdict["should_alert"] and verdict["severity"] in {"review", "high"}
    if should_create and not policy_ml.is_category_enabled(verdict.get("category")):
        should_create = False
    elif not should_create and not policy_ml.llm_suppress_false_positives:
        if (
            payload.local_severity in {"review", "high"}
            and policy_ml.is_category_enabled(payload.local_category)
            and (payload.local_confidence or 0.0) >= policy_ml.effective_threshold(payload.local_category)
        ):
            should_create = True
            local_override = True
            verdict["category"] = payload.local_category or verdict["category"]
            verdict["severity"] = payload.local_severity
            verdict["confidence"] = payload.local_confidence or verdict["confidence"]
            domain_suffix = f" on {payload.domain}" if payload.domain else ""
            verdict["parent_summary"] = (
                f"{verdict['category'].replace('_', ' ').capitalize()} detected in {payload.source}{domain_suffix}"
            )

    if not should_create:
        if settings.llm_log_training_feedback:
            record_triage_training_feedback(
                family_id=device.family_id,
                device_id=device.id,
                device_name=device.name,
                platform=device.platform,
                source=payload.source,
                domain=payload.domain,
                text=payload.text,
                local_category=payload.local_category,
                local_severity=payload.local_severity,
                local_confidence=payload.local_confidence,
                fingerprint=payload.fingerprint,
                verdict=llm_verdict,
                alert_created=False,
                alert_id=None,
            )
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
    if local_override:
        detail_parts.append("local override")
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

    if settings.llm_log_training_feedback:
        record_triage_training_feedback(
            family_id=device.family_id,
            device_id=device.id,
            device_name=device.name,
            platform=device.platform,
            source=payload.source,
            domain=payload.domain,
            text=payload.text,
            local_category=payload.local_category,
            local_severity=payload.local_severity,
            local_confidence=payload.local_confidence,
            fingerprint=payload.fingerprint,
            verdict=llm_verdict,
            alert_created=True,
            alert_id=alert.id,
        )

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
            family_id=device.family_id,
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
    payload: CheckInPayload | None = Body(default=None),
    device: Device = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    now = record_device_contact(db, device, request, commit=False)

    if payload and payload.protection_status is not None:
        status_data = payload.protection_status.model_dump()
        status_data["updated_at"] = now.isoformat()
        device.protection_status = status_data

    latest = get_latest_location(db, device.id)
    has_recent_location = (
        latest is not None
        and (now - latest.timestamp).total_seconds() < settings.ip_geo_min_interval_seconds
    )
    if (
        not _is_mobile_platform(device.platform)
        and not has_recent_location
        and geoip_service.should_lookup_for_device(device.id)
    ):
        ip_loc = geoip_service.resolve_for_request(request, device.id)
        if ip_loc is not None:
            enforce_device_location_retention(
                db,
                device,
                ip_loc.latitude,
                ip_loc.longitude,
                source="geoip",
                precision="ip",
                accuracy_meters=None,
                timestamp=now,
            )

    policy_out = _serialize_policy(device, db)
    etag = _policy_etag(policy_out)
    db.commit()
    return {
        "received": True,
        "policy_version": policy_out.version,
        "policy_etag": etag,
    }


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
        display_name = entry.display_name.strip() if entry.display_name else None
        usage = AppUsage(
            device_id=device.id,
            process_name=entry.process_name,
            display_name=display_name or None,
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
            func.max(AppUsage.display_name).label("display_name"),
            func.coalesce(func.sum(AppUsage.duration_seconds), 0).label("total_seconds"),
            func.count(AppUsage.id).label("sessions"),
        )
        .all()
    )

    return [
        AppUsageAggregate(
            process_name=r.process_name,
            display_name=r.display_name,
            total_seconds=int(r.total_seconds),
            sessions=int(r.sessions),
        )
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
            func.max(AppUsage.display_name).label("display_name"),
            func.coalesce(func.sum(AppUsage.duration_seconds), 0).label("total_seconds"),
            func.count(AppUsage.id).label("sessions"),
        )
        .all()
    )

    return [
        AppUsageAggregate(
            process_name=r.process_name,
            display_name=r.display_name,
            total_seconds=int(r.total_seconds),
            sessions=int(r.sessions),
        )
        for r in rows
    ]


def _build_daily_usage_query(
    db: Session,
    device_id: str,
    from_date: datetime | None,
    to_date: datetime | None,
) -> list[AppUsageDaily]:
    """Return usage grouped by calendar day and process_name for a single device."""
    from sqlalchemy import func

    from app.db.models import AppUsage

    query = db.query(AppUsage).filter(AppUsage.device_id == device_id)
    if from_date:
        query = query.filter(AppUsage.started_at >= from_date)
    if to_date:
        query = query.filter(AppUsage.started_at <= to_date)

    rows = (
        query.group_by(func.strftime("%Y-%m-%d", AppUsage.started_at), AppUsage.process_name)
        .order_by(func.strftime("%Y-%m-%d", AppUsage.started_at), func.sum(AppUsage.duration_seconds).desc())
        .with_entities(
            func.strftime("%Y-%m-%d", AppUsage.started_at).label("date"),
            AppUsage.process_name,
            func.coalesce(func.sum(AppUsage.duration_seconds), 0).label("total_seconds"),
            func.count(AppUsage.id).label("sessions"),
        )
        .all()
    )

    grouped: dict[str, list[AppUsageDailyApp]] = {}
    daily_totals: dict[str, int] = {}
    for r in rows:
        day = r.date
        grouped.setdefault(day, []).append(
            AppUsageDailyApp(
                process_name=r.process_name,
                total_seconds=int(r.total_seconds),
                sessions=int(r.sessions),
            )
        )
        daily_totals[day] = daily_totals.get(day, 0) + int(r.total_seconds)

    return [
        AppUsageDaily(date=day, total_seconds=daily_totals[day], apps=grouped[day])
        for day in grouped
    ]


@router.get("/{device_id}/usage/daily", response_model=list[AppUsageDaily])
def get_app_usage_daily(
    device_id: str,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    device: Device = Depends(get_current_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    return _build_daily_usage_query(db, device.id, from_date, to_date)


@router.get("/{device_id}/usage/daily/parent", response_model=list[AppUsageDaily])
def get_app_usage_daily_as_parent(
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

    return _build_daily_usage_query(db, device.id, from_date, to_date)


class AssignChildRequest(BaseModel):
    child_user_id: str | None = None


class AssignProfileRequest(BaseModel):
    policy_profile_id: str | None = None


@router.put("/{device_id}/profile")
def assign_profile_to_device(
    device_id: str,
    payload: AssignProfileRequest,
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

    _validate_family_profile(db, device.family_id, payload.policy_profile_id)

    role = _member_role_for_device(db, device)
    wf_defaults, ml_defaults = default_settings_for_role(role)
    policy = ensure_device_policy_row(db, device, ml_defaults.model_dump(), wf_defaults.model_dump())

    if device.policy_profile_id != payload.policy_profile_id:
        device.policy_profile_id = payload.policy_profile_id
        # Reset per-device Web Safety override when switching onto a profile so the profile applies immediately.
        if payload.policy_profile_id is not None:
            policy.override_shared_web_filtering = False
        policy.version += 1

    db.commit()
    db.refresh(device)
    return {
        "id": device.id,
        "policy_profile_id": device.policy_profile_id,
        "policy_profile": serialize_profile(device.policy_profile) if device.policy_profile else None,
        "version": policy.version,
    }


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
            (m for m in family.members if m.user_id == payload.child_user_id and m.role != "parent"), None
        )
        if not child_member:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Child is not a member of this family")

    update_device_child(db, device, payload.child_user_id)
    _ensure_role_default_policy(db, device)
    db.commit()
    return {"id": device.id, "child_user_id": device.child_user_id}
