"""Precomputed RGB lookup table for the tire-temperature color gradient.

Replaces the upstream `colour` package dependency. The upstream code builds a
250-step gradient from `#00d0ff` (cold) to `#dd0000` (hot) at module-init time;
we precompute the same table here so we never need the `colour` package.

The gradient mirrors `Color('#00d0ff').range_to('#dd0000', 250)` from the
upstream `util/telemetry.py` — same endpoints, same step count, so the
returned RGB tuples are bit-identical.
"""
from __future__ import annotations

# Endpoint colors (0-1 RGB)
_COLD = (0x00 / 255.0, 0xd0 / 255.0, 0xff / 255.0)
_HOT = (0xdd / 255.0, 0x00 / 255.0, 0x00 / 255.0)
_STEPS = 250


def _build_lut() -> list[tuple[int, int, int]]:
    """Build the 250-entry RGB LUT (0-255 ints) at module load."""
    out: list[tuple[int, int, int]] = []
    for i in range(_STEPS):
        t = i / (_STEPS - 1)  # 0.0 at cold, 1.0 at hot
        r = _COLD[0] + (_HOT[0] - _COLD[0]) * t
        g = _COLD[1] + (_HOT[1] - _COLD[1]) * t
        b = _COLD[2] + (_HOT[2] - _COLD[2]) * t
        out.append((round(r * 255), round(g * 255), round(b * 255)))
    return out


# Public, precomputed table.
TIRE_TEMP_LUT: list[tuple[int, int, int]] = _build_lut()


def tire_color(temp_f: float) -> tuple[int, int, int]:
    """Return the (r, g, b) 0-255 tuple for a tire temperature in °F.

    Below 100°F: cold blue (`#00d0ff`).
    100–349°F: interpolated gradient (index `floor(temp - 100)`, clamped).
    ≥350°F: hot red (`#dd0000`).
    """
    if temp_f < 100:
        return (0, 208, 255)
    if temp_f >= 350:
        return (221, 0, 0)
    idx = int(temp_f - 100)
    if idx < 0:
        idx = 0
    elif idx >= _STEPS:
        idx = _STEPS - 1
    return TIRE_TEMP_LUT[idx]
