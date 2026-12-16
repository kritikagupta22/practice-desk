import re
import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.deps import get_current_user, get_firm_membership_or_403, require_firm_admin
from app.core.security import hash_password
from app.models.auth import Firm, FirmMembership, FirmRole, User
from app.schemas.auth import (
    AddFirmMemberRequest,
    CreateFirmRequest,
    FirmMemberOut,
    FirmOut,
)

router = APIRouter(prefix="/firms", tags=["Firms & Members"])


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "practice"
    return f"{base[:48]}-{uuid.uuid4().hex[:6]}"


@router.get("", response_model=list[FirmOut])
def list_firms(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(Firm, FirmMembership.role)
        .join(FirmMembership, FirmMembership.firm_id == Firm.id)
        .filter(FirmMembership.user_id == current_user.id)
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


@router.post("", response_model=FirmOut, status_code=status.HTTP_201_CREATED)
def create_firm(
    payload: CreateFirmRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    firm = Firm(
        name=payload.name.strip(),
        slug=_slugify(payload.name),
        is_solo_practice=payload.is_solo_practice,
        created_by_user_id=current_user.id,
    )
    db.add(firm)
    db.flush()
    membership = FirmMembership(
        firm_id=firm.id,
        user_id=current_user.id,
        role=FirmRole.OWNER,
    )
    db.add(membership)
    db.commit()
    db.refresh(firm)
    return FirmOut(
        id=firm.id,
        name=firm.name,
        slug=firm.slug,
        is_solo_practice=firm.is_solo_practice,
        role=FirmRole.OWNER,
        created_at=firm.created_at,
    )


@router.get("/{firm_id}/members", response_model=list[FirmMemberOut])
def list_firm_members(
    firm_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    get_firm_membership_or_403(firm_id, current_user, db)
    rows = (
        db.query(FirmMembership, User)
        .join(User, User.id == FirmMembership.user_id)
        .filter(FirmMembership.firm_id == firm_id)
        .order_by(FirmMembership.created_at.asc())
        .all()
    )
    return [
        FirmMemberOut(
            membership_id=m.id,
            user_id=u.id,
            email=u.email,
            full_name=u.full_name,
            role=m.role,
            created_at=m.created_at,
        )
        for m, u in rows
    ]


@router.post("/{firm_id}/members", response_model=FirmMemberOut, status_code=status.HTTP_201_CREATED)
def add_firm_member(
    firm_id: str,
    payload: AddFirmMemberRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    firm, actor_membership = require_firm_admin(firm_id, current_user, db)
    if payload.role == FirmRole.OWNER and actor_membership.role != FirmRole.OWNER:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a firm Owner can assign another Owner",
        )

    normalized_email = payload.email.strip().lower()
    target_user = db.query(User).filter(User.email == normalized_email).first()
    if not target_user:
        if not payload.password or not payload.full_name:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User does not exist; provide full_name and password to create and invite them",
            )
        target_user = User(
            email=normalized_email,
            full_name=payload.full_name.strip(),
            password_hash=hash_password(payload.password),
        )
        db.add(target_user)
        db.flush()

    existing_membership = (
        db.query(FirmMembership)
        .filter(FirmMembership.firm_id == firm.id, FirmMembership.user_id == target_user.id)
        .first()
    )
    if existing_membership:
        existing_membership.role = payload.role
        db.commit()
        db.refresh(existing_membership)
        membership = existing_membership
    else:
        membership = FirmMembership(
            firm_id=firm.id,
            user_id=target_user.id,
            role=payload.role,
        )
        db.add(membership)
        db.commit()
        db.refresh(membership)

    return FirmMemberOut(
        membership_id=membership.id,
        user_id=target_user.id,
        email=target_user.email,
        full_name=target_user.full_name,
        role=membership.role,
        created_at=membership.created_at,
    )
