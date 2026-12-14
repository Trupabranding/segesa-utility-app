from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_
from sqlalchemy.orm import selectinload
from typing import Optional
from uuid import UUID
from app.database import get_db
from app.auth.dependencies import get_current_user, get_current_agent, require_permission
from app.models.meter_assignment import MeterAssignment, AssignmentStatus
from app.models.meter import Meter
from app.models.agent_profile import AgentProfile, AgentStatus
from app.models.user import User
from app.schemas.meter_assignment import MeterAssignmentCreate, MeterAssignmentUpdate, MeterAssignmentResponse, MeterAssignmentListResponse, BulkAssignmentRequest
from app.schemas.common import ResponseModel, PaginationParams, PaginationResponse

router = APIRouter()
ACTIVE = (AssignmentStatus.PENDING, AssignmentStatus.IN_PROGRESS, AssignmentStatus.OVERDUE)
FINAL = (AssignmentStatus.COMPLETED, AssignmentStatus.CANCELLED)


async def lock_meters(db: AsyncSession, ids: set[UUID]) -> None:
    found = await db.scalars(select(Meter.id).where(Meter.id.in_(ids)).order_by(Meter.id).with_for_update())
    if set(found) != ids:
        raise HTTPException(status_code=404, detail="Meter not found")


async def assigned_meters(db: AsyncSession, ids: set[UUID]) -> set[UUID]:
    return set(await db.scalars(
        select(MeterAssignment.meter_id).where(
            MeterAssignment.meter_id.in_(ids), MeterAssignment.status.in_(ACTIVE)
        )
    ))


async def active_loads(db: AsyncSession, profile_ids: list) -> dict:
    if not profile_ids:
        return {}
    rows = await db.execute(
        select(MeterAssignment.agent_profile_id, func.count(MeterAssignment.id))
        .where(
            MeterAssignment.agent_profile_id.in_(profile_ids),
            MeterAssignment.status.in_(ACTIVE),
        )
        .group_by(MeterAssignment.agent_profile_id)
    )
    return {profile_id: count for profile_id, count in rows.all()}


def add_assignment(db, meter_id, agent, estimated_time):
    assignment = MeterAssignment(
        meter_id=meter_id, agent_profile_id=agent.id, status=AssignmentStatus.PENDING,
        estimated_time=estimated_time,
    )
    db.add(assignment)
    return assignment


async def change_status(db, assignment, new_status):
    if assignment.status == new_status:
        return
    if assignment.status in FINAL or new_status == AssignmentStatus.PENDING:
        raise HTTPException(status_code=409, detail="Invalid assignment status transition")
    if new_status == AssignmentStatus.COMPLETED:
        assignment.completed_at = func.now()
    assignment.status = new_status


@router.get("/", response_model=ResponseModel[PaginationResponse[MeterAssignmentListResponse]])
async def get_assignments(
    pagination: PaginationParams = Depends(),
    status: Optional[AssignmentStatus] = Query(None, description="Filter by status"),
    agent_id: Optional[str] = Query(None, description="Filter by agent ID"),
    meter_id: Optional[str] = Query(None, description="Filter by meter ID"),
    current_user: User = Depends(require_permission("meters.assign")),
    db: AsyncSession = Depends(get_db)
):
    """Get paginated list of assignments with optional filtering."""
    query = select(MeterAssignment).options(
        selectinload(MeterAssignment.meter),
        selectinload(MeterAssignment.agent_profile).selectinload(AgentProfile.user)
    )
    
    # Apply filters
    if status:
        query = query.where(MeterAssignment.status == status)
    
    if agent_id:
        query = query.where(MeterAssignment.agent_profile_id == agent_id)
    
    if meter_id:
        query = query.where(MeterAssignment.meter_id == meter_id)
    
    # Get total count
    count_query = select(MeterAssignment).where(query.whereclause) if query.whereclause else select(MeterAssignment)
    total_result = await db.execute(count_query)
    total = len(total_result.scalars().all())
    
    # Apply pagination and ordering
    query = query.order_by(MeterAssignment.assigned_at.desc()).offset(
        (pagination.page - 1) * pagination.limit
    ).limit(pagination.limit)
    
    result = await db.execute(query)
    assignments = result.scalars().all()
    
    # Calculate pagination info
    pages = (total + pagination.limit - 1) // pagination.limit
    has_next = pagination.page < pages
    has_prev = pagination.page > 1
    
    return ResponseModel(
        data=PaginationResponse(
            items=[
                MeterAssignmentListResponse(
                    id=assignment.id,
                    meter_id=assignment.meter_id,
                    agent_id=assignment.agent_profile_id,
                    status=assignment.status,
                    estimated_time=assignment.estimated_time,
                    assigned_at=assignment.assigned_at,
                    completed_at=assignment.completed_at,
                    meter={
                        "id": assignment.meter.id,
                        "serial_number": assignment.meter.serial_number,
                        "address": assignment.meter.address
                    } if assignment.meter else None,
                    agent={
                        "id": assignment.agent.id,
                        "user": {
                            "id": assignment.agent.user.id,
                            "name": assignment.agent.user.name
                        } if assignment.agent.user else None
                    } if assignment.agent else None
                ) for assignment in assignments
            ],
            total=total,
            page=pagination.page,
            limit=pagination.limit,
            pages=pages,
            has_next=has_next,
            has_prev=has_prev
        )
    )


