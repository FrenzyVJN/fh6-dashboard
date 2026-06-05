"""Telemetry — derived values from a parsed Forza data packet.

Verbatim port of the upstream `util/telemetry.py` (makvoid/Blog-Articles),
with two changes:

1. The `colour.Color` dependency is replaced by the precomputed LUT in
   `fh6_dashboard.color`. Behavior is bit-identical to upstream.
2. A new `snapshot()` method is added that returns the exact wire format
   consumed by the browser frontend (units already converted server-side).
"""
from __future__ import annotations

import time
from functools import reduce
from math import floor, modf

from .color import tire_color


class Telemetry:
    """Telemetry calculation — derived/computed values over a parsed packet."""

    _lap_stats = {'fuel': {}, 'dist': {}}

    def __init__(self, data: dict | None = None) -> None:
        self.data = data or {}
        # Reset class-level stints on instance creation. Otherwise they'd
        # persist across hot-reloads / multiple instances in the same process.
        self._lap_stats = {'fuel': {}, 'dist': {}}

    def seconds_to_lap_time(self, value: float) -> str:
        """Convert seconds to lap time format (MM:SS:MS)."""
        minutes, seconds = map(floor, divmod(value, 60))
        # Convert decimal format ms to a readable format
        ms = floor(modf(value)[0] * 60)
        return '{:02}:{:02}:{:02}'.format(minutes, seconds, ms)

    def load(self, data: dict) -> None:
        """Load a new data packet and update stint state."""
        lap_num = self.get_value('lap_num')

        # Detect if we just started a new race
        if (
            'dist_traveled' in data
            and self.get_value('dist_traveled') == 0
            and data['dist_traveled'] < 0
        ):
            self.clear_stints()

        # Detect if we just started a new lap
        if (
            'lap_time_current' in self.data
            and self.get_value('lap_time_current') > data['lap_time_current']
        ):
            # Ensure the game was not just paused
            if data['lap_time_current'] != 0:
                dist_start = reduce(
                    lambda a, b: a + b, self._lap_stats['dist'].values(), 0
                )
                self._lap_stats['dist'][lap_num] = (
                    self.get_value('dist_traveled') - dist_start
                )
                self._lap_stats['fuel'][lap_num] = self.get_value('fuel')

        self.data = data

    def clear_stints(self) -> None:
        """Remove lap stint information such as fuel and distance."""
        self._lap_stats['fuel'].clear()
        self._lap_stats['dist'].clear()

    def get_value(self, key: str):
        """Get a data packet value, or None if absent."""
        if key not in self.data:
            return None
        return self.data[key]

    @property
    def lap_time(self) -> str:
        """Current lap time in MM:SS:MS format."""
        return self.seconds_to_lap_time(self.get_value('lap_time_current') or 0)

    @property
    def time_gain(self) -> dict:
        """Total lap time gain vs previous lap pace."""
        lap_num = self.get_value('lap_num')
        default_value = {'value': '+0.0', 'color': '#ffff00'}

        if lap_num == 0:
            return default_value
        if lap_num - 1 not in self._lap_stats['dist']:
            return default_value

        # Previous lap pace
        last_lap_dist = self._lap_stats['dist'][lap_num - 1]
        last_lap_time_last = self.get_value('lap_time_last')
        if not last_lap_time_last or last_lap_time_last == 0:
            return default_value
        last_lap_dist_per_sec = last_lap_dist / last_lap_time_last
        if last_lap_dist_per_sec == 0:
            return default_value
        last_lap_time_estimate_secs = last_lap_dist / last_lap_dist_per_sec

        # Current lap pace
        dist_so_far_total = reduce(
            lambda a, b: a + b, self._lap_stats['dist'].values(), 0
        )
        current_lap_dist = self.get_value('dist_traveled') - dist_so_far_total
        current_lap_time_current = self.get_value('lap_time_current') or 0
        if current_lap_time_current == 0:
            return default_value
        current_lap_dist_per_sec = current_lap_dist / current_lap_time_current
        if current_lap_dist_per_sec == 0:
            return default_value
        current_lap_time_estimate_secs = (
            last_lap_dist / current_lap_dist_per_sec
        )

        stint_delta = round(
            current_lap_time_estimate_secs - last_lap_time_estimate_secs, 1
        )
        return {
            'value': f'+{stint_delta}' if stint_delta > 0 else str(stint_delta),
            'color': '#dd0000' if stint_delta > 0 else '#51c651',
        }

    @property
    def fuel_percent_per_lap(self) -> str:
        """Current fuel usage per lap, as a percentage string."""
        if self.get_value('race_position') == 0:
            return '0.0%'

        if self.get_value('lap_num') == 0:
            return f'{round((1 - (self.get_value("fuel") or 0)) * 100, 1)}%'

        last_lap_num = self.get_value('lap_num') - 1
        if last_lap_num not in self._lap_stats['fuel']:
            return '0.0%'

        fuel_delta = (
            self._lap_stats['fuel'][last_lap_num]
            - (self.get_value('fuel') or 0)
        )
        return f'{round(fuel_delta * 100, 1)}%'

    @property
    def fuel_level(self) -> str:
        """Fuel level as a percentage string."""
        return f'{round((self.get_value("fuel") or 0) * 100)}%'

    @property
    def gear(self) -> str:
        """Letter/digit representation of the gear."""
        gear_num = self.get_value('gear_num')
        if gear_num is None:
            return 'N'
        if gear_num == 0:
            return 'R'
        if gear_num == 11:
            return 'N'
        return str(gear_num)

    @property
    def speed(self) -> int:
        """Vehicle speed in MPH (already converted by the parser)."""
        return self.get_value('speed') or 0

    @property
    def engine_load(self) -> float:
        """Normalized engine load (0-1)."""
        idle_rpm = self.get_value('engine_idle_rpm') or 0
        max_rpm = self.get_value('engine_max_rpm') or 0
        current_rpm = self.get_value('engine_current_rpm') or 0
        if min(idle_rpm, max_rpm, current_rpm) == 0:
            return 0.0
        if max_rpm == idle_rpm:
            return 0.0
        return (current_rpm - idle_rpm) / (max_rpm - idle_rpm)

    @property
    def tire_temperature(self) -> dict:
        """Per-tire temperature in °F and a matching 0-255 RGB color."""
        result: dict = {}
        for corner in ('FL', 'FR', 'RL', 'RR'):
            key = f'tire_temp_{corner}'
            value = self.get_value(key) or 0
            result[corner] = {
                'value': value,
                'color': tire_color(value),
            }
        return result

    @property
    def wheel_slip(self) -> dict:
        """Drivetrain-aware combined wheel slip for left and right sides."""
        drivetrain_id = self.get_value('car_drivetrain_id') or 2
        wheel_slip = {
            'FL': self.get_value('wheel_combined_slip_FL') or 0,
            'FR': self.get_value('wheel_combined_slip_FR') or 0,
            'RL': self.get_value('wheel_combined_slip_RL') or 0,
            'RR': self.get_value('wheel_combined_slip_RR') or 0,
        }
        # FWD
        if drivetrain_id == 0:
            return {
                'left': wheel_slip['FL'] * 2,
                'right': wheel_slip['FR'] * 2,
            }
        # RWD
        if drivetrain_id == 1:
            return {
                'left': wheel_slip['RL'] * 2,
                'right': wheel_slip['RR'] * 2,
            }
        # AWD
        return {
            'left': ((wheel_slip['FL'] + wheel_slip['RL']) / 2) * 2,
            'right': ((wheel_slip['FR'] + wheel_slip['RR']) / 2) * 2,
        }

    # ---------------------------------------------------------------------
    # Wire format
    # ---------------------------------------------------------------------

    def snapshot(self) -> dict:
        """Return the exact dict to ship to the browser over WebSocket.

        Units are pre-converted server-side. The frontend never needs to know
        that Forza's `speed` field is m/s or that `throttle` is 0-255.
        """
        tire_temp = self.tire_temperature
        time_gain = self.time_gain
        return {
            'ts_ms': int(time.time() * 1000),
            'active': bool(self.get_value('active')),
            'speed_mph': self.speed,
            'gear': self.gear,
            'throttle_pct': self.get_value('throttle') or 0,
            'brake_pct': self.get_value('brake') or 0,
            'clutch_pct': self.get_value('clutch') or 0,
            'handbrake_pct': self.get_value('handbrake') or 0,
            'steering_deg': self.get_value('steering_angle') or 0,
            'rpm': self.get_value('engine_current_rpm') or 0,
            'rpm_idle': self.get_value('engine_idle_rpm') or 0,
            'rpm_max': self.get_value('engine_max_rpm') or 0,
            'engine_load': round(self.engine_load, 3),
            'boost': self.get_value('boost') or 0,
            'fuel_pct': round((self.get_value('fuel') or 0) * 100),
            'fuel_pct_per_lap': self.fuel_percent_per_lap,
            'power_hp': self.get_value('power') or 0,
            'torque_ftlb': self.get_value('torque') or 0,
            'tire_temp': {
                corner: {
                    'f': int(tire_temp[corner]['value']),
                    'rgb': list(tire_temp[corner]['color']),
                }
                for corner in ('FL', 'FR', 'RL', 'RR')
            },
            'wheel_slip': self.wheel_slip,
            'suspension_in': {
                corner: self.get_value(f'suspension_travel_{corner}') or 0
                for corner in ('FL', 'FR', 'RL', 'RR')
            },
            'lap_num': (self.get_value('lap_num') or 0) + 1,  # 1-indexed for display
            'lap_time': self.lap_time,
            'lap_time_last': self.get_value('lap_time_last') or 0,
            'time_gain': {
                'value': time_gain['value'],
                'color': time_gain['color'],
            },
            'race_position': self.get_value('race_position') or 0,
            'dist_traveled_m': self.get_value('dist_traveled') or 0,
        }
