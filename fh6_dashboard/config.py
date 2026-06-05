"""Configuration loader.

Reads `config.json` from the working directory and exposes a frozen
`Settings` dataclass. Defaults match `config.json.example`.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    version: str
    host: str
    port: int
    web_host: str
    web_port: int
    static_dir: str
    replay_default_rate_hz: int


_DEFAULTS: dict = {
    'version': 'fh6',
    'host': '0.0.0.0',
    'port': 5607,
    'web_host': '0.0.0.0',
    'web_port': 8000,
    'static_dir': 'web',
    'replay_default_rate_hz': 60,
}


def load_settings(path: str | os.PathLike = 'config.json') -> Settings:
    """Load and validate `config.json`, applying defaults for missing keys."""
    p = Path(path)
    raw: dict = {}
    if p.is_file():
        with p.open('r', encoding='utf-8') as f:
            raw = json.load(f)
    merged = {**_DEFAULTS, **raw}
    # Coerce / validate a few fields.
    return Settings(
        version=str(merged['version']),
        host=str(merged['host']),
        port=int(merged['port']),
        web_host=str(merged['web_host']),
        web_port=int(merged['web_port']),
        static_dir=str(merged['static_dir']),
        replay_default_rate_hz=int(merged['replay_default_rate_hz']),
    )
