# SPDX-License-Identifier: GPL-3.0-or-later
"""Pass polygon meshes to the subdivision kernel."""

import math
import struct
from collections.abc import Sequence

from .dispatch import query
from .modeler import number

_MAX_VERTICES = 131_072
_MAX_FACES = 131_072
_MAX_CORNERS = 4 * _MAX_FACES
_MAX_FACE_SIZE = 256
_MAX_COORD = 1_000_000
_BOUNDARY = {"keep_corners": 0, "smooth": 1}
_UV_SMOOTH = {"linear": 0, "keep_corners": 1, "keep_boundaries": 4, "smooth_all": 5}
_CHECKS = ("ok", "finite", "quads", "manifold", "euler", "open_edges", "sources", "uvs")
_ENGINE_ERRORS = (
    "none", "settings", "counts", "coordinate", "face", "non_manifold_edge",
    "non_manifold_vertex", "attribute", "crease_edge", "unsupported", "check",
    "seam_edge", "sharp_edge",
)


def _require(valid, reason):
    if not valid:
        raise ValueError(f"subdivide: {reason}")


def _sequence(value, name, minimum, maximum):
    _require(isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)),
             f"{name} must be a sequence")
    size = len(value)
    _require(minimum <= size <= maximum, f"{name} length {size} outside {minimum}..{maximum}")
    return size


def _index(value, upper):
    _require(type(value) is int and 0 <= value < upper, "index out of range")
    return value


def _token(value, low, high):
    _require(type(value) in (int, float) and low <= value <= high, "real value out of range")
    value = number(value)
    # Match the integer / exact binary64 format accepted by crate::num.
    if type(value) is int:
        return str(value)
    bits, = struct.unpack("<Q", struct.pack("<d", value))
    return f"~{bits}"


def _coordinates(point, dimensions):
    _sequence(point, "coordinate", dimensions, dimensions)
    return [_token(value, -_MAX_COORD, _MAX_COORD) for value in point]


def _row(lines, tag, width=None):
    row = next(lines, "").split()
    _require(row and row[0] == tag and (width is None or len(row) == width + 1),
             f"invalid {tag} row in kernel response")
    return row[1:]


def _point(values):
    point = list(map(float, values))
    _require(all(map(math.isfinite, point)), "non-finite kernel coordinate")
    return point


def _strength(text):
    value = float(text)
    _require(0 < value <= 1, "invalid kernel crease")
    return value


def _decode(text, *, levels, input_faces, expected_faces, has_uv, seam_count, sharp_count):
    lines = iter(text.splitlines())
    header = next(lines, "").split()
    if header[:1] == ["rejected"]:
        reason = " ".join(header[1:])
        if len(header) == 5 and header[1] == "engine" and header[2].isdigit():
            code = int(header[2])
            if code < len(_ENGINE_ERRORS):
                reason = f"{_ENGINE_ERRORS[code]} ({code}; {' '.join(header[3:])})"
        raise ValueError(f"subdivide: {reason}")

    _require(len(header) == 5 and header[0] == "result", "invalid kernel result header")
    done, before, nf, nv = map(int, header[1:])
    _require((done, before, nf) == (levels, len(input_faces), expected_faces)
             and 0 <= nv <= _MAX_VERTICES + 2 * expected_faces, "invalid kernel mesh counts")
    checks = list(map(int, _row(lines, "report", len(_CHECKS) + 3)))
    _require(checks[:len(_CHECKS)] == [1] * len(_CHECKS) and min(checks[-3:]) >= 0,
             "invalid kernel verification report")
    report = dict.fromkeys(_CHECKS, True)
    report.update(levels_done=done, faces_before=before, faces_after=nf, vertices_after=nv,
                  open_before=checks[-3], open_after=checks[-2], edges_after=checks[-1])

    vertices = [_point(_row(lines, "v", 3)) for _ in range(nv)]
    faces, face_source = [], []
    for _ in range(nf):
        row = _row(lines, "f")
        _require(len(row) >= 4, "incomplete kernel face")
        source = _index(int(row[0]), before)
        face = [_index(int(i), nv) for i in row[1:]]
        _require(len(face) == (4 if levels else len(input_faces[source])), "invalid kernel face size")
        faces.append(face)
        face_source.append(source)
    uvs = [[_point(_row(lines, "uv", 2)) for _ in face] for face in faces] if has_uv else None

    creases, corners = [], []
    seam_edges, sharp_edges = {}, {}
    edge_flags = {"s": seam_edges, "h": sharp_edges}
    for line in lines:
        row = line.split()
        if len(row) == 4 and row[0] == "e":
            i, j = (_index(int(token), nv) for token in row[1:3])
            _require(i != j, "invalid kernel crease endpoints")
            creases.append((i, j, _strength(row[3])))
        elif len(row) == 3 and row[0] == "c":
            corners.append((_index(int(row[1]), nv), _strength(row[2])))
        elif len(row) == 3 and row[0] in edge_flags:
            i, j = (_index(int(token), nv) for token in row[1:])
            edges = edge_flags[row[0]]
            _require(i < j and (i, j) not in edges, "invalid kernel edge flag endpoints")
            edges[i, j] = None
        else:
            raise ValueError("subdivide: invalid kernel attribute row")
    _require((len(seam_edges), len(sharp_edges)) == (seam_count << levels, sharp_count << levels),
             "invalid kernel edge flag counts")
    return dict(vertices=vertices, faces=faces, uvs=uvs, creases=creases,
                corners=corners, face_source=face_source, report=report,
                seams=list(seam_edges), sharp=list(sharp_edges))


