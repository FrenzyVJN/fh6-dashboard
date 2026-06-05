"""Async UDP listener using `asyncio.DatagramProtocol`.

The protocol's `datagram_received` callback is invoked on the event loop's
selector thread, so it must not block. We hand off the heavy work (parse +
fan-out) to `asyncio.ensure_future` so the UDP receive path stays fast.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING

from .packet_parser import DataPacket
from .telemetry import Telemetry

if TYPE_CHECKING:
    from .fanout import Fanout

log = logging.getLogger(__name__)


class TelemetryProtocol(asyncio.DatagramProtocol):
    """Receives UDP datagrams and feeds them to the parser + fan-out."""

    def __init__(self, parser: DataPacket, telemetry: Telemetry, fanout: 'Fanout') -> None:
        self.parser = parser
        self.telemetry = telemetry
        self.fanout = fanout
        self.transport: asyncio.DatagramTransport | None = None
        self._last_packet_ts_ms: int | None = None

    # Called by the event loop when a datagram arrives. Sync; do not block.
    def datagram_received(self, data: bytes, addr: tuple) -> None:  # noqa: ARG002
        self._last_packet_ts_ms = int(time.time() * 1000)
        # Hop onto the loop to do async work; this is a cheap dispatch.
        asyncio.ensure_future(self._on_packet(data, addr))

    async def _on_packet(self, data: bytes, addr: tuple) -> None:
        try:
            self.parser.parse(data)
        except Exception as e:  # noqa: BLE001
            log.debug('packet parse failed from %s: %s', addr, e)
            return

        # Only forward "active" packets to the UI. Inactive packets are
        # usually header/keepalive from Forza with all-zero telemetry.
        if not self.parser.to_dict().get('active'):
            return

        self.telemetry.load(self.parser.to_dict())
        self.fanout.publish(self.telemetry.snapshot())

    def error_received(self, exc: Exception) -> None:
        log.warning('UDP error: %s', exc)

    def connection_lost(self, exc: Exception | None) -> None:
        if exc:
            log.warning('UDP connection lost: %s', exc)


async def start_udp_listener(
    host: str,
    port: int,
    parser: DataPacket,
    telemetry: Telemetry,
    fanout: 'Fanout',
) -> tuple[asyncio.DatagramTransport, TelemetryProtocol]:
    """Bind the UDP socket and return (transport, protocol). Caller closes."""
    loop = asyncio.get_running_loop()
    protocol = TelemetryProtocol(parser, telemetry, fanout)
    transport, _ = await loop.create_datagram_endpoint(
        lambda: protocol,
        local_addr=(host, port),
    )
    log.info('UDP listener bound to %s:%s', host, port)
    return transport, protocol
