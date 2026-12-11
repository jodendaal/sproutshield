import ipaddress
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, EmailStr, Field, field_validator


class ParentCreate(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8)
    name: str = Field(..., min_length=1, max_length=100)


class ParentOut(BaseModel):
    id: str
    email: str
    name: str

    class Config:
        from_attributes = True


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8)


class FamilyCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)


class FamilyMemberOut(BaseModel):
    id: str
    name: str
    email: str
    role: str

    class Config:
        from_attributes = True


class DeviceOut(BaseModel):
    id: str
    name: str
    platform: str
    app_version: str | None = None
    created_at: datetime
    is_paired: bool = False
    last_check_in: datetime | None = None
    protection_status: dict[str, Any] | None = None
    internet_paused: bool = False
    pause_until: datetime | None = None

    class Config:
        from_attributes = True


class FamilyOut(BaseModel):
    id: str
    name: str
    members: list[FamilyMemberOut] = []
    devices: list[DeviceOut] = []

    class Config:
        from_attributes = True


class PolicyRule(BaseModel):
    type: str
    action: str
    target: str | None = None
    details: dict[str, Any] = {}


class CategoryRiskSetting(BaseModel):
    enabled: bool = True
    threshold: float | None = Field(None, ge=0.0, le=1.0)


class MlSettings(BaseModel):
    screen_text_analysis_enabled: bool = True
    scan_mode: str = "all"
    scan_packages: list[str] = []
    scan_interval_seconds: int = 5
    max_text_length: int = 2000
    pause_on_low_battery: bool = True
    pause_when_screen_off: bool = True
    risk_threshold: float = Field(0.8, ge=0.0, le=1.0)
    category_settings: dict[str, CategoryRiskSetting] = Field(default_factory=dict)
    show_scam_warning_banner: bool = False
    llm_analysis_enabled: bool = False
    llm_mode: Literal["escalate", "periodic"] = "escalate"
    llm_pre_threshold: float = Field(0.5, ge=0.0, le=1.0)
    llm_include_screenshot: bool = False
    llm_suppress_false_positives: bool = True
    llm_cooldown_seconds: int = Field(30, ge=5, le=300)
    auto_update_mode: Literal["all", "required_only", "off"] = "all"
    ml_model: Literal["standard", "keeper_v1"] = "keeper_v1"

    @field_validator("category_settings", mode="before")
    @classmethod
    def normalize_category_keys(cls, value: Any) -> dict[str, Any]:
        if not isinstance(value, dict):
            return {}
        return {
            str(k).strip().lower().replace("_", "-"): v
            for k, v in value.items()
            if str(k).strip()
        }

    def is_category_enabled(self, category: str | None) -> bool:
        if not category:
            return True
        key = category.strip().lower().replace("_", "-")
        setting = self.category_settings.get(key)
        return True if setting is None else setting.enabled

    def effective_threshold(self, category: str | None) -> float:
        if not category:
            return self.risk_threshold
        key = category.strip().lower().replace("_", "-")
        setting = self.category_settings.get(key)
        if setting is not None and setting.threshold is not None:
            return setting.threshold
        return self.risk_threshold


