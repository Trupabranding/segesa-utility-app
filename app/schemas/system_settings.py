from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class SecurityPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    password_recovery: bool = False
    staff_invitations: bool = False
    sso: bool = False
    mfa: bool = False
    mfa_required_roles: list[Literal["admin", "manager", "agent"]] = Field(default_factory=lambda: ["admin"], max_length=3)
    invitation_expiry_hours: int = Field(default=72, ge=1, le=168)
    password_reset_expiry_minutes: int = Field(default=15, ge=5, le=30)
    mfa_challenge_expiry_minutes: int = Field(default=5, ge=2, le=10)
    mfa_issuer: str = Field(default="SEGESA", min_length=1, max_length=64)

    @model_validator(mode="after")
    def validate_policy(self):
        if len(set(self.mfa_required_roles)) != len(self.mfa_required_roles):
            raise ValueError("Duplicate MFA roles")
        if self.password_recovery or self.staff_invitations or self.sso or self.mfa:
            raise ValueError("Authentication feature is not available yet")
        return self


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: int = Field(ge=1)
    policy: SecurityPolicy
