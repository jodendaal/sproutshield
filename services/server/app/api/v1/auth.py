from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import settings
from app.core.security import create_access_token
from app.crud import authenticate_user, create_user, get_user_by_email
from app.schemas import ParentCreate, ParentOut, Token

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/registration-status")
def registration_status():
    return {"allow_registration": settings.allow_registration}


@router.post("/register", response_model=ParentOut, status_code=status.HTTP_201_CREATED)
def register_parent(payload: ParentCreate, db: Session = Depends(get_db)):
    if not settings.allow_registration:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Registration is disabled",
        )
    if get_user_by_email(db, payload.email):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists",
        )
    user = create_user(db, payload.email, payload.password, payload.name)
    return user


@router.post("/login", response_model=Token)
def login_parent(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = authenticate_user(db, form_data.username, form_data.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    access_token = create_access_token(user.id)
    return {"access_token": access_token, "token_type": "bearer"}