class WebFilteringSettings(BaseModel):
    """On-device DNS filtering and encrypted Cloudflare DoH upstream settings."""

    enabled: bool = Field(True, description="Enable on-device Web Shield DNS filtering.")
    dns_profile: Literal["off", "malware", "family", "clean"] = Field(
        "family",
        description=(
            "Upstream Cloudflare DNS-over-HTTPS profile: 'family' (1.1.1.3 adult+malware), "
            "'malware' (1.1.1.2 malware/phishing), 'clean' (1.1.1.1 encrypted only), or "
            "'off' (defer upstream to OS/home router DNS)."
        ),
    )
    blocked_categories: list[str] = Field(
        default_factory=lambda: ["adult", "malware_phishing", "gambling"],
        description="Local category filter packs enforced before forwarding upstream.",
    )
    safesearch_enabled: bool = Field(
        True,
        description="Rewrite supported search engines (Google, Bing, DuckDuckGo) to SafeSearch endpoints.",
    )
    youtube_restricted_mode: Literal["off", "moderate", "strict"] = Field(
        "off",
        description="YouTube Restricted Mode DNS enforcement level.",
    )
    block_doh_bypass: bool = Field(
        True,
        description=(
            "Lock built-in browser DoH off so Edge/Chrome/Firefox cannot bypass Web Shield; "
            "allowed traffic still leaves the device encrypted via Cloudflare DoH."
        ),
    )
    friendly_block_alerts: bool = Field(
        True,
        description="Show on-device block popups and report category/custom domain blocks.",
    )
    local_dns_server: str | None = Field(
        None,
        description=(
            "Optional LAN/home DNS server IP (e.g. Pi-hole 192.168.1.10) tried on port 53 "
            "before falling back to Cloudflare DoH."
        ),
    )

    @field_validator("local_dns_server")
    @classmethod
    def validate_local_dns_server(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        try:
            ip = ipaddress.ip_address(cleaned)
        except ValueError as exc:
            raise ValueError("local_dns_server must be a valid IPv4 or IPv6 address") from exc
        if ip.is_loopback or ip.is_unspecified or ip.is_multicast or str(ip) in {
            "10.10.0.1",
            "10.10.0.2",
            "fd00:10:10::1",
            "fd00:10:10::2",
        }:
            raise ValueError("local_dns_server cannot be loopback, unspecified, multicast, or virtual VPN DNS")
        return str(ip)


class ProtectionStatus(BaseModel):
    web_shield: Literal["active", "off", "error", "unknown"] = "unknown"
    accessibility: Literal["active", "off", "unknown"] = "unknown"
    notification_listener: Literal["active", "off", "unknown"] = "unknown"
    private_dns_conflict: bool = False
    private_dns_mode: str | None = None
    always_on_vpn: bool = False
    browser_doh_locked: bool = False
    nrpt_active: bool = False
    parent_pin_set: bool = False
    location_services: Literal["active", "off", "no_permission", "unknown"] = "unknown"
    updated_at: str | None = None


class CheckInPayload(BaseModel):
    protection_status: ProtectionStatus | None = None


class DeviceTriageRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=6000)
    source: str = Field(..., min_length=1, max_length=200)
    domain: str | None = Field(None, max_length=255)
    local_category: str | None = Field(None, max_length=64)
    local_severity: str | None = Field(None, max_length=32)
    local_confidence: float | None = Field(None, ge=0.0, le=1.0)
    fingerprint: str | None = Field(None, max_length=64)


class DeviceTriageResponse(BaseModel):
    triaged: bool
    alert_created: bool
    suppressed: bool
    alert_id: str | None = None
    category: str | None = None
    severity: str | None = None
    confidence: float | None = None


