"""Entry point: `python -m fh6_dashboard`.

Reads `config.json`, starts uvicorn, and prints the URLs the user should
open (localhost + best-effort LAN IP).
"""
from __future__ import annotations

import argparse
import logging
import socket
import sys

import uvicorn

from .app import create_app


def _detect_lan_ip() -> str | None:
    """Best-effort: open a UDP socket to a public IP to learn our local IP.

    This doesn't actually send any packets (no route to 8.8.8.8 needed
    for the side effect of picking an interface), it just causes the
    OS to populate the local address.
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('8.8.8.8', 80))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        prog='fh6_dashboard',
        description='Web-based Forza Horizon 6 telemetry HUD.',
    )
    parser.add_argument(
        '--config',
        default='config.json',
        help='Path to config.json (default: ./config.json)',
    )
    parser.add_argument(
        '--host',
        default=None,
        help='Override web bind host (default: from config.json)',
    )
    parser.add_argument(
        '--port',
        type=int,
        default=None,
        help='Override web bind port (default: from config.json)',
    )
    parser.add_argument(
        '--log-level',
        default='info',
        choices=['critical', 'error', 'warning', 'info', 'debug', 'trace'],
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=args.log_level.upper(),
        format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    )

    # Build the app so we can read settings for the URL banner.
    app = create_app(args.config)
    settings = app.state.settings

    host = args.host or settings.web_host
    port = args.port or settings.web_port

    print()
    print('[fh6-dashboard] starting up')
    print(f'[fh6-dashboard] UDP  listener: {settings.host}:{settings.port}  (Forza Data Out)')
    print(f'[fh6-dashboard] Web server:    {host}:{port}')
    print('[fh6-dashboard] Open in browser:')
    print(f'[fh6-dashboard]   - this PC:  http://localhost:{port}/')
    lan_ip = _detect_lan_ip()
    if lan_ip:
        print(f'[fh6-dashboard]   - phone on same WiFi:  http://{lan_ip}:{port}/')
    else:
        print('[fh6-dashboard]   (could not auto-detect LAN IP — run `ipconfig` and look for IPv4)')
    print()

    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level=args.log_level,
        access_log=False,
    )
    return 0


if __name__ == '__main__':
    sys.exit(main())
