"""Replay tool: feed a recorded `.json.gz` session back through the parser.

Adapted from the upstream `tools.py rebroadcast` (makvoid/Blog-Articles).
Reads a recording made by the upstream `tools.py record` (or our own
recording tool, when/if we add one), repacks each row with the FH4+ struct,
and `sendto`s it to the configured host/port. Loops forever until Ctrl-C.

Usage:
    python -m fh6_dashboard.replay.rebroadcast \\
        --input data/sample-fh4.json.gz \\
        --host 127.0.0.1 --port 5607
"""
from __future__ import annotations

import argparse
import gzip
import json
import logging
import socket
import time
from struct import pack

import click

from ..packet_parser import DataPacket

log = logging.getLogger(__name__)

# Attribute counts per format version (must match packet_parser._packet_lengths
# if the file is well-formed).
_LENGTH_BY_VERSION = {
    'sled': 58,
    'dash': 85,
    'fh4+': 89,
    'fh6': 89,  # recording files are stored in the same 89-field format
}


def _load_data(path: str) -> list[list]:
    """Load a recording file (plain JSON or gzip-compressed JSON)."""
    opener = gzip.open if path.endswith('.gz') else open
    with opener(path, 'rt', encoding='utf-8') as f:
        return json.load(f)


def _row_to_packet(row: list, game_version: str) -> bytes:
    """Repack a recording row into the raw UDP packet bytes for the given version.

    The recording is stored in the FH4+ 89-field canonical layout. We slice
    it down to the requested format's count so the receiving end sees a
    valid packet of the right size.
    """
    fmt = {
        'sled': DataPacket._default_format,
        'dash': DataPacket._dash_format,
        'fh4+': DataPacket._horizon_format,
        'fh6': DataPacket._horizon_format,
    }[game_version]

    if game_version == 'sled':
        out = list(row[:_LENGTH_BY_VERSION['sled']])
    elif game_version == 'dash':
        # Dash expects 85 fields, but the recording stores 89. Slice the
        # "unknown" byte and the third extra car_* field off the end.
        out = list(row[:_LENGTH_BY_VERSION['dash']])
    else:
        # fh4+ / fh6: full 89 fields.
        out = list(row[:_LENGTH_BY_VERSION['fh4+']])

    return pack(fmt, *out)


@click.command(
    help='Replay a recorded Forza telemetry session to a UDP endpoint (e.g. the dashboard).'
)
@click.option(
    '--game-version',
    default='fh4+',
    type=click.Choice(['sled', 'dash', 'fh4+', 'fh6'], case_sensitive=False),
    help='Packet format to emit (must match the recording).',
)
@click.option(
    '--host',
    default='127.0.0.1',
    help='UDP host to send to (default: 127.0.0.1).',
)
@click.option(
    '--port',
    required=True,
    type=int,
    help='UDP port to send to (e.g. 5607 for the dashboard).',
)
@click.option(
    '--rate',
    default=None,
    type=int,
    help='Packets per second (default: preserve original rate from the recording).',
)
@click.option(
    '--input-file',
    'input_file',
    required=True,
    type=click.Path(exists=True, dir_okay=False),
    help='Path to a .json or .json.gz recording.',
)
@click.option(
    '--loop/--no-loop',
    default=True,
    help='Loop the recording forever (default: --loop).',
)
def main(
    game_version: str,
    host: str,
    port: int,
    rate: int | None,
    input_file: str,
    loop: bool,
) -> None:
    logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')

    data = _load_data(input_file)
    if not data:
        raise click.ClickException('recording is empty')

    log.info('loaded %d packets from %s', len(data), input_file)
    log.info('sending as %s packets to %s:%d', game_version, host, port)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sent = 0
    try:
        while True:
            t_start = time.time()
            for row in data:
                try:
                    pkt = _row_to_packet(row, game_version)
                except Exception as e:  # noqa: BLE001
                    log.debug('row %d skipped: %s', sent, e)
                    continue
                sock.sendto(pkt, (host, port))
                sent += 1
                if rate and rate > 0:
                    time.sleep(1.0 / rate)
            if not loop:
                break
            elapsed = time.time() - t_start
            log.info('cycle complete: %d packets sent in %.1fs', sent, elapsed)
    except KeyboardInterrupt:
        log.info('interrupted — sent %d packets total', sent)
    finally:
        sock.close()


if __name__ == '__main__':
    main()
