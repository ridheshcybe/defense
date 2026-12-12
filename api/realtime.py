"""WebSocket fan-out for incident events (/ws/incidents?token=...)."""
from __future__ import annotations

import asyncio
import logging

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from api.auth import verify_token

log = logging.getLogger("sentinelfusion.ws")


class Hub:
    def __init__(self) -> None:
        self._subs: set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    async def publish(self, event: dict) -> None:
        for q in list(self._subs):
            if q.full():  # slow consumer: drop its oldest event rather than block everyone
                q.get_nowait()
            q.put_nowait(event)

    @property
    def size(self) -> int:
        return len(self._subs)


def install(app: FastAPI) -> None:
    app.state.hub = Hub()

    @app.websocket("/ws/incidents")
    async def ws_incidents(ws: WebSocket, token: str = ""):
        data = verify_token(token)
        user = app.state.store.users.get(data["sub"]) if data else None
        if user is None:
            await ws.close(code=4401, reason="unauthenticated")
            return
        await ws.accept()
        hub: Hub = app.state.hub
        q = hub.subscribe()
        try:
            await ws.send_json({"type": "hello", "data": {"user": user.username}})
            while True:
                event = await q.get()
                if user.role == "responder" and event["data"]["aoi_id"] not in user.aoi_ids:
                    continue
                await ws.send_json(event)
        except WebSocketDisconnect:
            pass
        finally:
            hub.unsubscribe(q)