class ScheduleRoutine(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=80)
    enabled: bool = True
    days_of_week: list[int] = Field(default_factory=lambda: [1, 2, 3, 4, 5])
    start_time: str = Field("21:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end_time: str = Field("07:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    mode: Literal["pause_internet", "block_selected", "allow_only"] = "block_selected"
    blocked_apps: list[str] = Field(default_factory=list)
    allowed_apps: list[str] = Field(default_factory=list)
    blocked_categories: list[str] = Field(default_factory=list)
    blocked_domains: list[str] = Field(default_factory=list)

    @field_validator("days_of_week")
    @classmethod
    def validate_days_of_week(cls, value: list[int]) -> list[int]:
        if not value:
            raise ValueError("days_of_week must contain at least one weekday (1-7)")
        deduped: list[int] = []
        for day in value:
            if not isinstance(day, int) or day < 1 or day > 7:
                raise ValueError("days_of_week values must be integers between 1 (Mon) and 7 (Sun)")
            if day not in deduped:
                deduped.append(day)
        return deduped


class AppDailyLimit(BaseModel):
    target: str = Field(..., min_length=1, max_length=200)
    daily_minutes: int = Field(..., ge=1, le=1440)


class TimeGrant(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    scope: Literal["device", "app", "schedule"] = "device"
    target: str | None = Field(None, max_length=200)
    bonus_minutes: int = Field(..., ge=5, le=240)
    granted_at: datetime
    expires_at: datetime
    note: str | None = Field(None, max_length=120)


class ScreenTimeSettings(BaseModel):
    internet_paused: bool = False
    pause_until: datetime | None = None
    daily_limit_minutes: int | None = Field(None, ge=5, le=1440)
    app_limits: list[AppDailyLimit] = Field(default_factory=list)
    schedules: list[ScheduleRoutine] = Field(default_factory=list)
    allow_time_requests: bool = True
    time_grants: list[TimeGrant] = Field(default_factory=list)


class TimeRequestCreate(BaseModel):
    scope: Literal["device", "app", "schedule"] = "device"
    target: str | None = Field(None, max_length=200)
    requested_minutes: int = Field(15, ge=5, le=120)
    reason: str | None = Field(None, max_length=120)


class TimeRequestResolveRequest(BaseModel):
    action: Literal["approve", "deny"]
    granted_minutes: int | None = Field(None, ge=5, le=240)
    note: str | None = Field(None, max_length=120)


class TimeRequestOut(BaseModel):
    id: str
    device_id: str
    device_name: str | None = None
    family_id: str
    scope: Literal["device", "app", "schedule"]
    target: str | None = None
    requested_minutes: int
    granted_minutes: int | None = None
    reason: str | None = None
    status: Literal["pending", "approved", "denied", "expired"]
    parent_note: str | None = None
    created_at: datetime
    resolved_at: datetime | None = None
    resolved_by_user_id: str | None = None


class BonusTimeGrantRequest(BaseModel):
    scope: Literal["device", "app", "schedule"] = "device"
    target: str | None = Field(None, max_length=200)
    bonus_minutes: int = Field(15, ge=5, le=240)
    note: str | None = Field(None, max_length=120)


class BonusTimeGrantResponse(BaseModel):
    device_id: str
    grant: TimeGrant
    policy_version: int


class DevicePauseRequest(BaseModel):
    paused: bool
    duration_minutes: int | None = Field(None, ge=1, le=1440)


class DevicePauseResponse(BaseModel):
    device_id: str
    internet_paused: bool
    pause_until: datetime | None = None
    policy_version: int


class LocationSettings(BaseModel):
    high_detail_trail: bool = False


class Policy(BaseModel):
    version: int = 1
    rules: list[PolicyRule] = []
    app_rules: list[dict[str, Any]] = []
    web_rules: list[dict[str, Any]] = []
    time_rules: list[dict[str, Any]] = []
    location_rules: list[dict[str, Any]] = []
    ml_settings: MlSettings = MlSettings()
    web_filtering: WebFilteringSettings = WebFilteringSettings()
    screen_time: ScreenTimeSettings = Field(default_factory=ScreenTimeSettings)
    location_settings: LocationSettings = Field(default_factory=LocationSettings)


class PolicyProfileCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    description: str | None = Field(None, max_length=240)
    web_filtering: WebFilteringSettings = WebFilteringSettings()
    web_rules: list[dict[str, Any]] = []
    copy_from_device_id: str | None = None


class PolicyProfileUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=80)
    description: str | None = Field(None, max_length=240)
    web_filtering: WebFilteringSettings | None = None
    web_rules: list[dict[str, Any]] | None = None


class PolicyProfileOut(BaseModel):
    id: str
    family_id: str
    name: str
    description: str | None = None
    web_filtering: WebFilteringSettings = WebFilteringSettings()
    web_rules: list[dict[str, Any]] = []
    device_count: int = 0
    device_ids: list[str] = []
    updated_at: datetime | None = None


class PolicyParentOut(Policy):
    policy_profile_id: str | None = None
    override_shared_web_filtering: bool = False
    policy_profile: PolicyProfileOut | None = None


class SavedPlace(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=80)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    radius_meters: float = Field(150.0, ge=100.0, le=5000.0)
    notify_on_enter: bool = True
    notify_on_exit: bool = True


class DeviceGeofencesUpdate(BaseModel):
    places: list[SavedPlace] = Field(default_factory=list)


class FamilyPlaceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    radius_meters: float = Field(default=150.0, ge=100.0, le=5000.0)
    notify_on_enter: bool = True
    notify_on_exit: bool = True
    apply_to_all_mobile: bool = True
    device_ids: list[str] = Field(default_factory=list)


class FamilyPlaceUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=80)
    latitude: float | None = Field(None, ge=-90.0, le=90.0)
    longitude: float | None = Field(None, ge=-180.0, le=180.0)
    radius_meters: float | None = Field(None, ge=100.0, le=5000.0)
    notify_on_enter: bool | None = None
    notify_on_exit: bool | None = None
    apply_to_all_mobile: bool | None = None
    device_ids: list[str] | None = None


