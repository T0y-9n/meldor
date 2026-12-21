# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure geometry and raster data through the modeler's line protocol.

Images are flat, row-major integer arrays. Coordinates and texture values
are already quantized in the units used by the measurement. Invalid inputs
raise ValueError. Invalid replies from the engine raise RuntimeError.
"""

import json
from collections.abc import Mapping
from numbers import Integral

from .dispatch import query

_MAX_SIDE = 4096
_MAX_ROWS = 262_144
_MAX_FACES = 1_048_576
_COORD = (-1_000_000, 1_000_000)
_MIRROR_COORD = (-100_000_000, 100_000_000)


def _integer(value, low, high):
    if isinstance(value, bool) or not isinstance(value, Integral) or not low <= value <= high:
        raise ValueError(f"expected an integer in [{low}, {high}]")
    return int(value)


def _length(values, low, high):
    if isinstance(values, (str, Mapping)) or not hasattr(values, "__iter__"):
        raise ValueError("expected an integer array")
    try:
        count = len(values)
    except (TypeError, OverflowError) as exc:
        raise ValueError("expected an integer array with a bounded length") from exc
    if not low <= count <= high:
        raise ValueError(f"expected an array length in [{low}, {high}]")
    return count


def _items(values, expected):
    count = 0
    for value in values:
        if count == expected:
            raise ValueError("array length changed while reading it")
        count += 1
        yield value
    if count != expected:
        raise ValueError("array length changed while reading it")


def _pack(values, count, bounds, width=1):
    _length(values, count, count)
    if width == 1:
        return ",".join(str(_integer(value, *bounds)) for value in _items(values, count))

    def fields():
        for row in _items(values, count):
            _length(row, width, width)
            for value in _items(row, width):
                yield str(_integer(value, *bounds))

    return ",".join(fields())


def _dimensions(width, height):
    return _integer(width, 1, _MAX_SIDE), _integer(height, 1, _MAX_SIDE)


def _request(operation, args, count, fields):
    line = query(" ".join(("measure", operation, *map(str, args))))
    if line == "error invalid_input":
        raise ValueError(f"invalid input for {operation}")
    size = count if count is not None else 1
    if (
        not isinstance(line, str)
        or not line.startswith("ok ")
        or "\n" in line
        or "\r" in line
        or len(line) > 8 + size * (fields * 23 + 4)
    ):
        raise RuntimeError(f"invalid reply for {operation}")
    try:
        data = json.loads(line[3:])
    except (ValueError, RecursionError) as exc:
        raise RuntimeError(f"invalid reply for {operation}") from exc
    rows = [data] if count is None else data
    if not isinstance(rows, list) or len(rows) != size:
        raise RuntimeError(f"invalid result count for {operation}")
    for row in rows:
        if (
            not isinstance(row, list)
            or len(row) != fields
            or any(type(value) is not int or not -(2**63) <= value < 2**63 for value in row)
        ):
            raise RuntimeError(f"invalid result values for {operation}")
    return data


def _records(rows, *names):
    return [dict(zip(names, row)) for row in rows]


def silhouette(width, height, before, after):
    """Return each direction's maximum squared distance and source pixel."""
    w, h = _dimensions(width, height)
    a = _pack(before, w * h, (0, 1))
    b = _pack(after, w * h, (0, 1))
    ab, ax, ay, ba, bx, by = _request("silhouette", (w, h, a, b), None, 6)
    return {
        "a_to_b": {"distance_squared": ab, "x": ax, "y": ay},
        "b_to_a": {"distance_squared": ba, "x": bx, "y": by},
    }


def apertures(width, height, mask, seeds):
    """Return blocked, border-connected or enclosed regions in seed order."""
    w, h = _dimensions(width, height)
    pixels = _pack(mask, w * h, (0, 1))
    count = _length(seeds, 1, _MAX_SIDE)
    indices = _pack(seeds, count, (0, w * h - 1))
    rows = _request("apertures", (w, h, pixels, indices), count, 3)
    states = {0: "blocked", 1: "border_connected", 2: "enclosed"}
    result = []
    for state, area, representative in rows:
        if state not in states:
            raise RuntimeError("invalid aperture state")
        result.append({
            "status": states[state],
            "area": area,
            "representative": representative if state else None,
        })
    return result


