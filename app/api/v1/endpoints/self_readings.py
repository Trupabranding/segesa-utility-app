from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints
from redis.exceptions import RedisError
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.api.v1.endpoints.files import save_photo
from app.auth.dependencies import require_permission
from app.auth.sessions import redis
from app.auth.local_store import LocalStore
from app.config import settings
from app.database import get_db
from app.models.meter import Meter, MeterStatus
from app.models.self_reading import SelfReading, SelfReadingLink
from app.models.user import User

router = APIRouter()
Reference = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Token = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")]
RATE_LIMIT = """
local attempts = redis.call('INCR', KEYS[1])
if attempts == 1 then redis.call('EXPIRE', KEYS[1], 60) end
return attempts
"""


class NewLink(BaseModel):
    meter_id: UUID
    account_ref: Reference
    cycle_ref: Reference
    opens_at: AwareDatetime
    closes_at: AwareDatetime


class ResolveLink(BaseModel):
    token: Token


class Review(BaseModel):
    decision: Literal["validated", "rejected"]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


def now():
    return datetime.now(timezone.utc)


def digest(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def private_response(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"


def photo_root() -> Path:
    return Path(settings.upload_dir).resolve() / "self-readings"


async def throttle(request: Request, token_digest: str) -> None:
    client = request.client.host if request.client else "unknown"
    limits = ((f"ip:{digest(client)}", 60), (f"link:{token_digest}", 12))
    try:
        for key, maximum in limits:
            budget_key = f"seg:autolectura:{key}"
            if isinstance(redis, LocalStore):
                attempts, _ = await redis.increment(budget_key, 60)
            else:
                attempts = await redis.eval(RATE_LIMIT, 1, budget_key)
            if attempts > maximum:
                raise HTTPException(status_code=429, detail="Try again later", headers={"Retry-After": "60"})
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="Reading service unavailable") from exc


def unavailable() -> HTTPException:
    return HTTPException(status_code=404, detail="Reading link unavailable", headers={"Cache-Control": "no-store"})


async def resolve(db: AsyncSession, token_digest: str, *, lock: bool = False):
    query = (
        select(SelfReadingLink, Meter.serial_number)
        .join(Meter, Meter.id == SelfReadingLink.meter_id)
        .where(
            SelfReadingLink.token_digest == token_digest,
            SelfReadingLink.revoked_at.is_(None),
            Meter.status == MeterStatus.ACTIVE,
        )
    )
    if lock:
        query = query.with_for_update(of=SelfReadingLink)
    row = (await db.execute(query)).one_or_none()
    if row is None or not row[0].opens_at <= now() < row[0].closes_at:
        raise unavailable()
    return row


def receipt(reading: SelfReading):
    return {
        "receipt": reading.id,
        "status": reading.status,
        "received_at": reading.received_at,
    }


@router.post("/links", status_code=201)
async def issue_link(
    payload: NewLink,
    response: Response,
    current_user: User = Depends(require_permission("autolectura.review")),
    db: AsyncSession = Depends(get_db),
):
    private_response(response)
    if payload.opens_at >= payload.closes_at or payload.closes_at <= now():
        raise HTTPException(status_code=422, detail="Invalid reading window")
    meter = await db.get(Meter, payload.meter_id)
    if meter is None or meter.status != MeterStatus.ACTIVE:
        raise HTTPException(status_code=404, detail="Meter unavailable")

    token = token_urlsafe(32)
    statement = insert(SelfReadingLink).values(
        id=uuid4(), token_digest=digest(token), issued_by=current_user.id,
        **payload.model_dump(),
    )
    link_id = await db.scalar(statement.on_conflict_do_nothing(
        constraint="uq_self_reading_link_scope",
    ).returning(SelfReadingLink.id))
    if link_id is None:
        raise HTTPException(status_code=409, detail="A link already exists for this meter and cycle")
    await db.commit()
    return {"id": link_id, "token": token, "closes_at": payload.closes_at}


@router.post("/links/{link_id}/revoke", status_code=204)
async def revoke_link(
    link_id: UUID,
    current_user: User = Depends(require_permission("autolectura.review")),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(update(SelfReadingLink).where(
        SelfReadingLink.id == link_id, SelfReadingLink.revoked_at.is_(None),
    ).values(revoked_at=now()).returning(SelfReadingLink.id))
    if result.scalar_one_or_none() is None:
        raise unavailable()
    await db.commit()


@router.post("/resolve")
async def resolve_link(
    payload: ResolveLink, request: Request, response: Response,
    db: AsyncSession = Depends(get_db),
):
    private_response(response)
    token_digest = digest(payload.token)
    await throttle(request, token_digest)
    link, serial = await resolve(db, token_digest)
    return {"meter_serial": serial, "closes_at": link.closes_at}


@router.post("/readings", status_code=201)
async def submit(
    request: Request,
    response: Response,
    token: Annotated[Token, Form()],
    submission_id: Annotated[UUID, Form()],
    reading: Annotated[Decimal, Form(ge=0, max_digits=16, decimal_places=4, allow_inf_nan=False)],
    latitude: Annotated[float, Form(ge=-90, le=90)],
    longitude: Annotated[float, Form(ge=-180, le=180)],
    accuracy: Annotated[float, Form(ge=0, le=100)],
    photo: Annotated[UploadFile, File()],
    db: AsyncSession = Depends(get_db),
):
    private_response(response)
    token_digest = digest(token)
    await throttle(request, token_digest)
    link, _ = await resolve(db, token_digest)
    # Serialize submissions across all meters registered to this account and cycle.
    scope = digest(f"{len(link.account_ref)}:{link.account_ref}{link.cycle_ref}")
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(scope, 0))))
    link, _ = await resolve(db, token_digest, lock=True)

    prior = await db.scalar(select(SelfReading).where(
        SelfReading.link_id == link.id, SelfReading.submission_id == submission_id,
    ))
    if prior is not None:
        response.status_code = 200
        return receipt(prior)

    count = await db.scalar(select(func.count()).select_from(SelfReading).join(
        SelfReadingLink, SelfReadingLink.id == SelfReading.link_id,
    ).where(SelfReadingLink.account_ref == link.account_ref, SelfReadingLink.cycle_ref == link.cycle_ref))
    if count >= 3:
        raise HTTPException(status_code=409, detail="Reading submission limit reached")

    content = await photo.read(settings.max_file_size + 1)
    if len(content) > settings.max_file_size:
        raise HTTPException(status_code=413, detail="Image exceeds the upload size limit")
    await db.execute(update(SelfReading).where(
        SelfReading.link_id == link.id, SelfReading.status == "pending",
    ).values(status="superseded"))

    filename = await run_in_threadpool(save_photo, content, photo.content_type, link.id, photo_root())
    received = SelfReading(
        id=uuid4(), link_id=link.id, submission_id=submission_id,
        reading=reading, latitude=latitude, longitude=longitude, accuracy=accuracy,
        photo_filename=filename, status="pending", received_at=now(),
    )
    db.add(received)
    try:
        await db.flush()
    except Exception:
        await run_in_threadpool((photo_root() / filename).unlink, missing_ok=True)
        raise
    result = receipt(received)
    await db.commit()
    return result


