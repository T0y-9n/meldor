# SPDX-License-Identifier: GPL-3.0-or-later
"""Zero-based array API for the open-chain Skin kernel."""

import math
import struct
from collections.abc import Sequence

from .dispatch import query


_MAX_INPUT = 100_000
_MAX_INPUT_UNITS = 800_000
_MAX_COORD = 1_000_000
_MAX_OUTPUT = 200_000
_ERRORS = (
    "none", "settings", "mesh", "coordinate", "radius", "too_big",
    "branch", "loop", "root", "degenerate",
)
_CHECKS = (
    "chains", "loose_vertices", "rings_between", "folded_rings", "worst_gap",
    "worst_vertex", "max_safe_scale", "near_vertical", "passed",
)


def _require(valid, reason):
    if not valid:
        raise ValueError(f"skin: {reason}")


def _sequence(value, name, minimum, maximum):
    _require(isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)),
             f"{name} must be a sequence")
    size = len(value)
    _require(minimum <= size <= maximum, f"{name} length {size} outside {minimum}..{maximum}")
    return size


def _token(value, name, *, positive=False):
    _require(type(value) in (int, float) and -_MAX_COORD <= value <= _MAX_COORD,
             f"{name} must be finite and within coordinate limits")
    _require(not positive or value > 0, f"{name} must be positive")
    bits, = struct.unpack("<Q", struct.pack("<d", value))
    return f"~{bits}"


def _number(word):
    _require(word.startswith("~") and 1 < len(word) <= 21 and word[1:].isdigit(),
             "invalid kernel number")
    bits = int(word[1:])
    _require(bits < 1 << 64, "invalid kernel number")
    return struct.unpack("<d", struct.pack("<Q", bits))[0]


class SkinError(ValueError):
    """A refused skeleton, with a machine-readable cause and source vertex."""

    def __init__(self, reason, vertex):
        self.reason = reason
        self.vertex = vertex
        where = "none" if vertex is None else str(vertex)
        super().__init__(f"skin: {reason} (vertex {where})")


def _index(value, upper, name):
    _require(type(value) is int and 0 <= value < upper, f"{name} index out of range")
    return str(value)


def _row(lines, tag, width=None):
    row = next(lines, "").split()
    _require(row and row[0] == tag and (width is None or len(row) == width + 1),
             f"invalid {tag} row in skin response")
    return row[1:]


def _source(text, upper, name):
    if text == "-":
        return None
    _require(text.isdigit(), f"invalid {name} source")
    value = int(text)
    _require(value < upper, f"{name} source out of range")
    return value


