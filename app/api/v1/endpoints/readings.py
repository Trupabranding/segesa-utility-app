from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import selectinload
from typing import Optional
from uuid import UUID
from geoalchemy2.shape import to_shape
from app.models.meter_assignment import AssignmentStatus, MeterAssignment
from app.api.v1.endpoints.files import lock_evidence, stored_file
from app.database import get_db
from app.auth.dependencies import get_current_user, get_current_agent, get_user_permissions, require_permission
from app.models.meter_reading import MeterReading
from app.models.meter import Meter
from app.models.agent_profile import AgentProfile
from app.models.user import User
from app.schemas.meter_reading import MeterReadingCreate, MeterReadingUpdate, MeterReadingResponse, MeterReadingListResponse
from app.schemas.common import ResponseModel, PaginationParams, PaginationResponse, Location

router = APIRouter()


def scope_readings(query, user: User, permissions: set[str]):
    if "readings.review" not in permissions:
        return query.where(
            MeterReading.agent_profile_id.in_(select(AgentProfile.id).where(AgentProfile.user_id == user.id))
        )
    return query


async def update_meter_summary(db: AsyncSession, meter: Meter) -> None:
    await db.flush()
    latest_value = await db.scalar(
        select(MeterReading.reading_value)
        .where(MeterReading.meter_id == meter.id)
        .order_by(MeterReading.reading_timestamp.desc(), MeterReading.created_at.desc(), MeterReading.id.desc())
        .limit(1)
    )
    if latest_value is not None:
        meter.last_reading = str(latest_value)


def reading_location(reading: MeterReading) -> Location | None:
    if reading.location is None:
        return None
    point = to_shape(reading.location)
    return Location(latitude=point.y, longitude=point.x)


