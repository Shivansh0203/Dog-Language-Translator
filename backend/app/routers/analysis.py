
import uuid
import logging
from threading import Lock

from fastapi import APIRouter, Depends, HTTPException
from starlette.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import current_user
from app.models.media import Media
from app.models.user import User
from app.services.gemini_services import generate_sentence
from app.services.ml_inference import predict_video
from app.services.storage_service import temporary_media_file


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/analyze",
    tags=["analysis"],
)

# Limit concurrent analyses to conserve server memory.
analysis_lock = Lock()


def process_video(stored_filename):

    if not analysis_lock.acquire(blocking=False):
        raise HTTPException(
            status_code=429,
            detail="Another video is being analyzed. "
                   "Please try again shortly.",
        )

    try:

        # Download media from storage.
        # Automatically remove the temporary copy afterward.

        with temporary_media_file(stored_filename) as video_path:

            # Run LiteRT ML inference.

            try:
                result = predict_video(video_path)

            except ValueError as e:
                raise HTTPException(
                    status_code=422,
                    detail=str(e),
                )

            except Exception:
                logger.exception("ML inference failed")

                raise HTTPException(
                    status_code=500,
                    detail="Video analysis failed.",
                )

            # Generate Gemini interpretation.

            try:
                ai_sentence = generate_sentence(
                    video_path,
                    result,
                )

                result["ai_interpretation"] = ai_sentence

            except Exception:
                logger.exception("AI interpretation failed")

                result["ai_interpretation"] = None

            return result

    except HTTPException:
        raise

    except Exception:
        logger.exception("Media retrieval or processing failed")

        raise HTTPException(
            status_code=503,
            detail="Unable to retrieve or process stored media.",
        )

    finally:
        analysis_lock.release()


@router.post("/{media_id}")
async def analyze_media(
    media_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):

    # Find media and verify ownership.

    media = db.get(Media, media_id)

    if media is None or media.user_id != user.id:
        raise HTTPException(
            status_code=404,
            detail="Media not found.",
        )

    # Validate animal and media type.

    if media.animal_type != "dog":
        raise HTTPException(
            status_code=422,
            detail="Only dog analysis is currently supported.",
        )

    if media.media_type != "video":
        raise HTTPException(
            status_code=422,
            detail="This endpoint currently expects a video.",
        )

    # Retrieve and analyze the video.

    result = await run_in_threadpool(
        process_video,
        media.stored_filename,
    )

    # Return analysis result.

    return {
        "media_id": str(media.id),
        "filename": media.original_filename,
        "media_type": media.media_type,
        "result": result,
    }
