from datetime import datetime
from typing import Optional
from pydantic import BaseModel, EmailStr, Field
from app.models.auth import FirmRole, WorkspaceRole


class SignupRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    practice_name: Optional[str] = Field(default=None, max_length=255)
    is_solo_practice: bool = False


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserSummary(BaseModel):
    id: str
    email: str
    full_name: str
    created_at: datetime

    model_config = {"from_attributes": True}


class FirmOut(BaseModel):
    id: str
    name: str
    slug: str
    is_solo_practice: bool
    role: FirmRole
    created_at: datetime


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserSummary
    firms: list[FirmOut]


class MeResponse(BaseModel):
    user: UserSummary
    firms: list[FirmOut]


class CreateFirmRequest(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    is_solo_practice: bool = False


class AddFirmMemberRequest(BaseModel):
    email: EmailStr
    full_name: Optional[str] = Field(default=None, max_length=255)
    password: Optional[str] = Field(default=None, min_length=8, max_length=128)
    role: FirmRole = FirmRole.ACCOUNTANT


class FirmMemberOut(BaseModel):
    membership_id: str
    user_id: str
    email: str
    full_name: str
    role: FirmRole
    created_at: datetime


class CreateClientWorkspaceRequest(BaseModel):
    firm_id: str
    name: str = Field(min_length=2, max_length=255)
    code: Optional[str] = Field(default=None, max_length=64)
    gstin: Optional[str] = Field(default=None, max_length=64)
    description: Optional[str] = Field(default=None, max_length=500)


class ClientWorkspaceOut(BaseModel):
    id: str
    firm_id: str
    name: str
    code: str
    gstin: Optional[str] = None
    description: Optional[str] = None
    index_version: int
    created_at: datetime

    model_config = {"from_attributes": True}


class AssignWorkspaceMemberRequest(BaseModel):
    user_id: str
    role: WorkspaceRole = WorkspaceRole.ACCOUNTANT


class WorkspaceMemberOut(BaseModel):
    id: str
    user_id: str
    email: str
    full_name: str
    firm_role: FirmRole
    workspace_role: WorkspaceRole
    created_at: datetime