@router.get("/", response_model=ResponseModel[PaginationResponse[MeterReadingListResponse]])
async def get_readings(
    pagination: PaginationParams = Depends(),
    meter_id: Optional[UUID] = Query(None, description="Filter by meter ID"),
    agent_id: Optional[UUID] = Query(None, description="Filter by agent ID"),
    verified: Optional[bool] = Query(None, description="Filter by verification status"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Get paginated list of meter readings with optional filtering."""
    query = select(MeterReading).options(
        selectinload(MeterReading.meter),
        selectinload(MeterReading.agent_profile).selectinload(AgentProfile.user)
    )
    
    # Apply filters
    if meter_id:
        query = query.where(MeterReading.meter_id == meter_id)
    
    if agent_id:
        query = query.where(MeterReading.agent_profile_id == agent_id)
    
    if verified is not None:
        query = query.where(MeterReading.verified == verified)
    
    perms = await get_user_permissions(current_user.id, db)
    query = scope_readings(query, current_user, perms)

    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total = (await db.execute(count_query)).scalar_one()
    
    # Apply pagination and ordering
    query = query.order_by(MeterReading.created_at.desc(), MeterReading.id.desc()).offset(
        (pagination.page - 1) * pagination.limit
    ).limit(pagination.limit)
    
    result = await db.execute(query)
    readings = result.scalars().all()
    
    # Calculate pagination info
    pages = (total + pagination.limit - 1) // pagination.limit
    has_next = pagination.page < pages
    has_prev = pagination.page > 1
    
    return ResponseModel(
        data=PaginationResponse(
            items=[
                MeterReadingListResponse(
                    id=reading.id,
                    meter_id=reading.meter_id,
                    agent_id=reading.agent_profile_id,
                    reading_value=reading.reading_value,
                    verified=reading.verified,
                    reading_timestamp=reading.reading_timestamp,
                    created_at=reading.created_at,
                    meter={
                        "id": reading.meter.id,
                        "serial_number": reading.meter.serial_number,
                        "address": reading.meter.address
                    } if reading.meter else None,
                    agent={
                        "id": reading.agent.id,
                        "user": {
                            "id": reading.agent.user.id,
                            "name": reading.agent.user.name
                        } if reading.agent.user else None
                    } if reading.agent else None
                ) for reading in readings
            ],
            total=total,
            page=pagination.page,
            limit=pagination.limit,
            pages=pages,
            has_next=has_next,
            has_prev=has_prev
        )
    )


def reading_response(reading: MeterReading, message: str) -> ResponseModel:
    return ResponseModel(
        data=MeterReadingResponse(
            id=reading.id,
            meter_id=reading.meter_id,
            agent_id=reading.agent_profile_id,
            reading_value=reading.reading_value,
            photo_url=reading.photo_url,
            notes=reading.notes,
            location=reading_location(reading),
            verified=reading.verified,
            reading_timestamp=reading.reading_timestamp,
            created_at=reading.created_at,
        ),
        message=message,
    )


async def replay_reading(db, reading_id, meter_id, agent_id):
    reading = await db.get(MeterReading, reading_id)
    if reading is None:
        return None
    if reading.agent_profile_id != agent_id or reading.meter_id != meter_id:
        raise HTTPException(status_code=409, detail="Reading identifier is already in use")
    return reading_response(reading, "Reading already submitted")


@router.post("/", response_model=ResponseModel[MeterReadingResponse])
async def create_reading(
    reading_data: MeterReadingCreate,
    current_agent: AgentProfile = Depends(get_current_agent),
    db: AsyncSession = Depends(get_db)
):
    """Submit a new meter reading."""
    # Verify meter exists
    meter_result = await db.execute(select(Meter).where(Meter.id == reading_data.meter_id).with_for_update())
    meter = meter_result.scalar_one_or_none()
    
    if not meter:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Meter not found"
        )
    
    reading_id = reading_data.client_reading_id
    if reading_id is not None:
        replay = await replay_reading(db, reading_id, meter.id, current_agent.id)
        if replay is not None:
            return replay

    assignment = await db.scalar(
        select(MeterAssignment.id).where(
            MeterAssignment.meter_id == meter.id,
            MeterAssignment.agent_profile_id == current_agent.id,
            MeterAssignment.status.in_([
                AssignmentStatus.PENDING, AssignmentStatus.IN_PROGRESS, AssignmentStatus.OVERDUE
            ]),
        ).limit(1)
    )
    if assignment is None:
        raise HTTPException(status_code=403, detail="Meter is not assigned to this agent")

    if reading_data.photo_url:
        prefix = f"/api/v1/files/{current_agent.user_id.hex}-"
        filename = reading_data.photo_url.removeprefix(prefix)
        if filename == reading_data.photo_url or "/" in filename or "\\" in filename:
            raise HTTPException(status_code=422, detail="Use an evidence photo uploaded by this agent")
        stored_name = reading_data.photo_url.rsplit("/", 1)[-1]
        await lock_evidence(db, stored_name)
        stored_file(stored_name)

    values = {
        "meter_id": meter.id,
        "agent_profile_id": current_agent.id,
        "reading_value": reading_data.reading_value,
        "photo_url": reading_data.photo_url,
        "notes": reading_data.notes,
        "reading_timestamp": reading_data.reading_timestamp,
    }
    if reading_data.location:
        values["location"] = func.ST_SetSRID(
            func.ST_MakePoint(reading_data.location.longitude, reading_data.location.latitude), 4326
        )

    if reading_id is None:
        new_reading = MeterReading(**values)
        db.add(new_reading)
    else:
        result = await db.execute(
            insert(MeterReading).values(id=reading_id, **values)
            .on_conflict_do_nothing(index_elements=[MeterReading.id])
            .returning(MeterReading.id)
        )
        if result.scalar_one_or_none() is None:
            replay = await replay_reading(db, reading_id, meter.id, current_agent.id)
            if replay is None:
                raise HTTPException(status_code=409, detail="Reading identifier is unavailable")
            return replay
        new_reading = await db.get(MeterReading, reading_id)

    await update_meter_summary(db, meter)
    await db.commit()
    await db.refresh(new_reading)
    return reading_response(new_reading, "Reading submitted successfully")


@router.get("/{reading_id}", response_model=ResponseModel[MeterReadingResponse])
async def get_reading(
    reading_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Get a specific meter reading by ID."""
    perms = await get_user_permissions(current_user.id, db)
    result = await db.execute(
        scope_readings(select(MeterReading).where(MeterReading.id == reading_id), current_user, perms)
    )
    reading = result.scalar_one_or_none()
    
    if not reading:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reading not found"
        )
    
    
    return ResponseModel(
        data=MeterReadingResponse(
            id=reading.id,
            meter_id=reading.meter_id,
            agent_id=reading.agent_profile_id,
            reading_value=reading.reading_value,
            photo_url=reading.photo_url,
            notes=reading.notes,
            location=reading_location(reading),
            verified=reading.verified,
            reading_timestamp=reading.reading_timestamp,
            created_at=reading.created_at
        )
    )


@router.put("/{reading_id}", response_model=ResponseModel[MeterReadingResponse])
async def update_reading(
    reading_id: UUID,
    reading_update: MeterReadingUpdate,
    current_user: User = Depends(require_permission("readings.review")),
    db: AsyncSession = Depends(get_db)
):
    """Update a meter reading (admin/manager only)."""
    result = await db.execute(select(MeterReading).where(MeterReading.id == reading_id))
    reading = result.scalar_one_or_none()
    
    if not reading:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reading not found"
        )
    
    meter = await db.scalar(select(Meter).where(Meter.id == reading.meter_id).with_for_update())
    await db.refresh(reading)

    # Update fields
    update_data = reading_update.dict(exclude_unset=True)
    if "photo_url" in update_data and update_data["photo_url"] != reading.photo_url:
        raise HTTPException(status_code=422, detail="Attached reading evidence cannot be changed")
    for field, value in update_data.items():
        if field == "location" and value:
            # Update location
            reading.location = func.ST_SetSRID(
                func.ST_MakePoint(value["longitude"], value["latitude"]), 4326
            )
        else:
            setattr(reading, field, value)
    
    await update_meter_summary(db, meter)
    await db.commit()
    await db.refresh(reading)
    
    return ResponseModel(
        data=MeterReadingResponse(
            id=reading.id,
            meter_id=reading.meter_id,
            agent_id=reading.agent_profile_id,
            reading_value=reading.reading_value,
            photo_url=reading.photo_url,
            notes=reading.notes,
            location=reading_location(reading),
            verified=reading.verified,
            reading_timestamp=reading.reading_timestamp,
            created_at=reading.created_at
        ),
        message="Reading updated successfully"
    )


