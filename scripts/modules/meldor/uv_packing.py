# SPDX-License-Identifier: GPL-3.0-or-later
"""Pass face-corner UV requests to the UV kernel."""

import io
import math
import struct
from collections.abc import Sequence

from .dispatch import query
from .modeler import number

_MODES = ("unwrap", "pack", "both")
_METHODS = ("conformal", "min_stretch")
_STRAIGHTEN = ("off", "when_free", "always")
_SEAM_MODES = ("given", "complete", "auto")
_ORIENT = ("keep", "upright", "box")
_ROTATE = ("none", "quarters")
_FIT = ("scale", "fixed")
_ISLAND_STATUS = ("ok", "closed", "flipped", "unplaced", "locked", "locked_outside", "locked_border")
_LAYOUTS = ("lscm", "arap", "grid", "kept")
_SEAM_REASONS = ("hard", "closed", "not_disk", "stretch", "split", "part")
_WARNINGS = ("margin_below_recommended", "not_converged", "edges_cut",
             "locked_outside", "low_coverage", "locked_border")
_ENGINE_ERRORS = ("none", "settings", "counts", "coordinate", "face", "uv",
                  "seam", "pin", "check")
_REQUEST_ERRORS = frozenset((
    "layout", "integer", "number", "flag", "settings", "counts", "request_size",
    "missing_uv", "face_layout", "face_index", "seam_index", "seam_duplicate",
    "pin_index", "response_layout",
))
# The corner limit is the smaller of the UV entry point and topology limits.
_MAX_VERTICES = 250_000
_MAX_FACES = 100_000
_MAX_FACE_SIZE = 96
_MAX_CORNERS = 262_144
_MAX_TRIANGLES = 100_000
_MAX_ITERATIONS = 1_000
_MAX_COORD = 1_000_000
_MAX_TEXTURE = 65_536
_MAX_REQUEST = 40 * 1024 * 1024
_MAX_RESPONSE = 40 * 1024 * 1024


def _require(valid, reason):
    if not valid:
        raise ValueError(f"uvpack: {reason}")


def _sequence(value, name, lower, upper):
    _require(isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)),
             f"{name} must be a sequence")
    size = len(value)
    _require(lower <= size <= upper, f"{name} length must be in {lower}..{upper}")
    return size


def _integer(value, name, lower, upper):
    _require(type(value) is int and lower <= value <= upper, f"{name} must be in {lower}..{upper}")
    return value


def _enum(value, name, options):
    _require(isinstance(value, str) and value in options, f"unsupported {name}")
    return options.index(value)


def _flag(value, name):
    _require(type(value) is bool, f"{name} must be a bool")
    return int(value)


def _real(value, name, lower, upper):
    _require(type(value) in (int, float) and lower <= value <= upper,
             f"{name} must be finite and in {lower}..{upper}")
    return value


def _token(value):
    if type(value) is int:
        return str(value)
    bits, = struct.unpack("<Q", struct.pack("<d", value))
    return f"~{bits}"


def _point(point, name, size):
    _sequence(point, name, size, size)
    return [_token(number(_real(value, name, -_MAX_COORD, _MAX_COORD))) for value in point]


def _edge(a, b):
    return (min(a, b), max(a, b))


def _mesh_items(vertices, faces, uvs, seams, pins, mode):
    nv = _sequence(vertices, "vertices", 3, _MAX_VERTICES)
    nf = _sequence(faces, "faces", 1, _MAX_FACES)
    edges = set()
    face_sizes, face_items = [], []
    nc = 0
    for face in faces:
        size = _sequence(face, "face", 3, _MAX_FACE_SIZE)
        nc += size
        _require(nc <= _MAX_CORNERS, "too many face corners")
        indices = [_integer(i, "vertex index", 0, nv - 1) for i in face]
        _require(len(set(indices)) == size, "face has a repeated vertex index")
        face_sizes.append(size)
        face_items.extend(map(str, (size, *indices)))
        edges.update(_edge(a, b) for a, b in zip(indices, indices[1:] + indices[:1]))

    triangles = nc - 2 * nf
    _require(triangles <= _MAX_TRIANGLES, "triangle limit exceeded")

    ns = _sequence(seams, "seams", 0, nc)
    np = _sequence(pins, "pins", 0, nc)
    _require(not (mode == "pack" or np) or uvs is not None, "corner UVs are required")
    items = [*map(str, (nv, nf, nc, ns, np))]
    for vertex in vertices:
        items.extend(_point(vertex, "vertex coordinate", 3))
    items.extend(face_items)
    if uvs is not None:
        _sequence(uvs, "UV faces", nf, nf)
        for uv_face, size in zip(uvs, face_sizes):
            _sequence(uv_face, "UV face", size, size)
            for uv in uv_face:
                items.extend(_point(uv, "UV coordinate", 2))

    given_seams = set()
    for seam in seams:
        _sequence(seam, "seam", 2, 2)
        a, b = (_integer(i, "seam vertex index", 0, nv - 1) for i in seam)
        edge = _edge(a, b)
        _require(edge in edges, "seam must reference a mesh edge")
        _require(edge not in given_seams, "duplicate seam")
        given_seams.add(edge)
        items.extend((str(a), str(b)))
    given_pins = set()
    for corner in pins:
        corner = _integer(corner, "pin corner index", 0, nc - 1)
        _require(corner not in given_pins, "duplicate pin")
        given_pins.add(corner)
        items.append(str(corner))
    return items, face_sizes, edges, given_seams


