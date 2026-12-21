# SPDX-License-Identifier: GPL-3.0-or-later
"""Find the minimum equal-chord segment count for an arc in screen pixels."""

import math
import struct

from .dispatch import query
from .modeler import encode_value


_MAX_COUNT = 10_000_000


def _positive_real(value, name):
    if type(value) not in (int, float):
        raise ValueError(f"{name} must be a positive finite number")
    try:
        converted = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} must be a positive finite number") from exc
    if not math.isfinite(converted) or converted <= 0:
        raise ValueError(f"{name} must be a positive finite number")
    return converted


def _count(value, name):
    if type(value) is not int or not 1 <= value <= _MAX_COUNT:
        raise ValueError(f"{name} must be an integer in 1..{_MAX_COUNT}")
    return value


def _decode_value(token):
    digits = token[1:]
    if not token.startswith("~") or not (1 <= len(digits) <= 20 and digits.isascii() and digits.isdecimal()):
        raise ValueError
    bits = int(digits)
    if bits >= 1 << 64:
        raise ValueError
    value, = struct.unpack("<d", bits.to_bytes(8, "little"))
    if not math.isfinite(value) or value < 0:
        raise ValueError
    return value


def arc_segments(diameter_px, *, error_px=1., arc_deg=360., multiple=1, max_segments=65536):
    """Return segments, the maximum chord deviation, and the preceding candidate's deviation.

    Diameter and tolerance are positive finite pixels. The sweep is in (0, 360]
    degrees. A full circle needs at least three segments and a partial arc needs
    at least one. Only multiples of multiple up to max_segments are candidates.
    Counts are limited to 10,000,000. previous_px is None at the first candidate.
    Invalid inputs and requests with no feasible candidate raise ValueError.
    """
    diameter = _positive_real(diameter_px, "diameter_px")
    tolerance = _positive_real(error_px, "error_px")
    sweep = _positive_real(arc_deg, "arc_deg")
    if sweep > 360:
        raise ValueError("arc_deg must be at most 360")
    multiple = _count(multiple, "multiple")
    max_segments = _count(max_segments, "max_segments")
    numbers = map(encode_value, (diameter, tolerance, sweep))
    reply = query(" ".join(("arc", *numbers, str(multiple), str(max_segments))))
    if reply == "error segment_limit":
        raise ValueError("no permitted segment count meets the error within max_segments")
    if reply == "error invalid_input":
        raise ValueError("invalid arc parameters")
    if not isinstance(reply, str) or len(reply) > 64 or "\n" in reply or "\r" in reply:
        raise RuntimeError("invalid reply for arc")

    minimum = 3 if sweep == 360 else 1
    try:
        status, count, actual, previous = reply.split()
        if status != "ok" or not (count.isascii() and count.isdecimal()):
            raise ValueError
        segments = int(count)
        actual = _decode_value(actual)
        previous = None if previous == "-" else _decode_value(previous)
        if (not minimum <= segments <= max_segments or segments % multiple != 0
                or actual > tolerance or (previous is None) != (segments - multiple < minimum)
                or previous is not None and previous <= tolerance):
            raise ValueError
    except ValueError as exc:
        raise RuntimeError("invalid reply for arc") from exc
    return dict(segments=segments, error_px=actual, previous_px=previous)
