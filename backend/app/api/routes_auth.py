import re
import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.security import create_access_token, hash_password, verify_password
from app.models.auth import Firm, FirmMembership, FirmRole, User
from app.schemas.auth import (
    AuthResponse,
    FirmOut,
    LoginRequest,
    MeResponse,
    SignupRequest,
    UserSummary,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "practice"
    return f"{base[:48]}-{uuid.uuid4().hex[:6]}"


def _list_user_firms(user: User, db: Session) -> list[FirmOut]:
    rows = (
        db.query(Firm, FirmMembership.role)
        .join(FirmMembership, FirmMembership.firm_id == Firm.id)
        .filter(FirmMembership.user_id == user.id)
        .order_by(Firm.created_at.asc())
        .all()
    )
    return [
        FirmOut(
            id=firm.id,
            name=firm.name,
            slug=firm.slug,
            is_solo_practice=firm.is_solo_practice,
            role=role,
            created_at=firm.created_at,
        )
        for firm, role in rows
    ]


@router.post("/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def signup(payload: SignupRequest, db: Session = Depends(get_db)):
    normalized_email = payload.email.strip().lower()
    existing = db.query(User).filter(User.email == normalized_email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    user = User(
        email=normalized_email,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    db.flush()

    if payload.practice_name or payload.is_solo_practice:
        practice_title = (
            payload.practice_name.strip()
            if payload.practice_name and payload.practice_name.strip()
            else f"{user.full_name} Practice"
        )
        firm = Firm(
            name=practice_title,
            slug=_slugify(practice_title),
            is_solo_practice=payload.is_solo_practice,
            created_by_user_id=user.id,
        )
        db.add(firm)
        db.flush()
        db.add(
            FirmMembership(
                firm_id=firm.id,
                user_id=user.id,
                role=FirmRole.OWNER,
            )
        )

    db.commit()
    db.refresh(user)
    token = create_access_token(subject=user.id, extra_claims={"email": user.email})
    return AuthResponse(
        access_token=token,
        user=UserSummary.model_validate(user),
        firms=_list_user_firms(user, db),
    )


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    normalized_email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == normalized_email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive",
        )
    token = create_access_token(subject=user.id, extra_claims={"email": user.email})
    return AuthResponse(
        access_token=token,
        user=UserSummary.model_validate(user),
        firms=_list_user_firms(user, db),
    )


@router.get("/me", response_model=MeResponse)
def get_me(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return MeResponse(
        user=UserSummary.model_validate(current_user),
        firms=_list_user_firms(current_user, db),
    )
