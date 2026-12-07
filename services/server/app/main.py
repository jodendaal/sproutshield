"""
SproutShield backend API (FastAPI).

MVP endpoints for:
- Health checks
- Family/device management
- Policy sync
- Alert ingestion
- Optional LLM-powered risk analysis
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import inspect, text

from app.api.v1 import alerts, auth, devices, families, llm, notifications, updates
from app.core.config import settings
from app.db.base import Base, check_database_connection, engine

# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------


class HealthResponse(BaseModel):
    status: str = "ok"
    db_connected: bool
    llm_enabled: bool
    version: str = "0.1.0"


class PairingRequest(BaseModel):
    pairing_code: str = Field(..., min_length=6, max_length=16)
    device_name: str = Field(..., min_length=1, max_length=100)


class PairingResponse(BaseModel):
    device_id: str
    access_token: str
    family_id: str


class Policy(BaseModel):
    version: int
    app_rules: list[dict] = []
    web_rules: list[dict] = []
    time_rules: list[dict] = []
    location_rules: list[dict] = []


class AlertPayload(BaseModel):
    category: str
    severity: str = "medium"
    summary: str
    context: str | None = None


# ---------------------------------------------------------------------------
# Lifespan (DB setup, etc.)
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Import models here so Base.metadata includes them, without creating a
    # circular import at module load time.
    from app.db import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    _ensure_alert_columns()
    if settings.jwt_secret == "change-me-in-production":
        logging.getLogger("sproutshield.security").warning(
            "JWT_SECRET is using the insecure default value; set JWT_SECRET in production."
        )
    yield


def _ensure_alert_columns() -> None:
    """Idempotently add newly introduced columns to existing databases."""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if "alerts" in tables:
        existing = {col["name"] for col in inspector.get_columns("alerts")}
        with engine.begin() as conn:
            if "app_name" not in existing:
                conn.execute(text("ALTER TABLE alerts ADD COLUMN app_name VARCHAR"))
            if "context" not in existing:
                conn.execute(text("ALTER TABLE alerts ADD COLUMN context VARCHAR"))
            if "details" not in existing:
                conn.execute(text("ALTER TABLE alerts ADD COLUMN details VARCHAR"))
            if "confidence" not in existing:
                conn.execute(text("ALTER TABLE alerts ADD COLUMN confidence FLOAT"))
            if "acknowledged_at" not in existing:
                conn.execute(text("ALTER TABLE alerts ADD COLUMN acknowledged_at DATETIME"))
    if "devices" in tables:
        existing = {col["name"] for col in inspector.get_columns("devices")}
        with engine.begin() as conn:
            if "app_version" not in existing:
                conn.execute(text("ALTER TABLE devices ADD COLUMN app_version VARCHAR"))
            if "last_check_in" not in existing:
                conn.execute(text("ALTER TABLE devices ADD COLUMN last_check_in DATETIME"))
            if "protection_status" not in existing:
                conn.execute(text("ALTER TABLE devices ADD COLUMN protection_status JSON"))
            if "geofence_state" not in existing:
                conn.execute(text("ALTER TABLE devices ADD COLUMN geofence_state JSON"))
            if "policy_profile_id" not in existing:
                conn.execute(text("ALTER TABLE devices ADD COLUMN policy_profile_id VARCHAR"))
            if "public_key" not in existing:
                conn.execute(text("ALTER TABLE devices ADD COLUMN public_key VARCHAR"))
            if "refresh_token_hash" not in existing:
                conn.execute(text("ALTER TABLE devices ADD COLUMN refresh_token_hash VARCHAR"))
            if "refresh_token_expires_at" not in existing:
                conn.execute(text("ALTER TABLE devices ADD COLUMN refresh_token_expires_at DATETIME"))
            if "previous_access_token_hash" not in existing:
                conn.execute(text("ALTER TABLE devices ADD COLUMN previous_access_token_hash VARCHAR"))
            if "previous_refresh_token_hash" not in existing:
                conn.execute(text("ALTER TABLE devices ADD COLUMN previous_refresh_token_hash VARCHAR"))
            if "grace_expires_at" not in existing:
                conn.execute(text("ALTER TABLE devices ADD COLUMN grace_expires_at DATETIME"))
            if "token_version" not in existing:
                conn.execute(text("ALTER TABLE devices ADD COLUMN token_version INTEGER NOT NULL DEFAULT 1"))
            if "revoked_at" not in existing:
                conn.execute(text("ALTER TABLE devices ADD COLUMN revoked_at DATETIME"))
    if "policies" in tables:
        existing = {col["name"] for col in inspector.get_columns("policies")}
        with engine.begin() as conn:
            if "location_rules" not in existing:
                conn.execute(text("ALTER TABLE policies ADD COLUMN location_rules JSON"))
            if "ml_settings" not in existing:
                conn.execute(text("ALTER TABLE policies ADD COLUMN ml_settings JSON"))
            if "web_filtering" not in existing:
                conn.execute(text("ALTER TABLE policies ADD COLUMN web_filtering JSON"))
            if "screen_time" not in existing:
                conn.execute(text("ALTER TABLE policies ADD COLUMN screen_time JSON"))
            if "override_shared_web_filtering" not in existing:
                conn.execute(
                    text("ALTER TABLE policies ADD COLUMN override_shared_web_filtering BOOLEAN NOT NULL DEFAULT 0")
                )


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(
    title="SproutShield API",
    description="Free, open-source parental control platform backend",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.get("/health", response_model=HealthResponse)
async def health():
    return HealthResponse(
        status="ok",
        db_connected=check_database_connection(),
        llm_enabled=settings.llm_enabled,
        version=settings.version,
    )


app.include_router(auth.router, prefix="/api/v1")
app.include_router(families.router, prefix="/api/v1")
app.include_router(devices.router, prefix="/api/v1")
app.include_router(alerts.router, prefix="/api/v1")
app.include_router(llm.router, prefix="/api/v1")
app.include_router(updates.router, prefix="/api/v1")
app.include_router(notifications.router, prefix="/api/v1")
