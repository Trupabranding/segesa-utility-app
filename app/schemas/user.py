from pydantic import BaseModel, EmailStr, Field, field_validator
from typing import Optional, List
from datetime import datetime
from uuid import UUID
from app.models.user import UserStatus


class UserBase(BaseModel):
    email: EmailStr
    name: str = Field(..., min_length=1, max_length=255)
    phone: Optional[str] = None
    department: Optional[str] = None
    region: Optional[str] = None


class UserCreate(UserBase):
    password: str = Field(..., min_length=8)
    role: str = Field(default="agent", min_length=1, max_length=64)


class UserUpdate(BaseModel):
    role: Optional[str] = Field(None, min_length=1, max_length=64)
    roles: Optional[List[str]] = None
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    phone: Optional[str] = None
    department: Optional[str] = None
    region: Optional[str] = None
    status: Optional[UserStatus] = None

    @field_validator("role", "status")
    @classmethod
    def reject_null_access_fields(cls, value):
        if value is None:
            raise ValueError("Role and status cannot be null")
        return value


class UserResponse(UserBase):
    id: UUID
    role: str
    roles: List[str] = Field(default_factory=list)
    status: UserStatus
    permissions: List[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: Optional[datetime] = None
    last_login: Optional[datetime] = None


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class Token(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenData(BaseModel):
    credential_version: int = 0
    session_id: Optional[str] = None
    refresh_id: Optional[str] = None
    user_id: Optional[UUID] = None
    email: Optional[str] = None


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=12, max_length=72)

    @field_validator("new_password")
    @classmethod
    def validate_password_bytes(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password exceeds bcrypt byte limit")
        return value


class UserListResponse(BaseModel):
    id: UUID
    email: str
    name: str
    role: str
    roles: List[str] = Field(default_factory=list)
    status: UserStatus
    department: Optional[str] = None
    region: Optional[str] = None
    created_at: datetime
