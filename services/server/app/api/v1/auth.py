from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.config import settings
from app.core.geoip import extract_client_ip
from app.core.security import (
    auth_rate_limiter,
    create_access_token,
    decode_access_token,
    verify_password,
)
from app.crud import (
    authenticate_user,
    bump_user_token_version,
    create_user,
    get_user,
    get_user_by_email,
    update_user_password,
)
from app.db.models import User
from app.schemas import ParentCreate, ParentOut, PasswordChangeRequest, Token

router = APIRouter(prefix="/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    return extract_client_ip(request, trust_proxy_headers=settings.ip_geo_trust_proxy_headers) or "unknown"


def _should_use_secure_cookie(request: Request) -> bool:
    if settings.auth_cookie_secure is not None:
        return settings.auth_cookie_secure
    if request.url.scheme == "https":
        return True
    if settings.ip_geo_trust_proxy_headers:
        proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
        if proto == "https":
            return True
    return False


def _set_session_cookie(response: Response, request: Request, token: str) -> None:
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=token,
        httponly=True,
        secure=_should_use_secure_cookie(request),
        samesite=settings.auth_cookie_samesite,
        max_age=settings.jwt_expiration_hours * 3600,
        path="/",
        domain=settings.auth_cookie_domain or None,
    )


def _clear_session_cookie(response: Response, request: Request) -> None:
    response.delete_cookie(
        key=settings.auth_cookie_name,
        path="/",
        domain=settings.auth_cookie_domain or None,
        secure=_should_use_secure_cookie(request),
        httponly=True,
        samesite=settings.auth_cookie_samesite,
    )


def _issue_parent_token(user: User) -> str:
    return create_access_token(user.id, extra_claims={"tv": user.token_version})


@router.get("/registration-status")
def registration_status():
    return {"allow_registration": settings.allow_registration}


@router.post("/register", response_model=ParentOut, status_code=status.HTTP_201_CREATED)
def register_parent(payload: ParentCreate, request: Request, db: Session = Depends(get_db)):
    if not settings.allow_registration:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Registration is disabled",
        )
    retry_after = auth_rate_limiter.check_register_allowed(_client_ip(request), payload.email)
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many registration attempts; try again later",
            headers={"Retry-After": str(retry_after)},
        )
    if get_user_by_email(db, payload.email):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists",
        )
    user = create_user(db, payload.email, payload.password, payload.name)
    return user


@router.post("/login", response_model=Token)
def login_parent(
    request: Request,
    response: Response,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    retry_after = auth_rate_limiter.check_login_allowed(_client_ip(request), form_data.username)
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts; try again later",
            headers={"Retry-After": str(retry_after)},
        )
    user = authenticate_user(db, form_data.username, form_data.password)
    if not user:
        auth_rate_limiter.record_login_failure(form_data.username)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    auth_rate_limiter.record_login_success(form_data.username)
    access_token = _issue_parent_token(user)
    _set_session_cookie(response, request, access_token)
    return {"access_token": access_token, "token_type": "bearer"}


@router.get("/me", response_model=ParentOut)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.post("/logout")
def logout_parent(request: Request, response: Response, db: Session = Depends(get_db)):
    auth_header = request.headers.get("authorization", "")
    raw_token = None
    if auth_header.lower().startswith("bearer "):
        raw_token = auth_header[7:].strip()
    if not raw_token:
        raw_token = request.cookies.get(settings.auth_cookie_name)

    if raw_token:
        payload = decode_access_token(raw_token)
        if payload and not payload.get("device") and payload.get("sub"):
            user = get_user(db, payload["sub"])
            if user and payload.get("tv") == user.token_version:
                bump_user_token_version(db, user)

    _clear_session_cookie(response, request)
    return {"ok": True}


@router.post("/change-password", response_model=Token)
def change_password(
    payload: PasswordChangeRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.current_password, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect current password",
        )
    update_user_password(db, current_user, payload.new_password)
    access_token = _issue_parent_token(current_user)
    _set_session_cookie(response, request, access_token)
    return {"access_token": access_token, "token_type": "bearer"}