@router.get("/me", response_model=ResponseModel[PaginationResponse[MeterAssignmentListResponse]])
async def get_my_assignments(
    pagination: PaginationParams = Depends(),
    status: Optional[AssignmentStatus] = Query(None, description="Filter by status"),
    current_agent: AgentProfile = Depends(get_current_agent),
    db: AsyncSession = Depends(get_db)
):
    """Get paginated list of the current agent's assignments with optional status filtering."""
    query = select(MeterAssignment).options(
        selectinload(MeterAssignment.meter),
        selectinload(MeterAssignment.agent_profile).selectinload(AgentProfile.user)
    ).where(MeterAssignment.agent_profile_id == current_agent.id)

    if status:
        query = query.where(MeterAssignment.status == status)

    # Total count
    count_query = select(MeterAssignment).where(query.whereclause) if query.whereclause else select(MeterAssignment)
    total_result = await db.execute(count_query)
    # Only count those matching the agent filter; the whereclause already includes it
    total = len(total_result.scalars().all())

    # Pagination and ordering
    query = query.order_by(MeterAssignment.assigned_at.desc()).offset(
        (pagination.page - 1) * pagination.limit
    ).limit(pagination.limit)

    result = await db.execute(query)
    assignments = result.scalars().all()

    # Pagination info
    pages = (total + pagination.limit - 1) // pagination.limit
    has_next = pagination.page < pages
    has_prev = pagination.page > 1

    return ResponseModel(
        data=PaginationResponse(
            items=[
                MeterAssignmentListResponse(
                    id=assignment.id,
                    meter_id=assignment.meter_id,
                    agent_id=assignment.agent_profile_id,
                    status=assignment.status,
                    estimated_time=assignment.estimated_time,
                    assigned_at=assignment.assigned_at,
                    completed_at=assignment.completed_at,
                    meter={
                        "id": assignment.meter.id,
                        "serial_number": assignment.meter.serial_number,
                        "address": assignment.meter.address
                    } if assignment.meter else None,
                    agent={
                        "id": assignment.agent.id,
                        "user": {
                            "id": assignment.agent.user.id,
                            "name": assignment.agent.user.name
                        } if assignment.agent.user else None
                    } if assignment.agent else None
                ) for assignment in assignments
            ],
            total=total,
            page=pagination.page,
            limit=pagination.limit,
            pages=pages,
            has_next=has_next,
            has_prev=has_prev
        )
    )


@router.post("/", response_model=ResponseModel[MeterAssignmentResponse])
async def create_assignment(
    assignment_data: MeterAssignmentCreate,
    current_user: User = Depends(require_permission("meters.assign")),
    db: AsyncSession = Depends(get_db)
):
    """Create a new meter assignment."""
    meter_ids = {assignment_data.meter_id}
    await lock_meters(db, meter_ids)
    if await assigned_meters(db, meter_ids):
        raise HTTPException(status_code=409, detail="Meter is already assigned")

    agent = await db.scalar(select(AgentProfile).where(AgentProfile.id == assignment_data.agent_id).with_for_update())
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    loads = await active_loads(db, [agent.id])
    if loads.get(agent.id, 0) >= agent.max_load:
        raise HTTPException(status_code=409, detail="Agent has reached assignment capacity")

    new_assignment = add_assignment(db, assignment_data.meter_id, agent, assignment_data.estimated_time)
    await db.commit()
    await db.refresh(new_assignment)
    
    return ResponseModel(
        data=MeterAssignmentResponse(
            id=new_assignment.id,
            meter_id=new_assignment.meter_id,
            agent_id=new_assignment.agent_profile_id,
            status=new_assignment.status,
            estimated_time=new_assignment.estimated_time,
            assigned_at=new_assignment.assigned_at,
            completed_at=new_assignment.completed_at,
            completion_notes=new_assignment.completion_notes
        ),
        message="Assignment created successfully"
    )


