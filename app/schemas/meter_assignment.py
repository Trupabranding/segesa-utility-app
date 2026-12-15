from pydantic import BaseModel, Field, model_validator
from typing import Optional
from datetime import datetime
from uuid import UUID
from app.models.meter_assignment import AssignmentStatus


class MeterAssignmentBase(BaseModel):
    estimated_time: Optional[int] = Field(None, ge=1)  # in minutes


class MeterAssignmentCreate(MeterAssignmentBase):
    meter_id: UUID
    user_id: Optional[UUID] = None
    agent_id: Optional[UUID] = None

    @model_validator(mode="after")
    def validate_assignee(self):
        if (self.user_id is None) == (self.agent_id is None):
            raise ValueError("Exactly one of user_id or legacy agent_id is required")
        return self


class MeterAssignmentUpdate(BaseModel):
    status: Optional[AssignmentStatus] = None
    estimated_time: Optional[int] = Field(None, ge=1)
    completion_notes: Optional[str] = None


class MeterAssignmentResponse(MeterAssignmentBase):
    id: UUID
    reference_code: str
    meter_id: UUID
    agent_id: UUID
    status: AssignmentStatus
    assigned_at: datetime
    completed_at: Optional[datetime] = None
    completion_notes: Optional[str] = None
    meter: Optional[dict] = None
    agent: Optional[dict] = None


class AssignmentUser(BaseModel):
    id: UUID
    name: str


class MeterAssignmentListResponse(BaseModel):
    id: UUID
    reference_code: str
    meter_id: UUID
    agent_id: UUID
    status: AssignmentStatus
    estimated_time: Optional[int] = None
    assigned_at: datetime
    completed_at: Optional[datetime] = None
    meter: Optional[dict] = None
    agent: Optional[dict] = None
    assigned_user: Optional[AssignmentUser] = None


class BulkAssignmentRequest(BaseModel):
    meter_ids: list[UUID] = Field(..., min_items=1)
    user_id: Optional[UUID] = None
    agent_id: Optional[UUID] = None  # Legacy selector; neither selector means auto-assign
    estimated_time: Optional[int] = Field(None, ge=1)


    @model_validator(mode="after")
    def validate_assignee(self):
        if self.user_id is not None and self.agent_id is not None:
            raise ValueError("Use user_id or legacy agent_id, not both")
        return self
