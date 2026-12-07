"""
SproutShield backend API (FastAPI).

MVP endpoints for:
- Health checks
- Family/device management
- Policy sync
- Alert ingestion
- Optional LLM-powered risk analysis
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import inspect, text

from app.api.v1 import alerts, auth, devices, families, llm, updates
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
    yield


def _ensure_alert_columns() -> None:
    """Idempotently add newly introduced columns to existing databases."""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if "alerts" in tables:
        existing = {col["name"] for col in inspector.get_columns("alerts")}
        if "app_name" not in existing:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE alerts ADD COLUMN app_name VARCHAR"))
    if "devices" in tables:
        existing = {col["name"] for col in inspector.get_columns("devices")}
        with engine.begin() as conn:
            if "app_version" not in existing:
                conn.execute(text("ALTER TABLE devices ADD COLUMN app_version VARCHAR"))
            if "protection_status" not in existing:
                conn.execute(text("ALTER TABLE devices ADD COLUMN protection_status JSON"))
    if "policies" in tables:
        existing = {col["name"] for col in inspector.get_columns("policies")}
        if "web_filtering" not in existing:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE policies ADD COLUMN web_filtering JSON"))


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
