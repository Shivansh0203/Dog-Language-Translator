

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse

from app.config import get_settings
from app.services.request_limit import RequestSizeLimitMiddleware
from app.routers import (
    auth,
    contact,
    media,
    pets,
    analysis,
    chat,
    mobile_camera,
)


# --------------------------------------------------
# Application configuration
# --------------------------------------------------

settings = get_settings()

app = FastAPI(
    title="PawAI API",
    version="0.1.0",
)
app.add_middleware(
    RequestSizeLimitMiddleware,
    max_bytes=(settings.max_upload_mb + 1) * 1024 * 1024,
)

# --------------------------------------------------
# CORS middleware
# --------------------------------------------------

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --------------------------------------------------
# API routers
# --------------------------------------------------

app.include_router(auth.router)
app.include_router(pets.router)
app.include_router(contact.router)
app.include_router(media.router)
app.include_router(analysis.router)
app.include_router(chat.router)
app.include_router(mobile_camera.router)


# --------------------------------------------------
# Health check
# --------------------------------------------------

@app.get("/api/health")
def health():
    return {"status": "ok"}


# --------------------------------------------------
# Frontend directory configuration
# --------------------------------------------------

FRONTEND_DIR = (
    Path(__file__).resolve().parents[2]
    / "frontend"
)


# --------------------------------------------------
# Frontend landing page
# --------------------------------------------------

@app.get("/", include_in_schema=False)
def frontend_landing():
    return RedirectResponse(
        url="/dog/landing-page.html"
    )


@app.get("/dog", include_in_schema=False)
@app.get("/dog/", include_in_schema=False)
def dog_landing():
    return RedirectResponse(
        url="/dog/landing-page.html"
    )


# --------------------------------------------------
# Serve static frontend assets
# --------------------------------------------------

app.mount(
    "/assets",
    StaticFiles(
        directory=str(FRONTEND_DIR / "assets")
    ),
    name="assets",
)


# --------------------------------------------------
# Serve dog frontend pages
# --------------------------------------------------

app.mount(
    "/dog",
    StaticFiles(
        directory=str(FRONTEND_DIR / "dog")
    ),
    name="dog",
)