def _decode(text, *, input_vertices, input_edges, max_vertices, smooth_shade):
    lines = iter(text.splitlines())
    header = next(lines, "").split()
    if header[:1] == ["rejected"]:
        if len(header) >= 4 and header[1] == "engine" and header[2].isdigit():
            code = int(header[2])
            reason = _ERRORS[code] if code < len(_ERRORS) else f"engine error {code}"
            raise SkinError(reason, _source(header[3], input_vertices, "error vertex"))
        raise ValueError("skin: kernel rejected " + " ".join(header[1:]))
    _require(len(header) == 5 and header[0] == "result", "invalid kernel result header")
    status, nv, nf, smooth = map(int, header[1:])
    _require(status == 0 and 0 <= nv <= max_vertices
             and 0 <= nf <= nv and smooth in (0, 1),
             "invalid kernel output counts or status")
    _require(bool(smooth) == smooth_shade, "kernel changed the smooth-shading setting")

    check_row = _row(lines, "checks", len(_CHECKS))
    checks = {}
    for name, value in zip(_CHECKS[:4], check_row[:4]):
        checks[name] = int(value)
    checks["worst_gap"] = _number(check_row[4])
    checks["worst_vertex"] = _source(check_row[5], input_vertices, "worst vertex")
    checks["max_safe_scale"] = _number(check_row[6])
    checks["near_vertical"] = int(check_row[7])
    _require(check_row[8] in ("0", "1"), "invalid check pass flag")
    checks["passed"] = check_row[8] == "1"
    chains, loose = checks["chains"], checks["loose_vertices"]
    rings, folds = checks["rings_between"], checks["folded_rings"]
    _require(0 <= chains <= input_edges and 0 <= loose <= input_vertices
             and input_vertices == loose + input_edges + chains
             and rings >= 0 and nv == 4 * (input_vertices + loose + rings)
             and nf == nv - 2 * (chains + loose)
             and 0 <= folds <= 4 * (input_edges + rings)
             and 0 <= checks["near_vertical"] <= chains
             and checks["passed"] == (folds == checks["near_vertical"] == 0),
             "inconsistent kernel counts")
    gap = checks["worst_gap"]
    _require((math.isfinite(gap) if input_edges else gap == math.inf)
             and (checks["worst_vertex"] is None) == (input_edges == 0)
             and (gap <= 0.0) == (folds > 0) and not math.isnan(checks["max_safe_scale"]),
             "inconsistent kernel checks")

    positions, vertex_source, edge_source = [], [], []
    for _ in range(nv):
        row = _row(lines, "v", 5)
        point = tuple(map(_number, row[:3]))
        _require(all(math.isfinite(value) for value in point),
                 "invalid kernel coordinate")
        positions.append(point)
        vertex_source.append(_source(row[3], input_vertices, "vertex"))
        edge_source.append(_source(row[4], input_edges, "edge"))
        _require((vertex_source[-1] is None) != (edge_source[-1] is None),
                 "ambiguous vertex provenance")

    face_starts, corners = [0], []
    seen = set()
    for _ in range(nf):
        row = _row(lines, "f", 4)
        face = [int(value) for value in row]
        _require(all(0 <= value < nv for value in face), "kernel face index out of range")
        indices = tuple(sorted(face))
        _require(len(set(face)) == 4 and indices not in seen, "duplicate or degenerate kernel face")
        seen.add(indices)
        corners.extend(face)
        face_starts.append(len(corners))
    _require(next(lines, None) is None, "unexpected trailing kernel output")
    return {
        "status": "done",
        "invalid": 0,
        "bad": None,
        "positions": positions,
        "face_starts": face_starts,
        "corners": corners,
        "smooth": bool(smooth),
        "vertex_source": vertex_source,
        "edge_source": edge_source,
        "checks": checks,
    }


def skin(positions, edges, radii, roots=None, *, smooth_shade=False, max_vertices=_MAX_OUTPUT):
    """Build quads around open chains. Indices start at zero.

    Each vertex has an xyz position and two positive radii. With roots=None,
    the lower numbered endpoint of each chain is its root. Explicit flags
    require one root per chain, at an endpoint. Isolated points become boxes.
    Branches and loops raise SkinError. The checks describe ring order and
    orientation only. Use skin_object for a triangle intersection check.
    """
    nv = _sequence(positions, "positions", 0, 4_000_000)
    ne = _sequence(edges, "edges", 0, 4_000_000)
    _require(max(nv, ne) <= _MAX_INPUT and 6 * nv + 2 * ne <= _MAX_INPUT_UNITS,
             "input work limit exceeded")
    _sequence(radii, "radii", nv, nv)
    if roots is not None:
        _sequence(roots, "roots", nv, nv)
    _require(type(smooth_shade) is bool, "smooth_shade must be a bool")
    _require(type(max_vertices) is int and 1 <= max_vertices <= _MAX_OUTPUT,
             f"max_vertices must be in 1..{_MAX_OUTPUT}")

    fields = [str(nv), str(ne), str(int(smooth_shade)), str(max_vertices)]
    for i in range(nv):
        point = positions[i]
        _sequence(point, f"position {i}", 3, 3)
        fields.extend(_token(point[k], f"position {i}") for k in range(3))
    for i in range(nv):
        radius = radii[i]
        _sequence(radius, f"radius {i}", 2, 2)
        fields.extend(_token(radius[k], f"radius {i}.{k}", positive=True) for k in range(2))
    if roots is None:
        fields.extend(["2"] * nv)
    else:
        for i in range(nv):
            flag = roots[i]
            _require(type(flag) is bool, f"root {i} must be a bool")
            fields.append("1" if flag else "0")
    for i in range(ne):
        edge = edges[i]
        _sequence(edge, f"edge {i}", 2, 2)
        a = _index(edge[0], nv, f"edge {i}")
        b = _index(edge[1], nv, f"edge {i}")
        _require(a != b, f"edge {i} endpoints must differ")
        fields.extend((a, b))

    response = query("skin " + " ".join(fields))
    return _decode(response, input_vertices=nv, input_edges=ne,
                   max_vertices=max_vertices, smooth_shade=smooth_shade)