@router.get("/meter/{meter_id}", response_model=ResponseModel[list[MeterReadingListResponse]])
async def get_meter_readings(
    meter_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Get all readings for a specific meter."""
    # Verify meter exists
    meter_result = await db.execute(select(Meter).where(Meter.id == meter_id))
    if not meter_result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Meter not found"
        )
    
    base_query = (
        select(MeterReading)
        .options(selectinload(MeterReading.meter), selectinload(MeterReading.agent_profile).selectinload(AgentProfile.user))
        .where(MeterReading.meter_id == meter_id)
        .order_by(MeterReading.created_at.desc())
    )
    
    perms = await get_user_permissions(current_user.id, db)
    result = await db.execute(scope_readings(base_query, current_user, perms))
    readings = result.scalars().all()
    
    return ResponseModel(
        data=[
            MeterReadingListResponse(
                id=reading.id,
                meter_id=reading.meter_id,
                agent_id=reading.agent_profile_id,
                reading_value=reading.reading_value,
                verified=reading.verified,
                reading_timestamp=reading.reading_timestamp,
                created_at=reading.created_at,
                meter={
                    "id": reading.meter.id,
                    "serial_number": reading.meter.serial_number,
                    "address": reading.meter.address
                } if reading.meter else None,
                agent={
                    "id": reading.agent.id,
                    "user": {
                        "id": reading.agent.user.id,
                        "name": reading.agent.user.name
                    } if reading.agent.user else None
                } if reading.agent else None
            ) for reading in readings
        ]
    )


@router.post("/{reading_id}/verify", response_model=ResponseModel)
async def verify_reading(
    reading_id: UUID,
    current_user: User = Depends(require_permission("readings.review")),
    db: AsyncSession = Depends(get_db)
):
    """Verify a meter reading (admin/manager only)."""
    result = await db.execute(select(MeterReading).where(MeterReading.id == reading_id))
    reading = result.scalar_one_or_none()
    
    if not reading:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Reading not found"
        )
    
    reading.verified = True
    await db.commit()
    
    return ResponseModel(message="Reading verified successfully")