class FamilyPlaceOut(BaseModel):
    id: str
    family_id: str
    name: str
    latitude: float
    longitude: float
    radius_meters: float
    notify_on_enter: bool
    notify_on_exit: bool
    apply_to_all_mobile: bool
    device_ids: list[str] = Field(default_factory=list)
    assigned_device_ids: list[str] = Field(default_factory=list)
    updated_at: datetime | None = None


class ChildCheckInRequest(BaseModel):
    latitude: float | None = Field(None, ge=-90.0, le=90.0)
    longitude: float | None = Field(None, ge=-180.0, le=180.0)
    note: str | None = Field(None, max_length=160)
    accuracy_meters: float | None = Field(None, ge=0.0, le=100000.0)
    source: str | None = Field(None, max_length=32)
    precision: Literal["precise", "approximate", "ip"] | None = None


class ChildCheckInResponse(BaseModel):
    received: bool = True
    alert_id: str
    matched_place: str | None = None
    summary: str


class FamilyLocationSettingsUpdate(BaseModel):
    retention_days: int | None = Field(None, ge=0, le=3650)


class FamilyLocationSettingsOut(BaseModel):
    retention_days: int | None = None


class LocationHistoryPointOut(BaseModel):
    id: str
    latitude: float
    longitude: float
    timestamp: str
    source: str
    precision: str
    accuracy_meters: float | None = None
    place_name: str | None = None
    note: str | None = None


class LocationHistoryStopOut(BaseModel):
    id: str
    device_id: str
    latitude: float
    longitude: float
    place_name: str | None = None
    started_at: str
    ended_at: str
    duration_seconds: int
    point_count: int
    has_check_in: bool = False
    check_in_notes: list[str] = Field(default_factory=list)


class LocationHistorySummaryOut(BaseModel):
    total_distance_meters: float = 0.0
    stop_count: int = 0
    point_count: int = 0
    moving_seconds: int = 0


class DeviceLocationHistoryOut(BaseModel):
    device_id: str
    device_name: str
    person_id: str | None = None
    person_name: str | None = None
    is_self: bool = False
    platform: str
    points: list[LocationHistoryPointOut] = Field(default_factory=list)
    stops: list[LocationHistoryStopOut] = Field(default_factory=list)
    summary: LocationHistorySummaryOut = Field(default_factory=LocationHistorySummaryOut)


class LocationHistoryResponse(BaseModel):
    retention_days: int | None = None
    from_date: str
    to_date: str
    devices: list[DeviceLocationHistoryOut] = Field(default_factory=list)
    places: list[SavedPlace] = Field(default_factory=list)


LocationSharingMode = Literal["off", "live_only", "live_and_history"]


class FamilyMemberLocationSharingUpdate(BaseModel):
    location_sharing_mode: LocationSharingMode


class FamilyMemberLocationSharingOut(BaseModel):
    id: str
    user_id: str
    location_sharing_mode: LocationSharingMode