def _row(lines, name, width):
    words = next(lines, "").split()
    _require(len(words) == width + 1 and words[0] == name, f"invalid {name} row")
    return words[1:]


def _count(token, limit):
    _require(0 < len(token) <= 10 and token.isascii() and token.isdigit(), "invalid response count")
    value = int(token)
    _require(value <= limit, "response count is out of range")
    return value


def _float(token, *, signed=False):
    digits = token[1:]
    _require(token.startswith("~") and 0 < len(digits) <= 20
             and digits.isascii() and digits.isdigit(), "invalid response number")
    bits = int(digits)
    _require(bits < 1 << 64, "invalid response number")
    value, = struct.unpack("<d", struct.pack("<Q", bits))
    _require(math.isfinite(value) and (signed or value >= 0), "invalid response number")
    return value


def _distance(token):
    return None if token == "-" else _float(token, signed=True)


def _rejected(words):
    if len(words) == 4 and words[1] == "engine":
        code = _count(words[2], len(_ENGINE_ERRORS) - 1)
        location = "" if words[3] == "-" else f" at index {_count(words[3], _MAX_CORNERS)}"
        raise ValueError(f"uvpack: kernel rejected {_ENGINE_ERRORS[code]}{location}")
    if len(words) == 2 and words[1] in _REQUEST_ERRORS:
        raise ValueError(f"uvpack: kernel rejected {words[1]}")
    raise ValueError("uvpack: invalid rejection row")


