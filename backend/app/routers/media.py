
import logging
import tempfile
import uuid
from pathlib import Path

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
)
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app.config import get_settings
from app.db import get_db
from app.deps import current_user
from app.models.media import Media
from app.models.pet import Pet
from app.models.user import User
from app.schemas.media import MediaOut

from app.services.storage_service import (
    upload_file,
    download_file,
    delete_file,
)


router = APIRouter(prefix="/api/media", tags=["media"])

logger = logging.getLogger(__name__)

CHUNK_SIZE = 1024 * 1024


def output(record):
    return MediaOut(
        id=record.id,
        pet_id=record.pet_id,
        animal_type=record.animal_type,
        media_type=record.media_type,
        original_filename=record.original_filename,
        content_type=record.content_type,
        created_at=record.created_at,
        url=f"/api/media/{record.id}/file",
    )


# --------------------------------------------------
# Upload media
# --------------------------------------------------

@router.post("", response_model=MediaOut, status_code=201)
def upload(
    file: UploadFile = File(...),
    animal_type: str = Form(...),
    pet_id: uuid.UUID | None = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    settings = get_settings()
    animal_type = animal_type.lower()

    if animal_type != "dog":
        raise HTTPException(
            422,
            "animal_type must be dog.",
        )

    if pet_id:
        pet = db.get(Pet, pet_id)

        if pet is None or pet.user_id != user.id:
            raise HTTPException(404, "Pet not found.")

        if pet.species != animal_type:
            raise HTTPException(
                422,
                "Pet species does not match media type.",
            )

    content_type = file.content_type or ""
    media_type = content_type.split("/", 1)[0]

    if media_type not in {"image", "video", "audio"}:
        raise HTTPException(
            415,
            "Upload an image, video, or audio file.",
        )

    original = Path(file.filename or "upload").name[:255]
    suffix = Path(original).suffix.lower()[:16]
    stored = f"{uuid.uuid4()}{suffix}"

    max_bytes = settings.max_upload_mb * 1024 * 1024
    total_bytes = 0

    with tempfile.TemporaryDirectory(
        prefix="pawai_upload_"
    ) as directory:

        local_path = Path(directory) / stored

        with local_path.open("wb") as destination:
            while True:
                chunk = file.file.read(CHUNK_SIZE)

                if not chunk:
                    break

                total_bytes += len(chunk)

                if total_bytes > max_bytes:
                    raise HTTPException(
                        413,
                        f"Maximum upload size is "
                        f"{settings.max_upload_mb} MB.",
                    )

                destination.write(chunk)

        if total_bytes == 0:
            raise HTTPException(
                422,
                "Uploaded file is empty.",
            )

        try:
            upload_file(
                local_path,
                stored,
                content_type,
            )

        except Exception:
            logger.exception("Media upload failed.")

            raise HTTPException(
                503,
                "Media storage is temporarily unavailable.",
            )

    record = Media(
        user_id=user.id,
        pet_id=pet_id,
        animal_type=animal_type,
        media_type=media_type,
        original_filename=original,
        stored_filename=stored,
        content_type=content_type,
    )

    try:
        db.add(record)
        db.commit()

    except Exception:
        db.rollback()

        try:
            delete_file(stored)
        except Exception:
            logger.exception(
                "Failed to clean up uploaded media."
            )

        logger.exception("Media database insert failed.")

        raise HTTPException(
            500,
            "Failed to save media record.",
        )

    db.refresh(record)

    return output(record)


# --------------------------------------------------
# List user media
# --------------------------------------------------

@router.get("", response_model=list[MediaOut])
def list_media(
    animal_type: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    query = (
        select(Media)
        .where(Media.user_id == user.id)
        .order_by(Media.created_at.desc())
    )

    if animal_type:
        query = query.where(
            Media.animal_type == animal_type.lower()
        )

    return [
        output(item)
        for item in db.scalars(query).all()
    ]


# --------------------------------------------------
# Verify media ownership
# --------------------------------------------------

def owned(db, media_id, user):
    record = db.get(Media, media_id)

    if record is None or record.user_id != user.id:
        raise HTTPException(404, "Media not found.")

    return record


# --------------------------------------------------
# Download media
# --------------------------------------------------

@router.get("/{media_id}/file")
def download(
    media_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    record = owned(db, media_id, user)

    directory = tempfile.TemporaryDirectory(
        prefix="pawai_download_"
    )

    local_path = (
        Path(directory.name)
        / record.stored_filename
    )

    try:
        download_file(
            record.stored_filename,
            local_path,
        )

    except Exception:
        directory.cleanup()

        logger.exception("Media download failed.")

        raise HTTPException(
            503,
            "Unable to retrieve stored media.",
        )

    return FileResponse(
        local_path,
        media_type=record.content_type,
        filename=record.original_filename,
        background=BackgroundTask(directory.cleanup),
    )


# --------------------------------------------------
# Delete media
# --------------------------------------------------

@router.delete("/{media_id}", status_code=204)
def delete(
    media_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    record = owned(db, media_id, user)

    try:
        delete_file(record.stored_filename)

    except Exception:
        logger.exception("Media deletion failed.")

        raise HTTPException(
            503,
            "Unable to delete stored media.",
        )

    db.delete(record)
    db.commit()
