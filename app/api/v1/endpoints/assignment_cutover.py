"""Canonical operational routes. Legacy routes remain during the client cutover."""
from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.v1.endpoints import agents, reports
from app.api.v1.endpoints.assignments import active_loads
from app.auth.dependencies import require_permission
from app.database import get_db
from app.models.agent_profile import AgentProfile, AgentStatus
from app.models.user import User
from app.schemas.agent import AgentListResponse, AgentResponse, AgentStats, AgentUpdate
from app.schemas.common import PaginationResponse, ResponseModel

router = APIRouter()


class EligibleUser(BaseModel):
    user_id: UUID
    name: str
    current_load: int
    max_load: int
    status: AgentStatus


@router.get("/assignments/eligible-users", response_model=ResponseModel[list[EligibleUser]])
async def eligible_users(
    current_user: User = Depends(require_permission("agents.manage")),
    db: AsyncSession = Depends(get_db),
):
    profiles = (await db.scalars(
        select(AgentProfile).options(selectinload(AgentProfile.user))
        .where(AgentProfile.status == AgentStatus.AVAILABLE)
        .order_by(AgentProfile.user_id)
    )).all()
    loads = await active_loads(db, [profile.id for profile in profiles])
    return ResponseModel(data=[
        EligibleUser(
            user_id=profile.user_id, name=profile.user.name,
            current_load=loads.get(profile.id, 0), max_load=profile.max_load, status=profile.status,
        ) for profile in profiles
        if profile.user is not None and loads.get(profile.id, 0) < (profile.max_load or 0)
    ])


router.add_api_route(
    "/assignments/workload", agents.get_agents, methods=["GET"],
    response_model=ResponseModel[PaginationResponse[AgentListResponse]],
)


async def profile_id_for_user(user_id: UUID, db: AsyncSession) -> UUID:
    profile_id = await db.scalar(select(AgentProfile.id).where(AgentProfile.user_id == user_id))
    if profile_id is None:
        raise HTTPException(404, "Assignment settings not found for this user")
    return profile_id


@router.get("/users/{user_id}/assignment-settings", response_model=ResponseModel[AgentResponse])
async def get_assignment_settings(
    user_id: UUID,
    current_user: User = Depends(require_permission("agents.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await agents.get_agent(await profile_id_for_user(user_id, db), current_user, db)


class AssignmentSettingsUpdate(BaseModel):
    location_id: Optional[str] = None
    max_load: Optional[int] = Field(None, ge=1, le=50)
    status: Optional[AgentStatus] = None

    @field_validator("max_load", "status")
    @classmethod
    def reject_explicit_null(cls, value):
        if value is None:
            raise ValueError("Omit this field to leave it unchanged")
        return value


@router.put("/users/{user_id}/assignment-settings", response_model=ResponseModel[AgentResponse])
async def update_assignment_settings(
    user_id: UUID,
    data: AssignmentSettingsUpdate,
    current_user: User = Depends(require_permission("agents.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await agents.update_agent(
        await profile_id_for_user(user_id, db),
        AgentUpdate(**data.model_dump(exclude_unset=True)), current_user, db,
    )


router.add_api_route(
    "/users/me/assignment-status", agents.update_my_status, methods=["PUT"], response_model=ResponseModel,
)
router.add_api_route(
    "/users/me/field-location", agents.update_my_location, methods=["PUT"], response_model=ResponseModel,
)


@router.get("/reports/field-performance", response_model=ResponseModel[dict])
async def field_performance(
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
    current_user: User = Depends(require_permission("reports.view")),
    db: AsyncSession = Depends(get_db),
):
    legacy = await reports.get_agent_performance_report(start_date, end_date, current_user, db)
    rows = legacy.data["agent_performance"]
    user_ids = [UUID(row["user_id"]) for row in rows]
    names = {
        str(user_id): name for user_id, name in
        (await db.execute(select(User.id, User.name).where(User.id.in_(user_ids)))).all()
    } if user_ids else {}
    return ResponseModel(data={"field_performance": [
        {**{key: value for key, value in row.items() if key != "agent_id"},
         "name": names.get(row["user_id"])}
        for row in rows
    ]})


@router.get("/reports/field-performance/{user_id}", response_model=ResponseModel[AgentStats])
async def user_field_performance(
    user_id: UUID,
    current_user: User = Depends(require_permission("agents.manage")),
    db: AsyncSession = Depends(get_db),
):
    return await agents.get_agent_stats(await profile_id_for_user(user_id, db), current_user, db)