def _report(row, triangle_limit, island_count):
    nt = _count(row[0], triangle_limit)
    return dict(
        triangles=nt, flips=_count(row[1], nt), degenerate_3d=_count(row[2], nt),
        overlaps=_count(row[3], nt * (nt - 1) // 2),
        overlap_islands=_count(row[4], island_count * (island_count - 1) // 2),
        min_margin_px=_distance(row[5]), min_border_px=_distance(row[6]),
        outside=_count(row[7], nt), coverage=_float(row[8]), density_min=_float(row[9]),
        density_max=_float(row[10]), stretch_max=_float(row[11]), conformal_max=_float(row[12]),
        pin_error=_float(row[13]), finite=bool(_count(row[14], 1)),
    )


def _island(row, face_count, triangle_count):
    return dict(
        faces=_count(row[0], face_count), status=_ISLAND_STATUS[_count(row[1], len(_ISLAND_STATUS) - 1)],
        layout=_LAYOUTS[_count(row[2], len(_LAYOUTS) - 1)], upright=bool(_count(row[3], 1)),
        turns=_count(row[4], 3), mirrored=bool(_count(row[5], 1)), locked=bool(_count(row[6], 1)),
        placed=bool(_count(row[7], 1)), area_3d=_float(row[8]), measured_area_3d=_float(row[9]),
        area_uv=_float(row[10]), density=_float(row[11]), stretch=_float(row[12]),
        conformal=_float(row[13]), flips=_count(row[14], triangle_count),
        self_overlaps=_count(row[15], triangle_count * (triangle_count - 1) // 2),
    )


def _decode(text, *, nv, face_sizes, edges, given_seams):
    _require(isinstance(text, str) and len(text) <= _MAX_RESPONSE and text.isascii(),
             "invalid response size or encoding")
    lines = io.StringIO(text)
    header = next(lines, "").split()
    if header[:1] == ["rejected"]:
        _require(next(lines, None) is None, "extra rows after rejection")
        _rejected(header)
    _require(len(header) == 9 and header[0] == "result", "invalid result row")
    status = ("done", "partial")[_count(header[1], 1)]
    nf, nc = len(face_sizes), sum(face_sizes)
    _require(_count(header[2], nc) == nc and _count(header[3], nf) == nf, "result changed the mesh counts")
    ni = _count(header[4], nf)
    ns = _count(header[5], len(edges) - len(given_seams))
    nw = _count(header[6], len(_WARNINGS))
    scale = _float(header[7])
    recommended_margin = _float(header[8])
    report = _report(_row(lines, "report", 15), nc - 2 * nf, ni)
    _require(report["finite"] and report["pin_error"] == 0, "unverified result")

    island_of_face = [_count(_row(lines, "f", 1)[0], ni - 1) for _ in face_sizes]
    face_counts = [0] * ni
    for i in island_of_face:
        face_counts[i] += 1
    uvs = [[tuple(_float(v, signed=True) for v in _row(lines, "uv", 2))
            for _ in range(size)] for size in face_sizes]
    islands = []
    for count in face_counts:
        island = _island(_row(lines, "island", 16), count, report["triangles"])
        _require(count > 0 and island["faces"] == count, "invalid island face count")
        islands.append(island)

    added_seams, added_reasons = [], []
    seen = set(given_seams)
    for _ in range(ns):
        a, b, reason = _row(lines, "seam", 3)
        a, b = _count(a, nv - 1), _count(b, nv - 1)
        edge = _edge(a, b)
        _require(edge in edges and edge not in seen, "invalid added seam")
        seen.add(edge)
        added_seams.append((a, b))
        added_reasons.append(_SEAM_REASONS[_count(reason, len(_SEAM_REASONS) - 1)])

    warnings = [_WARNINGS[_count(_row(lines, "warning", 1)[0], len(_WARNINGS) - 1)]
                for _ in range(nw)]
    _require(len(set(warnings)) == nw and next(lines, None) is None, "invalid response tail")
    return dict(status=status, uvs=uvs, island_of_face=island_of_face, islands=islands,
                scale=scale, recommended_margin_px=recommended_margin, warnings=warnings,
                added_seams=added_seams, added_reasons=added_reasons, report=report)


def pack_uv(
    vertices, faces, *, uvs=None, seams=(), pins=(), mode="both", method="min_stretch",
    iterations=20, straighten="when_free", seam_mode="complete", hard_angle=66.0,
    stretch_limit=1.25, free_stretch_limit=1.05, orient="upright", rotate="quarters", average_scale=True,
    fit="scale", density=0.0, texture=(1024, 1024), margin_px=8.0,
    lock_pinned=True, tolerance=1e-10,
):
    """Return UVs in input face-corner order with named island and quality reports.

    Pins are indices in the concatenated face-corner order. A partial result
    contains diagnostic UVs and island states. Invalid requests raise ValueError.
    """
    mode_id = _enum(mode, "mode", _MODES)
    method_id = _enum(method, "method", _METHODS)
    iterations = _integer(iterations, "iterations", 0, _MAX_ITERATIONS)
    straighten_id = _enum(straighten, "straighten", _STRAIGHTEN)
    seam_mode_id = _enum(seam_mode, "seam_mode", _SEAM_MODES)
    hard_angle = _real(hard_angle, "hard_angle", 0, 180)
    stretch_limit = _real(stretch_limit, "stretch_limit", 0, 1_000_000)
    _require(stretch_limit == 0 or stretch_limit >= 1, "stretch_limit must be 0 or at least 1")
    free_stretch_limit = _real(free_stretch_limit, "free_stretch_limit", 0, 1_000_000)
    _require(free_stretch_limit == 0 or free_stretch_limit >= 1, "free_stretch_limit must be 0 or at least 1")
    orient_id = _enum(orient, "orient", _ORIENT)
    rotate_id = _enum(rotate, "rotate", _ROTATE)
    average_scale = _flag(average_scale, "average_scale")
    fit_id = _enum(fit, "fit", _FIT)
    density = _real(density, "density", 0, 1_000_000_000)
    _require(fit != "fixed" or density > 0, "fixed fit requires positive density")
    _sequence(texture, "texture", 2, 2)
    width, height = (_integer(v, "texture dimension", 1, _MAX_TEXTURE) for v in texture)
    margin_px = _real(margin_px, "margin_px", 0, 1_000_000)
    lock_pinned = _flag(lock_pinned, "lock_pinned")
    tolerance = _real(tolerance, "tolerance", 0, 1)
    _require(0 < tolerance < 1, "tolerance must be between 0 and 1")

    settings = (mode_id, method_id, iterations, straighten_id, seam_mode_id, hard_angle,
                stretch_limit, orient_id, rotate_id, average_scale, fit_id, density, width,
                height, margin_px, lock_pinned, tolerance)
    items, face_sizes, edges, given_seams = _mesh_items(vertices, faces, uvs, seams, pins, mode)
    items.insert(5, _token(free_stretch_limit))
    items[:0] = ["uvpack", *map(_token, settings)]
    command_bytes = sum(map(len, items)) + len(items) - 1
    _require(command_bytes <= _MAX_REQUEST, "request size limit exceeded")
    command = " ".join(items)
    return _decode(query(command), nv=len(vertices), face_sizes=face_sizes,
                   edges=edges, given_seams=given_seams)
