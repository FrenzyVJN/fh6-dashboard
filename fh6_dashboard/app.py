"""FastAPI app factory + lifespan."""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from .config import load_settings
from .fanout import Fanout
from .packet_parser import DataPacket
from .routes.health import router as health_router
from .routes.websocket import router as ws_router
from .telemetry import Telemetry
from .udp_listener import start_udp_listener

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = app.state.settings

    # Wire up the data path: parser → telemetry → fanout.
    parser = DataPacket(version=settings.version)
    telemetry = Telemetry()
    fanout = Fanout(queue_maxsize=2)

    app.state.parser = parser
    app.state.telemetry = telemetry
    app.state.fanout = fanout

    # Start the UDP listener.
    transport, _protocol = await start_udp_listener(
        host=settings.host,
        port=settings.port,
        parser=parser,
        telemetry=telemetry,
        fanout=fanout,
    )
    app.state.udp_transport = transport

    try:
        yield
    finally:
        log.info('shutting down: closing UDP transport')
        transport.close()


def create_app(config_path: str | os.PathLike = 'config.json') -> FastAPI:
    settings = load_settings(config_path)
    app = FastAPI(lifespan=lifespan, title='FH6 Dashboard', version='0.1.0')
    app.state.settings = settings

    # Routers
    app.include_router(health_router)
    app.include_router(ws_router)

    # Static frontend. We mount the directory and also serve index.html at /
    # so visiting `http://host:port/` lands on the dashboard.
    static_dir = Path(settings.static_dir)
    if not static_dir.is_absolute():
        static_dir = Path(os.getcwd()) / static_dir

    if static_dir.is_dir():
        app.mount(
            '/static',
            StaticFiles(directory=str(static_dir)),
            name='static',
        )

        @app.get('/')
        async def index() -> FileResponse:
            return FileResponse(str(static_dir / 'index.html'))
    else:
        log.warning(
            'static_dir %s does not exist; frontend will not be served', static_dir
        )

    return app