class FamilyMemberLocationDeviceOut(BaseModel):
    device_id: str
    device_name: str
    platform: str
    latitude: float
    longitude: float
    updated_at: str
    source: str | None = None
    precision: str = "unknown"
    accuracy_meters: float | None = None
    place_name: str | None = None


class FamilyMemberLiveLocationOut(BaseModel):
    member_id: str
    user_id: str
    name: str
    role: str
    location_sharing_mode: LocationSharingMode
    is_self: bool
    devices: list[FamilyMemberLocationDeviceOut] = Field(default_factory=list)


class FamilyLiveLocationsResponse(BaseModel):
    members: list[FamilyMemberLiveLocationOut] = Field(default_factory=list)
    places: list[SavedPlace] = Field(default_factory=list)


class PolicyUpdatePayload(Policy):
    override_shared_web_filtering: bool = False
    screen_time: ScreenTimeSettings | None = None
    location_rules: list[dict[str, Any]] | None = None
    location_settings: LocationSettings | None = None


class AlertPayload(BaseModel):
    category: str = Field(..., min_length=1)
    severity: str = "medium"
    summary: str = Field(..., min_length=1)
    app_name: str | None = Field(None, max_length=200)
    details: str | None = None
    confidence: float | None = Field(None, ge=0.0, le=1.0)


class AlertOut(BaseModel):
    id: str
    category: str
    severity: str
    summary: str
    confidence: float | None = None
    created_at: datetime

    class Config:
        from_attributes = True


class AppUsageEntry(BaseModel):
    process_name: str = Field(..., min_length=1)
    display_name: str | None = Field(None, max_length=255)
    window_title: str | None = None
    started_at: datetime
    duration_seconds: int = Field(..., ge=0)


class AppUsagePayload(BaseModel):
    entries: list[AppUsageEntry] = []


class AppUsageAggregate(BaseModel):
    process_name: str
    display_name: str | None = None
    total_seconds: int
    sessions: int


class AppUsageDailyApp(BaseModel):
    process_name: str
    total_seconds: int
    sessions: int


class AppUsageDaily(BaseModel):
    date: str
    total_seconds: int
    apps: list[AppUsageDailyApp]


class UsageEntryOut(BaseModel):
    id: str
    device_id: str
    device_name: str
    process_name: str
    display_name: str | None = None
    window_title: str | None = None
    started_at: datetime
    duration_seconds: int
    created_at: datetime


class UsageEntriesResponse(BaseModel):
    items: list[UsageEntryOut]
    total: int


class UsageAppAggregate(BaseModel):
    process_name: str
    display_name: str | None = None
    total_seconds: int
    sessions: int


class UsageAppsResponse(BaseModel):
    items: list[UsageAppAggregate]
    total: int


class UsageSummary(BaseModel):
    total_seconds: int
    total_sessions: int
    top_apps: list[dict[str, Any]]
    daily_totals: list[dict[str, Any]]
    device_totals: list[dict[str, Any]]


class VapidPublicKeyOut(BaseModel):
    public_key: str


class PushSubscriptionKeys(BaseModel):
    p256dh: str = Field(..., min_length=16, max_length=256)
    auth: str = Field(..., min_length=8, max_length=128)


class PushSubscriptionCreate(BaseModel):
    endpoint: str = Field(..., min_length=12, max_length=2048)
    keys: PushSubscriptionKeys
    min_severity: Literal["low", "medium", "review", "high"] = "low"
    user_agent: str | None = Field(None, max_length=512)


class PushSubscriptionDelete(BaseModel):
    endpoint: str = Field(..., min_length=12, max_length=2048)


class PushSubscriptionOut(BaseModel):
    id: str
    endpoint: str
    min_severity: str
    user_agent: str | None = None
    created_at: datetime

    class Config:
        from_attributes = True


class PushTestResponse(BaseModel):
    sent: int
    removed_stale: int = 0
