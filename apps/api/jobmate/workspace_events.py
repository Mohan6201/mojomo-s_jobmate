import logging
from contextlib import aclosing
from typing import Annotated

from anyio import CapacityLimiter, WouldBlock
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from psycopg import AsyncConnection, OperationalError
from starlette.concurrency import run_in_threadpool

from .auth import require_owner

LOG = logging.getLogger(__name__)
LISTENERS = CapacityLimiter(4)
router = APIRouter(prefix="/api", tags=["Workspace"])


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
            yield "event: refresh\ndata: {}\n\n"
            while True:
                # Heartbeats keep idle streams open and bound how long a revoked
                # session can stay connected. Only refresh signals leave the DB.
                async with aclosing(listener.notifies(timeout=15, stop_after=1)) as notifications:
                    changed = await anext(notifications, None)
                await run_in_threadpool(require_owner, request)
                if changed is None:
                    yield ": heartbeat\n\n"
                else:
                    yield "event: refresh\ndata: {}\n\n"
    except HTTPException as exc:
        if exc.status_code != 401:
            raise
        yield "event: signed-out\ndata: {}\n\n"
    except OperationalError:
        LOG.warning("Workspace event connection interrupted")
    finally:
        LISTENERS.release_on_behalf_of(reservation)


@router.get("/workspace/events", response_class=StreamingResponse)
async def workspace_events(request: Request, _owner: Annotated[int, Depends(require_owner)]):
    return StreamingResponse(event_stream(request), media_type="text/event-stream",
                             headers={"X-Accel-Buffering": "no"})