def refine(vertices, faces, *, uvs=None, creases=(), corners=(), levels=1, limit=False,
           boundary="keep_corners", uv_smooth="keep_boundaries", max_faces=_MAX_FACES,
           simple=False, seams=(), sharp=()):
    """Return a verified subdivision of polygon faces with zero-based indices.

    Vertices are xyz triples. UVs are per-face sequences of (u, v) pairs in
    face-corner order. Creases (i, j, value) and corners (i, value) use Blender's
    0..1 crease values. Boundary modes are keep_corners and smooth. UV modes
    are linear, keep_corners, keep_boundaries and smooth_all. Levels are 0..6.
    With limit=True the last positive level is moved onto the limit surface.
    Limit evaluation accepts up to 32 faces at a vertex on an edge creased to 1.
    With simple=True positions and UVs are interpolated linearly, with fixed
    original vertices, edge midpoints, and per-face UVs. This mode uses discrete
    positions and linear UVs regardless of limit, boundary, and uv_smooth.

    The result contains vertices, faces, uvs (None when absent), sparse
    creases and corners remaining after refinement, face_source (an original
    face index per output face), and the kernel verification report. Each of
    seams and sharp accepts unique mesh edges as (i, j) pairs in either order.
    The result returns both fields as lists of (low, high) output vertex pairs.
    Each mark passes to both halves at each level, independently of UVs, normals,
    and numeric creases. At level zero the marks stay on the original edges.
    Invalid meshes and requests exceeding the budget raise ValueError.
    """
    nv = _sequence(vertices, "vertices", 0, _MAX_VERTICES)
    nf = _sequence(faces, "faces", 0, _MAX_FACES)
    _require(type(levels) is int and 0 <= levels <= 6, "levels must be an integer in 0..6")
    _require(type(limit) is bool, "limit must be a bool")
    _require(type(simple) is bool, "simple must be a bool")
    _require(isinstance(boundary, str) and boundary in _BOUNDARY, "unsupported boundary mode")
    _require(isinstance(uv_smooth, str) and uv_smooth in _UV_SMOOTH, "unsupported UV mode")
    _require(type(max_faces) is int and 1 <= max_faces <= _MAX_FACES, "invalid face limit")
    nc = 0
    for face in faces:
        nc += _sequence(face, "face", 3, _MAX_FACE_SIZE)
        _require(nc <= _MAX_CORNERS, "too many input face corners")
    expected_faces = nc * 4 ** (levels - 1) if levels else nf
    _require(expected_faces <= max_faces, f"face limit exceeded ({expected_faces} > {max_faces})")
    ne = _sequence(creases, "creases", 0, nc)
    nk = _sequence(corners, "corners", 0, nv)
    ns = _sequence(seams, "seams", 0, nc)
    nh = _sequence(sharp, "sharp", 0, nc)
    has_uv = uvs is not None
    if has_uv:
        _sequence(uvs, "UV faces", nf, nf)

    parts = ["subdivide", *map(str, (levels, int(limit), _BOUNDARY[boundary], _UV_SMOOTH[uv_smooth],
                                    max_faces, nv, nf, nc, int(has_uv), ne, nk))]
    for point in vertices:
        parts.extend(_coordinates(point, 3))
    for face in faces:
        parts.append(str(len(face)))
        parts.extend(str(_index(i, nv)) for i in face)
    if has_uv:
        for face, uv_face in zip(faces, uvs):
            _sequence(uv_face, "UV face", len(face), len(face))
            for uv in uv_face:
                parts.extend(_coordinates(uv, 2))
    for crease in creases:
        _sequence(crease, "edge crease", 3, 3)
        i, j, strength = crease
        parts.extend((str(_index(i, nv)), str(_index(j, nv)), _token(strength, 0, 1)))
    for corner in corners:
        _sequence(corner, "vertex crease", 2, 2)
        i, strength = corner
        parts.extend((str(_index(i, nv)), _token(strength, 0, 1)))
    if simple or ns or nh:
        parts.extend(("flags", str(int(simple)), str(ns), str(nh)))
        for name, pairs in (("seam", seams), ("sharp", sharp)):
            for pair in pairs:
                _sequence(pair, f"{name} edge", 2, 2)
                i, j = (_index(v, nv) for v in pair)
                _require(i != j, f"{name} edge endpoints must differ")
                parts.extend((str(i), str(j)))
    command = " ".join(parts)
    del parts
    return _decode(query(command), levels=levels, input_faces=faces,
                   expected_faces=expected_faces, has_uv=has_uv, seam_count=ns, sharp_count=nh)