@router.get("/review")
async def review_queue(
    response: Response,
    offset: int = 0,
    current_user: User = Depends(require_permission("autolectura.review")),
    db: AsyncSession = Depends(get_db),
):
    private_response(response)
    if offset < 0:
        raise HTTPException(status_code=422, detail="Invalid offset")
    rows = await db.execute(
        select(SelfReading, SelfReadingLink.meter_id)
        .join(SelfReadingLink, SelfReadingLink.id == SelfReading.link_id)
        .where(SelfReading.status == "pending")
        .order_by(SelfReading.received_at, SelfReading.id).offset(offset).limit(51)
    )
    pending = rows.all()
    return {
        "items": [
            {**receipt(item), "meter_id": meter_id, "reading": str(item.reading),
             "latitude": item.latitude, "longitude": item.longitude, "accuracy": item.accuracy}
            for item, meter_id in pending[:50]
        ],
        "has_next": len(pending) > 50,
    }


@router.get("/review/{reading_id}/photo")
async def review_photo(
    reading_id: UUID,
    current_user: User = Depends(require_permission("autolectura.review")),
    db: AsyncSession = Depends(get_db),
):
    item = await db.get(SelfReading, reading_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Photo not found")
    path = photo_root() / item.photo_filename
    if path.name != item.photo_filename or path.is_symlink() or not path.is_file():
        raise HTTPException(status_code=404, detail="Photo not found")
    return FileResponse(path, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/review/{reading_id}")
async def review_reading(
    reading_id: UUID,
    payload: Review,
    response: Response,
    current_user: User = Depends(require_permission("autolectura.review")),
    db: AsyncSession = Depends(get_db),
):
    private_response(response)
    result = await db.execute(update(SelfReading).where(
        SelfReading.id == reading_id, SelfReading.status == "pending",
    ).values(
        status=payload.decision, reviewed_by=current_user.id,
        reviewed_at=now(), review_reason=payload.reason,
    ).returning(SelfReading.id))
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=409, detail="Reading is no longer pending")
    await db.commit()
    return {"receipt": reading_id, "status": payload.decision}
