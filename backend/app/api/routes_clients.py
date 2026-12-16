import re
import uuid
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.deps import (
    get_current_user,
    get_firm_membership_or_403,
    require_firm_admin,
    require_workspace_access,
)
from app.models.auth import (
    ClientWorkspace,
    FirmMembership,
    FirmRole,
    User,
    WorkspaceMembership,
    WorkspaceRole,
)
from app.schemas.auth import (
    AssignWorkspaceMemberRequest,
    ClientWorkspaceOut,
    CreateClientWorkspaceRequest,
    WorkspaceMemberOut,
)

router = APIRouter(prefix="/clients", tags=["Client Workspaces"])


def _generate_code(name: str) -> str:
    base = re.sub(r"[^A-Z0-9]+", "-", name.upper()).strip("-") or "CLIENT"
    return f"{base[:24]}-{uuid.uuid4().hex[:4].upper()}"


@router.get("", response_model=list[ClientWorkspaceOut])
def list_client_workspaces(
    firm_id: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if firm_id:
        _, membership = get_firm_membership_or_403(firm_id, current_user, db)
        memberships = [membership]
    else:
        memberships = (
            db.query(FirmMembership)
            .filter(FirmMembership.user_id == current_user.id)
            .all()
        )

    results: list[ClientWorkspace] = []
    for fm in memberships:
        if fm.role in (FirmRole.OWNER, FirmRole.ADMIN):
            wss = (
                db.query(ClientWorkspace)
                .filter(ClientWorkspace.firm_id == fm.firm_id)
                .order_by(ClientWorkspace.created_at.asc())
                .all()
            )
            results.extend(wss)
        else:
            wss = (
                db.query(ClientWorkspace)
                .join(
                    WorkspaceMembership,
                    WorkspaceMembership.client_workspace_id == ClientWorkspace.id,
                )
                .filter(
                    ClientWorkspace.firm_id == fm.firm_id,
                    WorkspaceMembership.firm_id == fm.firm_id,
                    WorkspaceMembership.user_id == current_user.id,
                )
                .order_by(ClientWorkspace.created_at.asc())
                .all()
            )
            results.extend(wss)

    return [ClientWorkspaceOut.model_validate(ws) for ws in results]


@router.post("", response_model=ClientWorkspaceOut, status_code=status.HTTP_201_CREATED)
def create_client_workspace(
    payload: CreateClientWorkspaceRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    firm, _ = require_firm_admin(payload.firm_id, current_user, db)
    code = (payload.code.strip().upper() if payload.code and payload.code.strip() else _generate_code(payload.name))

    existing_code = (
        db.query(ClientWorkspace)
        .filter(ClientWorkspace.firm_id == firm.id, ClientWorkspace.code == code)
        .first()
    )
    if existing_code:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A client workspace with this code already exists in the firm",
        )

    ws = ClientWorkspace(
        firm_id=firm.id,
        name=payload.name.strip(),
        code=code,
        gstin=payload.gstin.strip() if payload.gstin else None,
        description=payload.description.strip() if payload.description else None,
    )
    db.add(ws)
    db.commit()
    db.refresh(ws)
    return ClientWorkspaceOut.model_validate(ws)


@router.get("/{client_id}", response_model=ClientWorkspaceOut)
def get_client_workspace(
    client_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ctx = require_workspace_access(client_id, current_user, db)
    return ClientWorkspaceOut.model_validate(ctx.workspace)


@router.get("/{client_id}/members", response_model=list[WorkspaceMemberOut])
def list_workspace_members(
    client_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ctx = require_workspace_access(client_id, current_user, db)
    if ctx.firm_membership.role not in (FirmRole.OWNER, FirmRole.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only firm Owner or Admin can view workspace member assignments",
        )

    rows = (
        db.query(WorkspaceMembership, User, FirmMembership)
        .join(User, User.id == WorkspaceMembership.user_id)
        .join(
            FirmMembership,
            (FirmMembership.user_id == User.id) & (FirmMembership.firm_id == ctx.firm.id),
        )
        .filter(
            WorkspaceMembership.firm_id == ctx.firm.id,
            WorkspaceMembership.client_workspace_id == ctx.workspace.id,
        )
        .order_by(WorkspaceMembership.created_at.asc())
        .all()
    )
    return [
        WorkspaceMemberOut(
            id=wm.id,
            user_id=u.id,
            email=u.email,
            full_name=u.full_name,
            firm_role=fm.role,
            workspace_role=wm.role,
            created_at=wm.created_at,
        )
        for wm, u, fm in rows
    ]


@router.post("/{client_id}/members", response_model=WorkspaceMemberOut, status_code=status.HTTP_201_CREATED)
def assign_workspace_member(
    client_id: str,
    payload: AssignWorkspaceMemberRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    workspace = db.get(ClientWorkspace, client_id)
    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Client workspace not found")

    require_firm_admin(workspace.firm_id, current_user, db)

    target_firm_membership = (
        db.query(FirmMembership)
        .filter(
            FirmMembership.firm_id == workspace.firm_id,
            FirmMembership.user_id == payload.user_id,
        )
        .first()
    )
    if not target_firm_membership:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User must be a member of this firm before being assigned to a client workspace",
        )

    target_user = db.get(User, payload.user_id)
    if not target_user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if target_firm_membership.role == FirmRole.CLIENT_USER and payload.role != WorkspaceRole.CLIENT_USER:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A firm CLIENT_USER can only be assigned with workspace role CLIENT_USER",
        )

    existing = (
        db.query(WorkspaceMembership)
        .filter(
            WorkspaceMembership.firm_id == workspace.firm_id,
            WorkspaceMembership.client_workspace_id == workspace.id,
            WorkspaceMembership.user_id == target_user.id,
        )
        .first()
    )
    if existing:
        existing.role = payload.role
        db.commit()
        db.refresh(existing)
        wm = existing
    else:
        wm = WorkspaceMembership(
            firm_id=workspace.firm_id,
            client_workspace_id=workspace.id,
            user_id=target_user.id,
            role=payload.role,
        )
        db.add(wm)
        db.commit()
        db.refresh(wm)

    return WorkspaceMemberOut(
        id=wm.id,
        user_id=target_user.id,
        email=target_user.email,
        full_name=target_user.full_name,
        firm_role=target_firm_membership.role,
        workspace_role=wm.role,
        created_at=wm.created_at,
    )


@router.delete("/{client_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_workspace_member(
    client_id: str,
    user_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    workspace = db.get(ClientWorkspace, client_id)
    if not workspace:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Client workspace not found")
    require_firm_admin(workspace.firm_id, current_user, db)

    wm = (
        db.query(WorkspaceMembership)
        .filter(
            WorkspaceMembership.firm_id == workspace.firm_id,
            WorkspaceMembership.client_workspace_id == workspace.id,
            WorkspaceMembership.user_id == user_id,
        )
        .first()
    )
    if not wm:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
    db.delete(wm)
    db.commit()
