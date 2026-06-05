"""Health / status endpoints — used by the frontend header and by humans debugging."""
from __future__ import annotations

from fastapi import APIRouter, Request

router = APIRouter()


@router.get('/healthz')
async def healthz(request: Request) -> dict:
    fanout = request.app.state.fanout
    parser = request.app.state.parser
    return {
        'ok': True,
        'packets_received': parser.packets_received,
        'parse_failures': parser.parse_failures,
        'last_packet_size': parser.last_packet_size,
        'last_offset': parser.last_offset,
        'last_score': parser.last_score,
        'packets_published': fanout.packets_published,
        'last_packet_age_ms': fanout.last_packet_age_ms(),
        'ws_clients': fanout.client_count,
    }
