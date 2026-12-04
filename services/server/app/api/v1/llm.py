from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.config import settings
from app.db.models import Alert, User
from app.services.llm import (
    LLMError,
    LLMNotConfiguredError,
    analyze_risk,
    test_llm_connection,
)

router = APIRouter(prefix="/llm", tags=["llm"])


class LlmStatusResponse(BaseModel):
    enabled: bool
    model: str | None = None
    supports_vision: bool = False


class LlmTestResponse(BaseModel):
    ok: bool
    model: str | None = None
    latency_ms: int | None = None
    error: str | None = None


class AnalyzeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)


class AnalyzeResponse(BaseModel):
    risk_level: str
    reasoning: str
    raw_response: str
    model: str


class AlertAnalyzeResponse(BaseModel):
    alert_id: str
    risk_level: str
    reasoning: str
    model: str


@router.get("/status", response_model=LlmStatusResponse)
def get_llm_status(current_user: User = Depends(get_current_user)):
    return LlmStatusResponse(
        enabled=settings.llm_enabled,
        model=settings.llm_model if settings.llm_enabled else None,
        supports_vision=False,
    )


@router.post("/test", response_model=LlmTestResponse)
async def test_llm(current_user: User = Depends(get_current_user)):
    try:
        result = await test_llm_connection()
        return LlmTestResponse(**result)
    except LLMNotConfiguredError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except LLMError as exc:
        return LlmTestResponse(ok=False, model=settings.llm_model, error=str(exc))


@router.post("/analyze", response_model=AnalyzeResponse)
async def analyze_text(
    payload: AnalyzeRequest,
    current_user: User = Depends(get_current_user),
):
    try:
        result = await analyze_risk(payload.text)
    except LLMNotConfiguredError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    return AnalyzeResponse(**result)


@router.post("/alerts/{alert_id}/analyze", response_model=AlertAnalyzeResponse)
async def analyze_alert(
    alert_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    alert = db.query(Alert).filter(Alert.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alert not found")

    try:
        result = await analyze_risk(alert.summary)
    except LLMNotConfiguredError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    return AlertAnalyzeResponse(
        alert_id=alert.id,
        risk_level=result["risk_level"],
        reasoning=result["reasoning"],
        model=result["model"],
    )
