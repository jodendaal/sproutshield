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


class MlSettings(BaseModel):
    screen_text_analysis_enabled: bool = True
    scan_mode: str = "all"
    scan_packages: list[str] = []
    scan_interval_seconds: int = 5
    max_text_length: int = 2000
    pause_on_low_battery: bool = True
    pause_when_screen_off: bool = True
    risk_threshold: float = Field(0.8, ge=0.0, le=1.0)
    show_scam_warning_banner: bool = False
    llm_analysis_enabled: bool = False
    llm_mode: Literal["escalate", "periodic"] = "escalate"
    llm_pre_threshold: float = Field(0.5, ge=0.0, le=1.0)
    llm_include_screenshot: bool = False
    llm_suppress_false_positives: bool = True
    llm_cooldown_seconds: int = Field(30, ge=5, le=300)
    auto_update_mode: Literal["all", "required_only", "off"] = "all"
    ml_model: Literal["standard", "keeper_v1"] = "keeper_v1"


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
    private_dns_conflict: bool = False
    private_dns_mode: str | None = None
    always_on_vpn: bool = False
    browser_doh_locked: bool = False
    nrpt_active: bool = False
    parent_pin_set: bool = False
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


class Policy(BaseModel):
    version: int = 1
    rules: list[PolicyRule] = []
    app_rules: list[dict[str, Any]] = []
    web_rules: list[dict[str, Any]] = []
    time_rules: list[dict[str, Any]] = []
    location_rules: list[dict[str, Any]] = []
    ml_settings: MlSettings = MlSettings()
    web_filtering: WebFilteringSettings = WebFilteringSettings()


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


class PolicyUpdatePayload(Policy):
    override_shared_web_filtering: bool = False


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
    window_title: str | None = None
    started_at: datetime
    duration_seconds: int = Field(..., ge=0)


class AppUsagePayload(BaseModel):
    entries: list[AppUsageEntry] = []


class AppUsageAggregate(BaseModel):
    process_name: str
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
    window_title: str | None = None
    started_at: datetime
    duration_seconds: int
    created_at: datetime


class UsageEntriesResponse(BaseModel):
    items: list[UsageEntryOut]
    total: int


class UsageAppAggregate(BaseModel):
    process_name: str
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
