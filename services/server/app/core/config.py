from pathlib import Path

from pydantic_settings import BaseSettings


def _load_version() -> str:
    start = Path(__file__).resolve().parent
    for path in [start, start.parent, start.parent.parent, start.parent.parent.parent]:
        version_file = path / "VERSION"
        if version_file.exists():
            return version_file.read_text().strip()
    return "0.1.0"


class Settings(BaseSettings):
    database_url: str = "sqlite:///./sproutshield.db"
    allow_registration: bool = True
    jwt_secret: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    jwt_expiration_hours: int = 24  # 1 day (parent web sessions)
    auth_cookie_name: str = "sproutshield_session"
    auth_cookie_secure: bool | None = None
    auth_cookie_samesite: str = "lax"
    auth_cookie_domain: str = ""
    device_access_token_minutes: int = 60
    device_refresh_token_days: int = 30
    device_proof_max_skew_seconds: int = 300
    device_refresh_grace_seconds: int = 60
    pairing_code_ttl_minutes: int = 15
    auth_login_ip_max_attempts: int = 20
    auth_login_ip_window_seconds: int = 900
    auth_login_email_max_failures: int = 5
    auth_login_email_window_seconds: int = 900
    auth_login_lockout_seconds: int = 900
    auth_register_ip_max_attempts: int = 10
    auth_register_ip_window_seconds: int = 900
    auth_register_email_max_attempts: int = 5
    auth_register_email_window_seconds: int = 900
    cors_origins: str = "http://localhost:3000"
    llm_enabled: bool = False
    llm_base_url: str = "http://localhost:4000"
    llm_model: str = "ollama/qwen2.5:3b"
    llm_api_key: str = "sk-sproutshield-local"
    llm_log_training_feedback: bool = False
    llm_training_feedback_path: str = ""
    llm_max_concurrency: int = 2
    llm_max_queue_size: int = 20
    llm_queue_wait_timeout_seconds: float = 15.0
    llm_retry_attempts: int = 2
    llm_circuit_breaker_threshold: int = 3
    llm_circuit_breaker_cooldown_seconds: float = 30.0
    version: str = _load_version()

    # Server-side IP geolocation fallback (for Windows/desktop devices without GPS)
    ip_geo_enabled: bool = True
    ip_geo_min_interval_seconds: int = 1800  # 30 minutes per device
    ip_geo_cache_ttl_seconds: int = 3600  # 1 hour per IP / public IP echo
    ip_geo_mmdb_path: str = ""
    ip_geo_external_lookup_enabled: bool = True
    ip_geo_public_ip_echo_url: str = "https://api.ipify.org"
    ip_geo_trust_proxy_headers: bool = True

    # Nominatim geocoding proxy for dashboard Saved Places search
    geocode_enabled: bool = True
    geocode_nominatim_url: str = "https://nominatim.openstreetmap.org/search"
    geocode_user_agent: str = ""
    geocode_cache_ttl_seconds: int = 3600
    geocode_min_interval_seconds: float = 1.0

    # Optional generic outbound webhook + built-in VAPID Web Push notifications
    notify_enabled: bool = False
    notify_webhook_url: str = ""
    notify_min_severity: str = "high"
    notify_dashboard_url: str = ""
    notify_cooldown_seconds: int = 120
    vapid_private_key: str = ""
    vapid_public_key: str = ""
    vapid_subject: str = "mailto:alerts@sproutshield.local"

    # Client update manifest settings
    update_github_repo: str = "sproutshield/sproutshield"
    update_cache_ttl_seconds: int = 1800
    min_supported_windows_version: str = "0.1.48"
    min_supported_android_version: str = "0.1.48"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


settings = Settings()
