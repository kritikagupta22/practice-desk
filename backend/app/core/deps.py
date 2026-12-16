from dataclasses import dataclass
from typing import Optional
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.security import decode_access_token
from app.models.auth import (
    ClientWorkspace,
    Firm,
    FirmMembership,
    FirmRole,
    User,
    WorkspaceMembership,
)

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class WorkspaceContext:
    user: User
    firm: Firm
    firm_membership: FirmMembership
    workspace: ClientWorkspace
    workspace_membership: Optional[WorkspaceMembership]


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = decode_access_token(credentials.credentials)
        user_id = payload.get("sub")
        if not user_id:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token subject")
    except InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")

    user = db.get(User, user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")
    return user


def get_firm_membership_or_403(firm_id: str, user: User, db: Session) -> tuple[Firm, FirmMembership]:
    firm = db.get(Firm, firm_id)
    if not firm:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Firm not found")
    membership = (
        db.query(FirmMembership)
        .filter(FirmMembership.firm_id == firm_id, FirmMembership.user_id == user.id)
        .first()
    )
    if not membership:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: you are not a member of this firm",
        )
    return firm, membership


def require_firm_admin(firm_id: str, user: User, db: Session) -> tuple[Firm, FirmMembership]:
    firm, membership = get_firm_membership_or_403(firm_id, user, db)
    if membership.role not in (FirmRole.OWNER, FirmRole.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: firm Owner or Admin role required",
        )
    return firm, membership


def require_workspace_access(
    client_workspace_id: str,
    user: User,
    db: Session,
) -> WorkspaceContext:
    workspace = db.get(ClientWorkspace, client_workspace_id)
    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Client workspace not found")

    firm = db.get(Firm, workspace.firm_id)
    if not firm:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Firm not found")

    firm_membership = (
        db.query(FirmMembership)
        .filter(FirmMembership.firm_id == workspace.firm_id, FirmMembership.user_id == user.id)
        .first()
    )
    if not firm_membership:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: cross-firm access is forbidden",
        )

    ws_membership = (
        db.query(WorkspaceMembership)
        .filter(
            WorkspaceMembership.firm_id == workspace.firm_id,
            WorkspaceMembership.client_workspace_id == workspace.id,
            WorkspaceMembership.user_id == user.id,
        )
        .first()
    )

    if firm_membership.role in (FirmRole.OWNER, FirmRole.ADMIN):
        return WorkspaceContext(
            user=user,
            firm=firm,
            firm_membership=firm_membership,
            workspace=workspace,
            workspace_membership=ws_membership,
        )

    # ACCOUNTANT and CLIENT_USER require explicit workspace assignment
    if not ws_membership:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: you are not assigned to this client workspace",
        )

    return WorkspaceContext(
        user=user,
        firm=firm,
        firm_membership=firm_membership,
        workspace=workspace,
        workspace_membership=ws_membership,
    )
