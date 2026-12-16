
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

import httpx

from app.config import get_settings


MEDIA_DIR = Path(__file__).resolve().parents[2] / "media"


class StorageError(RuntimeError):
    pass


def use_cloud_storage():
    backend = get_settings().media_storage_backend.lower()

    if backend not in {"local", "supabase"}:
        raise StorageError("Invalid storage backend.")

    return backend == "supabase"


def validate_filename(filename):
    if not filename or filename in {".", ".."}:
        raise StorageError("Invalid storage filename.")

    if "/" in filename or "\\" in filename:
        raise StorageError("Invalid storage filename.")


def storage_headers():
    settings = get_settings()
    key = settings.supabase_secret_key

    if not settings.supabase_url or not key:
        raise StorageError(
            "Supabase credentials are not configured."
        )

    headers = {"apikey": key}

    # Support legacy service_role JWT keys.
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"

    return headers


def object_url(filename, authenticated=False):
    validate_filename(filename)

    settings = get_settings()
    base = settings.supabase_url.rstrip("/")
    bucket = quote(settings.supabase_storage_bucket, safe="")
    filename = quote(filename, safe="")

    route = "object/authenticated" if authenticated else "object"

    return f"{base}/storage/v1/{route}/{bucket}/{filename}"


def check_response(response, operation):
    if not response.is_success:
        raise StorageError(
            f"Storage {operation} failed "
            f"(HTTP {response.status_code})."
        )


def upload_file(source_path, filename, content_type=None):
    validate_filename(filename)

    source_path = Path(source_path)

    if not source_path.is_file():
        raise StorageError("Source file not found.")

    settings = get_settings()
    max_bytes = settings.max_upload_mb * 1024 * 1024

    if source_path.stat().st_size > max_bytes:
        raise StorageError("File exceeds upload size limit.")

    if not use_cloud_storage():
        MEDIA_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_path, MEDIA_DIR / filename)
        return

    headers = storage_headers()
    headers["Content-Type"] = (
        content_type or "application/octet-stream"
    )
    headers["x-upsert"] = "false"

    with source_path.open("rb") as source:
        response = httpx.post(
            object_url(filename),
            headers=headers,
            content=source,
            timeout=60.0,
        )

    check_response(response, "upload")


def download_file(filename, destination):
    validate_filename(filename)

    destination = Path(destination)

    if not use_cloud_storage():
        source = MEDIA_DIR / filename

        if not source.is_file():
            raise StorageError("Stored file not found.")

        shutil.copyfile(source, destination)
        return destination

    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    downloaded = 0

    try:
        with httpx.stream(
            "GET",
            object_url(filename, authenticated=True),
            headers=storage_headers(),
            timeout=60.0,
        ) as response:

            check_response(response, "download")

            with destination.open("wb") as output:
                for chunk in response.iter_bytes():
                    downloaded += len(chunk)

                    if downloaded > max_bytes:
                        raise StorageError(
                            "Downloaded file exceeds size limit."
                        )

                    output.write(chunk)

    except Exception:
        destination.unlink(missing_ok=True)
        raise

    return destination


def delete_file(filename):
    validate_filename(filename)

    if not use_cloud_storage():
        (MEDIA_DIR / filename).unlink(missing_ok=True)
        return

    settings = get_settings()
    base = settings.supabase_url.rstrip("/")
    bucket = quote(settings.supabase_storage_bucket, safe="")

    response = httpx.request(
        "DELETE",
        f"{base}/storage/v1/object/{bucket}",
        headers=storage_headers(),
        json={"prefixes": [filename]},
        timeout=30.0,
    )

    check_response(response, "delete")


@contextmanager
def temporary_media_file(filename):
    validate_filename(filename)

    with tempfile.TemporaryDirectory(
        prefix="pawai_media_"
    ) as directory:

        local_path = Path(directory) / filename

        download_file(filename, local_path)

        yield local_path