def emission(width, height, count, before, after):
    """Return per-fixture pixel counts and the first missing or gained pixel."""
    w, h = _dimensions(width, height)
    count = _integer(count, 1, _MAX_SIDE)
    pixels = w * h
    a = _pack(before, pixels, (0, count))
    b = _pack(after, pixels, (0, count))
    rows = _request("emission", (w, h, count, a, b), count, 6)
    return [
        {
            "fixture": fixture, "before": original, "after": current, "retained": retained,
            "first_lost": lost if lost != pixels else None,
            "first_gained": gained if gained != pixels else None,
            "replaced": replaced,
        }
        for fixture, (original, current, retained, lost, gained, replaced) in enumerate(rows, 1)
    ]


def uv_winding(before, after):
    """Compare corresponding triangles given as (u0, v0, u1, v1, u2, v2)."""
    count = _length(before, 1, _MAX_FACES)
    a = _pack(before, count, _COORD, 6)
    b = _pack(after, count, _COORD, 6)
    rows = _request("uv_winding", (a, b), count, 3)
    states = {0: "unchanged", 1: "flipped", 2: "collapsed", 3: "initially_degenerate"}
    result = []
    for before_area, after_area, state in rows:
        if state not in states:
            raise RuntimeError("invalid UV winding state")
        result.append({
            "before_double_area": before_area,
            "after_double_area": after_area,
            "status": states[state],
        })
    return result


def mesh_links(before, after):
    """Return the first split and mixed placement indices for each placement."""
    count = _length(before, 1, _MAX_FACES)
    a = _pack(before, count, (0, count - 1))
    b = _pack(after, count, (0, count - 1))
    rows = _request("mesh_links", (a, b), count, 2)
    return [
        {"split_with": split if split != count else None, "mixed_with": mixed if mixed != count else None}
        for split, mixed in rows
    ]


def mirror_pairs(axis, plane, before, after):
    """Return signed errors from the reflected points, in micrometers."""
    axis = _integer(axis, 0, 2)
    plane = _integer(plane, *_MIRROR_COORD)
    count = _length(before, 1, _MAX_ROWS)
    a = _pack(before, count, _MIRROR_COORD, 3)
    b = _pack(after, count, _MIRROR_COORD, 3)
    return _records(_request("mirror_pairs", (axis, plane, a, b), count, 4),
                    "dx", "dy", "dz", "distance_squared")


def panel_edges(edges):
    """Measure paired 2-D edges as (ax, ay, bx, by, cx, cy, dx, dy)."""
    count = _length(edges, 1, _MAX_ROWS)
    packed = _pack(edges, count, _COORD, 8)
    return _records(_request("panel_edges", (packed,), count, 5),
                    "ab_length_squared", "ab_dot_cd", "ab_cross_cd", "ab_cross_ac", "ab_cross_ad")


def ring_pitch(turn, marks):
    """Return each interval and the numerator of its deviation from even spacing."""
    turn = _integer(turn, 2, 1_000_000_000)
    count = _length(marks, 2, _MAX_ROWS)
    packed = _pack(marks, count, (0, turn - 1))
    return _records(_request("ring_pitch", (turn, packed), count, 2),
                    "interval", "deviation_numerator")


def section_turns(points, closed):
    """Return each interior turn, including circuit endpoints when closed."""
    if not isinstance(closed, bool):
        raise ValueError("closed must be a bool")
    count = _length(points, 3, _MAX_ROWS)
    packed = _pack(points, count, _COORD, 2)
    return _records(_request("section_turns", (int(closed), packed), count if closed else count - 2, 3),
                    "point_index", "cross", "dot")