@router.post("/bulk", response_model=ResponseModel)
async def bulk_assign(
    bulk_data: BulkAssignmentRequest,
    current_user: User = Depends(require_permission("meters.assign")),
    db: AsyncSession = Depends(get_db)
):
    """Bulk assign meters to agents."""
    meter_ids = set(bulk_data.meter_ids)
    await lock_meters(db, meter_ids)
    existing = await assigned_meters(db, meter_ids)
    pending = [meter_id for meter_id in dict.fromkeys(bulk_data.meter_ids) if meter_id not in existing]

    query = select(AgentProfile).order_by(AgentProfile.id).with_for_update()
    if bulk_data.agent_id:
        query = query.where(AgentProfile.id == bulk_data.agent_id)
    else:
        query = query.where(AgentProfile.status == AgentStatus.AVAILABLE)
    agents = (await db.scalars(query)).all()
    if bulk_data.agent_id and not agents:
        raise HTTPException(status_code=404, detail="Agent not found")

    loads = await active_loads(db, [agent.id for agent in agents])
    remaining = sum(max(0, agent.max_load - loads.get(agent.id, 0)) for agent in agents)
    if len(pending) > remaining:
        raise HTTPException(status_code=409, detail="Not enough assignment capacity")

    assignments_created = 0
    available = [agent for agent in agents if loads.get(agent.id, 0) < agent.max_load]
    pending.reverse()
    while pending:
        for agent in available:
            if not pending:
                break
            add_assignment(db, pending.pop(), agent, bulk_data.estimated_time)
            loads[agent.id] = loads.get(agent.id, 0) + 1
            assignments_created += 1
        available = [agent for agent in available if loads.get(agent.id, 0) < agent.max_load]

    await db.commit()
    
    return ResponseModel(
        message=f"Successfully created {assignments_created} assignments"
    )


@router.put("/{assignment_id}", response_model=ResponseModel[MeterAssignmentResponse])
async def update_assignment(
    assignment_id: UUID,
    assignment_update: MeterAssignmentUpdate,
    current_user: User = Depends(require_permission("meters.assign")),
    db: AsyncSession = Depends(get_db)
):
    """Update an assignment."""
    result = await db.execute(select(MeterAssignment).where(MeterAssignment.id == assignment_id).with_for_update())
    assignment = result.scalar_one_or_none()
    
    if not assignment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Assignment not found"
        )
    
    update_data = assignment_update.model_dump(exclude_unset=True, exclude={"status"})
    if assignment_update.status is not None:
        await change_status(db, assignment, assignment_update.status)
    for field, value in update_data.items():
        setattr(assignment, field, value)

    await db.commit()
    await db.refresh(assignment)
    
    return ResponseModel(
        data=MeterAssignmentResponse(
            id=assignment.id,
            meter_id=assignment.meter_id,
            agent_id=assignment.agent_profile_id,
            status=assignment.status,
            estimated_time=assignment.estimated_time,
            assigned_at=assignment.assigned_at,
            completed_at=assignment.completed_at,
            completion_notes=assignment.completion_notes
        ),
        message="Assignment updated successfully"
    )


@router.get("/agent/{agent_id}", response_model=ResponseModel[list[MeterAssignmentListResponse]])
async def get_agent_assignments(
    agent_id: str,
    current_user: User = Depends(require_permission("meters.assign")),
    db: AsyncSession = Depends(get_db)
):
    """Get all assignments for a specific agent."""
    # Verify agent exists
    agent_result = await db.execute(select(AgentProfile).where(AgentProfile.id == agent_id))
    if not agent_result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found"
        )
    
    result = await db.execute(
        select(MeterAssignment)
        .options(selectinload(MeterAssignment.meter), selectinload(MeterAssignment.agent_profile))
        .where(MeterAssignment.agent_profile_id == agent_id)
        .order_by(MeterAssignment.assigned_at.desc())
    )
    assignments = result.scalars().all()
    
    return ResponseModel(
        data=[
            MeterAssignmentListResponse(
                id=assignment.id,
                meter_id=assignment.meter_id,
                agent_id=assignment.agent_profile_id,
                status=assignment.status,
                estimated_time=assignment.estimated_time,
                assigned_at=assignment.assigned_at,
                completed_at=assignment.completed_at,
                meter={
                    "id": assignment.meter.id,
                    "serial_number": assignment.meter.serial_number,
                    "address": assignment.meter.address
                } if assignment.meter else None,
                agent={
                    "id": assignment.agent.id,
                    "user": {
                        "id": assignment.agent.user.id,
                        "name": assignment.agent.user.name
                    } if assignment.agent.user else None
                } if assignment.agent else None
            ) for assignment in assignments
        ]
    )


@router.put("/me/{assignment_id}/status", response_model=ResponseModel)
async def update_my_assignment_status(
    assignment_id: UUID,
    status: AssignmentStatus,
    completion_notes: Optional[str] = None,
    current_agent: AgentProfile = Depends(get_current_agent),
    db: AsyncSession = Depends(get_db)
):
    """Update status of current agent's assignment."""
    result = await db.execute(
        select(MeterAssignment).where(
            and_(
                MeterAssignment.id == assignment_id,
                MeterAssignment.agent_profile_id == current_agent.id
            )
        ).with_for_update()
    )
    assignment = result.scalar_one_or_none()
    
    if not assignment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Assignment not found"
        )
    
    was_complete = assignment.status == AssignmentStatus.COMPLETED
    await change_status(db, assignment, status)
    if status == AssignmentStatus.COMPLETED and not was_complete:
        assignment.completion_notes = completion_notes

    await db.commit()
    
    return ResponseModel(message="Assignment status updated successfully")
