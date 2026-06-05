# FH6 Dashboard

A web-based telemetry HUD for **Forza Horizon 6** (and other recent Forza titles).
Open it in any browser on your local network — your monitor, an old phone, a tablet —
and see live speed, gear, RPM, tire temps, fuel, lap times, and more.

Forked conceptually from [makvoid/Blog-Articles/Forza-Telemetry][upstream] (a wxPython
desktop app for the Raspberry Pi). The packet-parsing logic is reused; the wx GUI
is replaced with a FastAPI backend + a responsive HTML/CSS/JS frontend.

[upstream]: https://github.com/makvoid/Blog-Articles/tree/main/Forza-Telemetry

## Features

- **Live telemetry** at 60 Hz from Forza's "Data Out" UDP stream.
- **Responsive UI** — 3-column layout on a monitor, single-column stack on a phone.
- **Multi-client** — open the dashboard on as many devices as you like; the server
  fans out the same stream to each.
- **Drop-on-overflow** — slow clients never block the live pipeline.
- **Tachometer** with redline tick + color gradient.
- **Tire-temperature color bars** (4 vertical bars, one per wheel).
- **Replay tool** — feed a recorded `.json.gz` session back through the parser for
  testing without Forza running.

## Install

```bash
cd fh6
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS / Linux
# source .venv/bin/activate

pip install -r requirements.txt
cp config.json.example config.json
```

## Run

```bash
python -m fh6_dashboard
```

The server prints the URLs you should open. On the same machine:
```
http://localhost:8000/
```
On a phone or tablet on the same WiFi:
```
http://<your-lan-ip>:8000/
```

## Configure Forza

In Forza Horizon 6:
1. **Settings → HUD → Data Out → IP:** `127.0.0.1` (or your PC's LAN IP if Forza
   is on another machine).
2. **Port:** `5607` (matches the default in `config.json`).
3. Enable **Data Out**.

Start driving — the dashboard will update within a frame or two.

## Replay recorded sessions (for testing without Forza)

A sample recording ships in `data/`. To verify the stack end-to-end with no
Forza running:

```bash
# Terminal 1 — server
python -m fh6_dashboard

# Terminal 2 — replay tool, feeding the sample recording to UDP 5607
python -m fh6_dashboard.replay.rebroadcast \
    --input data/sample-fh4.json.gz \
    --host 127.0.0.1 --port 5607
```

Open `http://localhost:8000/` and you should see the dashboard lighting up with
replayed telemetry.

## Troubleshooting

### Phone can't reach the server

The most common causes, in order:

1. **Windows Firewall** — the first time `python` opens a port, Windows pops a
   prompt to allow inbound connections. Click **Allow** for **Private** networks.
   If you missed it: *Settings → Privacy & security → Windows Security → Firewall
   & network protection → Allow an app through firewall → add `python.exe` for
   Private networks*.
2. **AP isolation** — many guest WiFi networks isolate clients from each other.
   Use your home/main SSID, not the guest one.
3. **VPN** on the PC — split-tunnel or disable.
4. **Different subnets** — confirm both devices show IPs in the same `192.168.x.x`
   or `10.x.x.x` range.

### No data showing

- Open `http://localhost:8000/healthz` — `packets_received` should climb and
  `last_packet_age_ms` should stay under 100 ms.
- If `packets_received` is `0`, Forza isn't reaching the UDP port. Check the IP
  and port in Forza's Data Out settings.
- If `parse_failures` is climbing, the packet format may differ from what the
  parser expects — see `parser.last_offset` in `/healthz` to see which candidate
  the offset scan selected.

## Project layout

```
fh6/
├── fh6_dashboard/        # Python backend
│   ├── __main__.py       # entry point: `python -m fh6_dashboard`
│   ├── config.py         # config.json loader
│   ├── app.py            # FastAPI factory + lifespan
│   ├── packet_parser.py  # FH6-aware DataPacket (with offset-scan fallback)
│   ├── telemetry.py      # derived values (gear, fuel, tire color, time gain)
│   ├── color.py          # precomputed RGB LUT for tire temps
│   ├── fanout.py         # per-client queue, drop-on-overflow
│   ├── udp_listener.py   # asyncio UDP receiver
│   ├── routes/
│   │   ├── websocket.py  # /ws telemetry stream
│   │   └── health.py     # /healthz
│   └── replay/
│       └── rebroadcast.py  # CLI replay tool
├── web/                  # Static frontend (served by FastAPI)
│   ├── index.html
│   ├── styles.css
│   ├── app.js
│   └── assets/
├── data/                 # Sample recordings
├── config.json.example
└── requirements.txt
```

## License

This is a port/reimagining of the upstream makvoid project; the packet parser
and telemetry logic are reused under the upstream's terms. Project-specific
additions here are MIT.
