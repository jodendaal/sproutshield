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

from app.api.v1 import alerts, auth, devices, families, geocode, llm, notifications, updates
from app.core.config import settings
from app.db.base import check_database_connection
from app.db.migrations import run_migrations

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
    run_migrations()
    if settings.jwt_secret == "change-me-in-production":
        logging.getLogger("sproutshield.security").warning(
            "JWT_SECRET is using the insecure default value; set JWT_SECRET in production."
        )
    yield


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(
    title="SproutShield API",
    description="Free, self-hosted family safety and parental control platform backend",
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
app.include_router(geocode.router, prefix="/api/v1")
