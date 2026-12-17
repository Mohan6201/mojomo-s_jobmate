import json
import logging
from contextlib import aclosing
from typing import Annotated

from anyio import CapacityLimiter, WouldBlock
from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from psycopg import AsyncConnection, OperationalError
from starlette.concurrency import run_in_threadpool

from .auth import COOKIE, require_owner, session_digest
from .db import connect

LOG = logging.getLogger(__name__)
LISTENERS = CapacityLimiter(32)
router = APIRouter(prefix="/api", tags=["Workspace"])
ws_router = APIRouter(tags=["Workspace WebSocket"])


def format_event(payload: str | None) -> str:
    scope = (payload or "all").strip() or "all"
    data = json.dumps({"scope": scope})
    return f"event: refresh\ndata: {data}\n\n"


async def event_stream(request):
    yield "retry: 5000\n\n"
    reservation = object()
    try:
        LISTENERS.acquire_on_behalf_of_nowait(reservation)
    except WouldBlock:
        return
    try:
        async with await AsyncConnection.connect(autocommit=True, connect_timeout=5) as listener:
            await listener.execute("LISTEN jobmate_workspace")
            yield format_event("connected")
            while True:
                async with aclosing(listener.notifies(timeout=15, stop_after=1)) as notifications:
                    changed = await anext(notifications, None)
                await run_in_threadpool(require_owner, request)
                if changed is None:
                    yield ": heartbeat\n\n"
                else:
                    yield format_event(changed.payload)
    except HTTPException as exc:
        if exc.status_code != 401:
            raise
        yield "event: signed-out\ndata: {}\n\n"
    except OperationalError:
        LOG.warning("Workspace event connection interrupted")
    finally:
        LISTENERS.release_on_behalf_of(reservation)


def _valid_ws_owner(websocket: WebSocket) -> int | None:
    token = websocket.cookies.get(COOKIE, "")
    if len(token) != 43:
        return None
    with connect() as db:
        row = db.execute(
            "SELECT owner_id FROM sessions WHERE token_digest = %s AND expires_at > now()",
            (session_digest(token),),
        ).fetchone()
    return row["owner_id"] if row else None


@ws_router.websocket("/ws/workspace")
async def workspace_websocket(websocket: WebSocket):
    owner = await run_in_threadpool(_valid_ws_owner, websocket)
    if owner is None:
        await websocket.close(code=1008)
        return
    await websocket.accept()
    reservation = object()
    try:
        LISTENERS.acquire_on_behalf_of_nowait(reservation)
    except WouldBlock:
        await websocket.close(code=1013)
        return
    try:
        async with await AsyncConnection.connect(autocommit=True, connect_timeout=5) as listener:
            await listener.execute("LISTEN jobmate_workspace")
            await websocket.send_json({"type": "connected", "scope": "all"})
            while True:
                async with aclosing(listener.notifies(timeout=15, stop_after=1)) as notifications:
                    changed = await anext(notifications, None)
                still_owner = await run_in_threadpool(_valid_ws_owner, websocket)
                if still_owner is None:
                    await websocket.send_json({"type": "signed-out"})
                    await websocket.close(code=1008)
                    return
                if changed is None:
                    await websocket.send_json({"type": "ping"})
                else:
                    scope = (changed.payload or "all").strip() or "all"
                    await websocket.send_json({"type": "refresh", "scope": scope})
    except (WebSocketDisconnect, OperationalError):
        pass
    finally:
        LISTENERS.release_on_behalf_of(reservation)


@router.get("/workspace/events", response_class=StreamingResponse)
async def workspace_events(request: Request, _owner: Annotated[int, Depends(require_owner)]):
    return StreamingResponse(event_stream(request), media_type="text/event-stream",
                             headers={"X-Accel-Buffering": "no"})
