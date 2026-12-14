from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from io import BytesIO
from pathlib import Path
from uuid import UUID, uuid4
from PIL import Image, UnidentifiedImageError
from sqlalchemy import func, select
from starlette.concurrency import run_in_threadpool
from app.models import AgentProfile, MeterReading
from app.database import get_db
from app.auth.dependencies import get_current_user, get_user_permissions, require_permission
from app.config import settings
from app.models.user import User
from app.schemas.common import ResponseModel

router = APIRouter()


IMAGE_FORMATS = {"JPEG": ("image/jpeg", ".jpg"), "PNG": ("image/png", ".png"), "WEBP": ("image/webp", ".webp")}


def stored_file(filename: str) -> Path:
    root = Path(settings.upload_dir).resolve()
    path = root / filename
    if path.name != filename or path.is_symlink() or not path.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return path


async def lock_evidence(db: AsyncSession, filename: str) -> None:
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(filename, 0))))


def save_photo(
    content: bytes, declared_type: str | None, owner_id: UUID, root: Path | None = None,
) -> str:
    try:
        with Image.open(BytesIO(content), formats=list(IMAGE_FORMATS)) as image:
            media_type, extension = IMAGE_FORMATS[image.format]
            if (
                media_type != declared_type
                or media_type not in settings.allowed_image_types
                or image.width * image.height > 25_000_000
            ):
                raise HTTPException(status_code=400, detail="Invalid image")
            image.load()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise HTTPException(status_code=400, detail="Invalid image") from exc

    root = root if root is not None else Path(settings.upload_dir)
    root.mkdir(parents=True, exist_ok=True)
    filename = f"{owner_id.hex}-{uuid4()}{extension}"
    path = root / filename
    try:
        with path.open("xb") as output:
            output.write(content)
    except OSError:
        path.unlink(missing_ok=True)
        raise
    return filename


@router.post("/upload/photo", response_model=ResponseModel)
async def upload_photo(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
):
    content = await file.read(settings.max_file_size + 1)
    if len(content) > settings.max_file_size:
        raise HTTPException(status_code=413, detail="Image exceeds the upload size limit")
    filename = await run_in_threadpool(save_photo, content, file.content_type, current_user.id)
    return ResponseModel(
        data={"file_url": f"/api/v1/files/{filename}", "filename": filename},
        message="File uploaded successfully",
    )


@router.post("/upload/document", response_model=ResponseModel)
async def upload_document(current_user: User = Depends(require_permission("readings.review"))):
    raise HTTPException(status_code=501, detail="General document uploads are archived")


@router.get("/{filename}")
async def get_file(
    filename: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    perms = await get_user_permissions(current_user.id, db)
    if "readings.review" not in perms:
        if not filename.startswith(f"{current_user.id.hex}-"):
            raise HTTPException(status_code=404, detail="File not found")
        reading_id = await db.scalar(
            select(MeterReading.id)
            .join(AgentProfile, MeterReading.agent_profile_id == AgentProfile.id)
            .where(AgentProfile.user_id == current_user.id, MeterReading.photo_url == f"/api/v1/files/{filename}")
            .limit(1)
        )
        if reading_id is None:
            raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(stored_file(filename), headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


@router.delete("/{filename}", response_model=ResponseModel)
async def delete_file(
    filename: str,
    current_user: User = Depends(require_permission("readings.review")),
    db: AsyncSession = Depends(get_db),
):
    await lock_evidence(db, filename)
    linked = await db.scalar(
        select(MeterReading.id)
        .where(MeterReading.photo_url == f"/api/v1/files/{filename}")
        .limit(1)
    )
    if linked is not None:
        raise HTTPException(status_code=409, detail="This photo is attached to a reading")
    path = stored_file(filename)
    await run_in_threadpool(path.unlink, missing_ok=True)
    return ResponseModel(message="File deleted successfully")
