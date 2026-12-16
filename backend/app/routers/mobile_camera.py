
import asyncio
import secrets
import time
from typing import Dict

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    WebSocket,
    WebSocketDisconnect,
)

from app.routers.media import current_user


router = APIRouter(
    prefix="/api/mobile",
    tags=["mobile-camera"],
)

mobile_sessions: Dict[str, dict] = {}
websocket_connections: Dict[str, Dict[str, WebSocket]] = {}

SESSION_EXPIRY_SECONDS = 10 * 60
MAX_ACTIVE_SESSIONS = 50
MAX_SESSIONS_PER_USER = 3
MAX_MESSAGE_BYTES = 65536


def session_expired(session):

    return (
        time.monotonic() - session["created_at"]
        >= SESSION_EXPIRY_SECONDS
    )


def cleanup_expired_sessions():

    expired = [
        session_id
        for session_id, session in mobile_sessions.items()
        if session_expired(session)
    ]

    for session_id in expired:
        mobile_sessions.pop(session_id, None)


def validate_session(session_id, token):

    cleanup_expired_sessions()

    session = mobile_sessions.get(session_id)

    if session is None:
        raise HTTPException(
            status_code=404,
            detail="Mobile camera session not found or expired.",
        )

    if not secrets.compare_digest(
        session["token"],
        token.encode("utf-8"),
    ):
        raise HTTPException(
            status_code=403,
            detail="Invalid mobile camera session token.",
        )

    return session


@router.post("/session")
async def create_mobile_session(
    user=Depends(current_user),
):

    cleanup_expired_sessions()

    if len(mobile_sessions) >= MAX_ACTIVE_SESSIONS:
        raise HTTPException(
            status_code=429,
            detail="Too many active mobile camera sessions.",
        )

    user_id = str(user.id)

    user_sessions = sum(
        session["user_id"] == user_id
        for session in mobile_sessions.values()
    )

    if user_sessions >= MAX_SESSIONS_PER_USER:
        raise HTTPException(
            status_code=429,
            detail="Too many pairing sessions. Try again later.",
        )

    session_id = secrets.token_urlsafe(16)
    session_token = secrets.token_urlsafe(32)

    mobile_sessions[session_id] = {
        "token": session_token.encode("utf-8"),
        "user_id": user_id,
        "created_at": time.monotonic(),
        "laptop_connected": False,
        "mobile_connected": False,
        "recording": False,
        "status": "waiting",
    }

    return {
        "session_id": session_id,
        "session_token": session_token,
        "status": "waiting",
        "expires_in": SESSION_EXPIRY_SECONDS,
    }


@router.get("/session/{session_id}")
async def get_mobile_session(
    session_id: str,
    token: str,
):

    session = validate_session(session_id, token)

    return {
        "session_id": session_id,
        "status": session["status"],
        "laptop_connected": session["laptop_connected"],
        "mobile_connected": session["mobile_connected"],
        "recording": session["recording"],
    }


@router.post("/session/{session_id}/submit")
async def submit_recording(
    session_id: str,
    token: str,
):

    session = validate_session(session_id, token)

    session["recording"] = True
    session["status"] = "submitted"

    connections = websocket_connections.get(
        session_id, {}
    )

    laptop_socket = connections.get("laptop")

    if laptop_socket is not None:
        try:
            await laptop_socket.send_json({
                "type": "recording_submitted",
                "session_id": session_id,
                "status": "submitted",
            })
        except Exception:
            pass

    return {
        "success": True,
        "message": "Recording submitted successfully.",
        "status": "submitted",
    }


@router.websocket("/ws/{session_id}")
async def mobile_camera_websocket(
    websocket: WebSocket,
    session_id: str,
    role: str,
    token: str = "",
):

    if role not in {"laptop", "mobile"}:
        await websocket.close(code=1008)
        return

    try:
        session = validate_session(
            session_id, token
        )
    except HTTPException:
        await websocket.close(code=1008)
        return

    await websocket.accept()

    connections = websocket_connections.setdefault(
        session_id, {}
    )

    old_connection = connections.get(role)

    connections[role] = websocket

    session[f"{role}_connected"] = True

    try:

        if old_connection is not None:
            try:
                await old_connection.close(code=1000)
            except Exception:
                pass

        await websocket.send_json({
            "type": "connected",
            "role": role,
            "session_id": session_id,
        })

        if (
            "laptop" in connections
            and "mobile" in connections
        ):

            session["status"] = "connected"

            for client_role, client_socket in list(
                connections.items()
            ):
                try:
                    await client_socket.send_json({
                        "type": "peer_connected",
                        "peer": (
                            "mobile"
                            if client_role == "laptop"
                            else "laptop"
                        ),
                    })
                except Exception:
                    pass

        while True:

            remaining = (
                SESSION_EXPIRY_SECONDS
                - (
                    time.monotonic()
                    - session["created_at"]
                )
            )

            if remaining <= 0:
                await websocket.close(code=1008)
                break

            try:
                raw_message = await asyncio.wait_for(
                    websocket.receive_text(),
                    timeout=remaining,
                )
            except asyncio.TimeoutError:
                await websocket.close(code=1008)
                break

            if (
                len(raw_message.encode("utf-8"))
                > MAX_MESSAGE_BYTES
            ):
                await websocket.close(code=1009)
                break

            import json

            try:
                message = json.loads(raw_message)
            except ValueError:
                await websocket.close(code=1007)
                break

            if not isinstance(message, dict):
                await websocket.close(code=1007)
                break

            if session_expired(session):
                await websocket.close(code=1008)
                break

            if connections.get(role) is not websocket:
                break

            target_role = (
                "mobile"
                if role == "laptop"
                else "laptop"
            )

            target_socket = connections.get(target_role)

            if target_socket is not None:
                try:
                    await target_socket.send_json({
                        **message,
                        "from": role,
                    })
                except Exception:
                    pass

    except WebSocketDisconnect:
        pass

    finally:

        connections = websocket_connections.get(
            session_id, {}
        )

        if connections.get(role) is websocket:

            connections.pop(role, None)

            session[f"{role}_connected"] = False

        if not connections:

            websocket_connections.pop(
                session_id, None
            )

            mobile_sessions.pop(
                session_id, None
            )
