"""WebSocket route — fans out the latest telemetry snapshot to clients."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

if TYPE_CHECKING:
    from ..fanout import Fanout

log = logging.getLogger(__name__)

router = APIRouter()

# How often to send a heartbeat ping to keep the connection alive.
HEARTBEAT_INTERVAL_S = 15


@router.websocket('/ws')
async def telemetry_ws(websocket: WebSocket, fanout: 'Fanout' = None) -> None:
    # FastAPI doesn't pass `fanout` via dependency injection in our setup —
    # it's attached to app.state. We resolve it here.
    if fanout is None:
        fanout = websocket.app.state.fanout
    await websocket.accept()
    queue = fanout.subscribe(websocket)

    # Send "hello" with the latest snapshot (or null) so the client renders
    # something immediately, even if it connected between packets.
    latest = fanout.latest()
    try:
        await websocket.send_text(
            json.dumps({'type': 'hello', 'snapshot': latest})
        )
    except Exception:  # noqa: BLE001
        fanout.unsubscribe(websocket)
        return

    try:
        while True:
            # Race the queue against a heartbeat interval so we can keep
            # the connection warm even when telemetry is silent (e.g.,
            # paused in the game menu).
            get_task = asyncio.create_task(queue.get())
            heartbeat_task = asyncio.create_task(asyncio.sleep(HEARTBEAT_INTERVAL_S))
            done, pending = await asyncio.wait(
                {get_task, heartbeat_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            for t in pending:
                t.cancel()
            if get_task in done:
                snapshot = get_task.result()
                await websocket.send_text(
                    json.dumps({'type': 'snapshot', 'snapshot': snapshot})
                )
            else:
                # Heartbeat tick — just send a tiny ping.
                await websocket.send_text(json.dumps({'type': 'ping'}))
    except WebSocketDisconnect:
        pass
    except Exception as e:  # noqa: BLE001
        log.debug('ws error: %s', e)
    finally:
        fanout.unsubscribe(websocket)
