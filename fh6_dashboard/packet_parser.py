"""Forza telemetry packet parser.

Adapted from the upstream `util/data_packet.py` (makvoid/Blog-Articles).
The original class is preserved verbatim and extended with:

- A new `fh6` packet version that uses a two-step strategy:
  1. Canonical fast path — if the packet is 324 bytes, parse it with the
     existing FH4+ struct. (The format has been stable since FH4; this is
     the common case for FH6 too.)
  2. ONYX-style offset scan (fallback) — if the packet is a different size,
     try three candidate base offsets for the "dash" sub-block and pick the
     one whose decoded values look most plausible (per ONYX-Drive-HUD).
- Diagnostic counters: `packets_received`, `parse_failures`, `last_offset`,
  `last_score` — exposed via `/healthz`.
"""
from __future__ import annotations

import logging
import struct
from struct import unpack

log = logging.getLogger(__name__)


class DataPacket:
    """Validate and parse Forza Telemetry Data Packets.

    Supported versions: `sled` (232 bytes), `dash` (311 bytes), `fh4+` (324 bytes),
    and `fh6` (324 or any compatible length — uses the canonical fast path
    plus the offset-scan fallback described in the module docstring).
    """

    # Default sled format
    _default_format = '<iI27f4i20f5i'

    # Dash format (FM7)
    _dash_format = _default_format + '17fH6B3b'

    # Horizon format (FH4+)
    _horizon_format = _default_format + 'i19fH6B4b'

    # Expected packet lengths for each format
    _packet_lengths = {
        'sled': 232,
        'dash': 311,
        'fh4+': 324,
    }

    # Candidate base offsets used by the FH6 offset-scan fallback. The dash
    # sub-block in an FH4+ packet starts at offset 244, but FH6 may shift it.
    # Borrowed from ONYX-Drive-HUD which brute-forces the same three offsets.
    _fh6_candidate_offsets = (0, 232, 244)

    # Sane ranges for scoring candidate parses (used only by the offset scan).
    _score_speed_mph = (0, 250)
    _score_gear = (0, 15)
    _score_steer = (-127, 127)
    _score_rpm = (0, 12000)

    def __init__(self, version: str = 'fh6') -> None:
        self.packet_version = version
        if self.packet_version == 'sled':
            self._packet_format = self._default_format
        elif self.packet_version == 'dash':
            self._packet_format = self._dash_format
        elif self.packet_version == 'fh4+':
            self._packet_format = self._horizon_format
        elif self.packet_version == 'fh6':
            # fh6 uses the FH4+ struct as its fast path.
            self._packet_format = self._horizon_format
        else:
            raise ValueError(
                f'Unsupported packet version: {self.packet_version}, '
                f'expected sled, dash, fh4+, or fh6'
            )

        self.attributes = self.get_attributes()

        # Diagnostic counters (visible in /healthz)
        self.packets_received: int = 0
        self.parse_failures: int = 0
        self.last_offset: int | None = None
        self.last_score: int | None = None
        self.last_packet_size: int | None = None

    def __str__(self) -> str:
        attributes = ', '.join(
            f'{attr}={getattr(self, attr)}' for attr in self.attributes
        )
        return f'{type(self).__name__}({attributes})'

    def parse(self, packet: bytes, recording: bool = False) -> None:
        """Parse an incoming data packet into instance attributes.

        For version `fh6` the parse is robust: it tries the canonical 324-byte
        struct first, falling back to an offset scan if the size differs.
        For all other versions, the packet must exactly match the expected
        length or a `ValueError` is raised.
        """
        self.last_packet_size = len(packet)
        self.packets_received += 1

        if self.packet_version == 'fh6':
            self._parse_fh6(packet, recording=recording)
            return

        size = len(packet)
        expected_size = self._packet_lengths[self.packet_version]
        if expected_size != size:
            # Attempt to find a match for this packet size
            extra = ''
            try:
                match = next(
                    filter(lambda x: x[1] == size, self._packet_lengths.items())
                )
                extra = f' - this looks like a {match[0]} data packet.'
            except StopIteration:
                pass
            self.parse_failures += 1
            raise ValueError(
                f'Invalid {self.packet_version} packet length {size}, '
                f'expected {expected_size}{extra}'
            )

        for name, value in zip(self.attributes, unpack(self._packet_format, packet)):
            value = value if recording else self._convert(name, value)
            setattr(self, name, value)

    def _parse_fh6(self, packet: bytes, recording: bool) -> None:
        """Two-step FH6 parser: canonical first, offset-scan fallback."""
        # Step 1: canonical 324-byte fast path.
        if len(packet) == 324:
            try:
                self._unpack_into_attrs(packet, recording=recording)
                self.last_offset = 0
                self.last_score = None  # canonical path, no score
                return
            except struct.error as e:
                log.debug('canonical 324-byte parse failed: %s — falling back to scan', e)

        # Step 2: ONYX-style offset scan.
        if len(packet) < 200:
            self.parse_failures += 1
            raise ValueError(
                f'FH6 packet too short: {len(packet)} bytes (need at least 200)'
            )

        # Try each candidate base offset for the full 324-byte horizon struct.
        best: tuple[int, int, bytes] | None = None
        for base in self._fh6_candidate_offsets:
            if base + 324 > len(packet):
                continue
            try:
                values = unpack(self._horizon_format, packet[base:base + 324])
            except struct.error:
                continue

            score = self._score_candidate(values)
            if best is None or score > best[0]:
                best = (score, base, packet[base:base + 324])

        if best is None:
            self.parse_failures += 1
            raise ValueError(
                f'FH6 offset scan: no candidate matched (packet size {len(packet)})'
            )

        score, base, sub = best
        self.last_offset = base
        self.last_score = score
        # Unpack attributes from the winning candidate, applying _convert as usual.
        for name, value in zip(self.attributes, unpack(self._horizon_format, sub)):
            value = value if recording else self._convert(name, value)
            setattr(self, name, value)

    def _unpack_into_attrs(self, packet: bytes, recording: bool) -> None:
        """Apply the standard struct unpack + _convert pipeline to a packet."""
        for name, value in zip(self.attributes, unpack(self._packet_format, packet)):
            value = value if recording else self._convert(name, value)
            setattr(self, name, value)

    def _score_candidate(self, values: tuple) -> int:
        """Score a candidate horizon-format tuple by sanity-checking key fields.

        Indices below come from the horizon attribute order (see get_attributes).
        """
        score = 0
        try:
            # engine_current_rpm
            rpm = float(values[4])
            if self._score_rpm[0] <= rpm <= self._score_rpm[1]:
                score += 1
            # speed is at the dash sub-block — index relative to the start of
            # the parsed 324-byte tuple. The horizon attribute list puts 'speed'
            # at the position computed below. This is a heuristic; we count it
            # only if it parses cleanly.
            speed_idx = self.attributes.index('speed')
            speed_mps = float(values[speed_idx])
            speed_mph = speed_mps * 2.237
            if self._score_speed_mph[0] <= speed_mph <= self._score_speed_mph[1]:
                score += 3
        except (ValueError, IndexError):
            pass
        try:
            gear_idx = self.attributes.index('gear_num')
            gear = int(values[gear_idx])
            if self._score_gear[0] <= gear <= self._score_gear[1]:
                score += 2
        except (ValueError, IndexError):
            pass
        try:
            steer_idx = self.attributes.index('steering_angle')
            steer = int(values[steer_idx])
            if self._score_steer[0] <= steer <= self._score_steer[1]:
                score += 2
        except (ValueError, IndexError):
            pass
        return score

    def to_dict(self) -> dict:
        """Convert the attributes to a dictionary."""
        return {attr: getattr(self, attr) for attr in self.attributes}

    def _convert(self, key: str, value):
        """Convert incoming value if applicable."""
        if key == 'speed':
            return round(value * 2.237)  # m/s to mph
        elif key == 'power':
            return round(max(0, value / 746), 4)  # Watt to hp
        elif key == 'torque':
            return round(max(0, value / 1.356), 4)  # Newton meter to ft lbs
        elif key in ('throttle', 'brake', 'clutch', 'handbrake'):
            return round(value / 255 * 100)  # Convert to percentage
        elif key == 'suspension_travel':
            return round(value * 39.37, 4)  # Convert meter to inches
        if isinstance(value, float):
            return round(value, 4)
        return value

    def get_attributes(self) -> list[str]:
        if self.packet_version == 'sled':
            return self._get_default_attributes()
        if self.packet_version == 'dash':
            return self._get_default_attributes() + self._get_dash_attributes()
        # fh4+ and fh6 share the same attribute list.
        return (
            self._get_default_attributes()
            + ['car_type', 'impact_x', 'impact_y']
            + self._get_dash_attributes()
            + ['unknown']  # 1 byte undocumented attribute
        )

    def _get_default_attributes(self) -> list[str]:
        return [
            'active', 'timestamp',
            'engine_max_rpm', 'engine_idle_rpm', 'engine_current_rpm',
            *self._attr_axes_generator('acceleration'),
            *self._attr_axes_generator('velocity'),
            *self._attr_axes_generator('angular_velocity'),
            'yaw', 'pitch', 'roll',
            *self._attr_wheel_generator('suspension_travel_ratio'),
            *self._attr_wheel_generator('wheel_slip_ratio'),
            *self._attr_wheel_generator('wheel_rotation_speed'),
            *self._attr_wheel_generator('wheel_on_rumble_strip'),
            *self._attr_wheel_generator('wheel_puddle_depth'),
            *self._attr_wheel_generator('surface_rumble'),
            *self._attr_wheel_generator('wheel_slip_angle'),
            *self._attr_wheel_generator('wheel_combined_slip'),
            *self._attr_wheel_generator('suspension_travel'),
            'car_ordinal_id', 'car_class_id', 'car_performance_index',
            'car_drivetrain_id', 'car_num_cylinders',
        ]

    def _get_dash_attributes(self) -> list[str]:
        return [
            *self._attr_axes_generator('position'),
            'speed', 'power', 'torque',
            *self._attr_wheel_generator('tire_temp'),
            'boost', 'fuel', 'dist_traveled',
            'lap_time_best', 'lap_time_last', 'lap_time_current',
            'race_time', 'lap_num', 'race_position',
            'throttle', 'brake', 'clutch', 'handbrake',
            'gear_num', 'steering_angle',
            'driving_line', 'ai_brake_diff',
        ]

    def _attr_axes_generator(self, key: str) -> list[str]:
        return [f'{key}_x', f'{key}_y', f'{key}_z']

    def _attr_wheel_generator(self, key: str) -> list[str]:
        return [f'{key}_FL', f'{key}_FR', f'{key}_RL', f'{key}_RR']
