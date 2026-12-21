# SPDX-License-Identifier: GPL-3.0-or-later
"""Transfer high-resolution surface normals to a triangulated UV mesh.

Per mesh, the limit is 262,144 vertices and 524,288 triangles. Real inputs
must be finite and within magnitude 1,000,000. Mesh and UV shapes, index
ranges and real encodings are checked before kernels receive them. Kernel
checks reject degenerate triangles or UVs, unused source vertices, invalid
unit frames and zero source or interpolated normals.

Maps allow at most 2,048 texels per side and 1,048,576 total. Bounds on UV
box visits (16,777,216) and nearest-surface work (67,108,864 node/face
visits) reject excessive work before any map is returned.
"""

from __future__ import annotations

import math
import struct

from .dispatch import query
from .modeler import number

__all__ = ["smooth_normals", "tangent_frame", "to_tangent", "bake_normal_map"]

_MAX_VALUE = 1_000_000
_MAX_VERTICES = 262_144
_MAX_FACES = 524_288
_MAX_SIDE = 2_048
_MAX_PIXELS = 1_048_576


def _sequence(values, name, minimum, maximum):
    if type(values) not in (list, tuple) or not minimum <= len(values) <= maximum:
        raise ValueError(f"{name} must contain {minimum} to {maximum} entries")
    return values


def _integer(value, name, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer from {minimum} to {maximum}")
    return value


def _scalar(value, name, minimum=-_MAX_VALUE, maximum=_MAX_VALUE):
    if type(value) not in (int, float) or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be a finite number from {minimum} to {maximum}")
    value = number(value)
    if type(value) is int:
        return str(value)
    return "~" + str(struct.unpack("<Q", struct.pack("<d", value))[0])


def _rows(tokens, rows, dimensions, name, minimum=-_MAX_VALUE, maximum=_MAX_VALUE):
    for row in rows:
        for value in _sequence(row, name, dimensions, dimensions):
            tokens.append(_scalar(value, name, minimum, maximum))


def _mesh_size(vertices, triangles):
    return (
        len(_sequence(vertices, "vertices", 3, _MAX_VERTICES)),
        len(_sequence(triangles, "triangles", 1, _MAX_FACES)),
    )


def _mesh_tokens(tokens, vertices, triangles, vertex_count):
    _rows(tokens, vertices, 3, "position")
    for face in triangles:
        indices = _sequence(face, "triangle", 3, 3)
        a, b, c = (_integer(i, "triangle index", 0, vertex_count - 1) for i in indices)
        if a == b or b == c or c == a:
            raise ValueError("triangle indices must be distinct")
        tokens.extend((str(a), str(b), str(c)))


def _reply(command):
    response = query(command)
    if not response:
        raise RuntimeError("empty shading response")
    # Parse one row at a time so a large map needs no second list of text rows.
    start = 0
    while start < len(response):
        end = response.find("\n", start)
        if end < 0:
            end = len(response)
        fields = response[start:end].split()
        if not fields:
            raise RuntimeError("empty shading record")
        if fields[0] == "rejected":
            raise ValueError(" ".join(fields[1:]))
        yield fields
        start = end + 1


def _vectors(fields):
    try:
        values = tuple(float(value) for value in fields)
    except ValueError as exc:
        raise RuntimeError("invalid shading vector") from exc
    if any(not math.isfinite(value) or abs(value) > 1.00000001 for value in values):
        raise RuntimeError("invalid shading vector component")
    if any(not math.isclose(sum(x * x for x in values[i:i + 3]), 1.0, abs_tol=1e-8)
           for i in range(0, len(values), 3)):
        raise RuntimeError("non-unit shading vector")
    return values


def _normal(fields):
    if len(fields) != 4 or fields[0] != "n":
        raise RuntimeError("invalid shading normal record")
    return _vectors(fields[1:])


def _single(command):
    records = _reply(command)
    record = next(records)
    if next(records, None) is not None:
        raise RuntimeError("unexpected extra shading records")
    return record


def smooth_normals(vertices, triangles, *, mode=1):
    """Return one signed XYZ unit normal per vertex, using area (0) or angles (1).

    Vertices are XYZ triples, and triangles are triples of zero-based indices.
    Every vertex must be used. Winding is preserved. Invalid input raises ValueError.
    """
    mode = _integer(mode, "mode", 0, 1)
    nv, nf = _mesh_size(vertices, triangles)
    tokens = ["shading", "smooth", str(mode), str(nv), str(nf)]
    _mesh_tokens(tokens, vertices, triangles, nv)
    command = " ".join(tokens)
    del tokens
    result = [_normal(fields) for fields in _reply(command)]
    if len(result) != nv:
        raise RuntimeError("shading normal count mismatch")
    return result


def tangent_frame(positions, corner_uv):
    """Return (tangent, bitangent, normal, orientation) for one triangle.

    The three UV pairs follow the order of the three XYZ positions.
    Orientation is +1 or -1 for regular or mirrored UVs. Invalid input raises ValueError.
    """
    tokens = ["shading", "frame"]
    _rows(tokens, _sequence(positions, "positions", 3, 3), 3, "position")
    _rows(tokens, _sequence(corner_uv, "corner UV", 3, 3), 2, "UV")
    fields = _single(" ".join(tokens))
    if len(fields) != 11 or fields[0] != "frame":
        raise RuntimeError("invalid tangent frame record")
    try:
        orientation = float(fields[10])
    except ValueError as exc:
        raise RuntimeError("invalid tangent frame orientation") from exc
    if orientation not in (1.0, -1.0):
        raise RuntimeError("invalid tangent frame orientation")
    axes = _vectors(fields[1:10])
    return axes[:3], axes[3:6], axes[6:], int(orientation)


def to_tangent(frame, high_normals, barycentric):
    """Interpolate three high-resolution normals and return a signed tangent-space normal.

    Frame consists of (tangent, bitangent, normal), in that order. The XYZ
    normals and weights follow the source triangle's corner order. The three
    weights must lie in [0, 1] and sum to 1 within 1e-12. Invalid input raises ValueError.
    """
    tokens = ["shading", "sample"]
    _rows(tokens, _sequence(frame, "frame", 3, 3), 3, "axis")
    _rows(tokens, _sequence(high_normals, "high normals", 3, 3), 3, "normal")
    _rows(tokens, [barycentric], 3, "barycentric weight", 0, 1)
    return _normal(_single(" ".join(tokens)))


def bake_normal_map(
    high_vertices, high_triangles, low_vertices, low_triangles, corner_uv,
    *, width=256, height=256, mode=1, max_distance=None,
):
    """Return width * height signed tangent-space triples or None for uncovered texels.

    Both meshes use the same coordinate system and triangle winding. XYZ triples
    and zero-based index triples may be lists or tuples. Supply three UV pairs
    per low triangle in its index order, within one [0, 1] UV tile. Triangulate
    beforehand and retain corner UVs at seams. Decode with the same per-triangle
    frame, based on the target triangle's geometric normal and corner UVs.
    The source uses area (0) or angle (1) weighted smooth vertex normals.

    Texel centres start at the lower-left and advance by +U then +V.
    Each centre projects to the nearest point on the high surface in 3D,
    including triangle edges. An exact distance tie uses the first source
    triangle. max_distance limits the projection in mesh units, or None
    allows any distance. Returned triples are unit vectors in [-1, 1]
    and can be encoded in linear RGB as (normal + 1) / 2.

    Raises ValueError for invalid data, overlap at sampled centres, a covered
    texel beyond max_distance, empty coverage, or size/work limits.
    Transport errors and malformed kernel responses are raised to the caller.
    """
    width = _integer(width, "width", 1, _MAX_SIDE)
    height = _integer(height, "height", 1, _MAX_SIDE)
    size = width * height
    if size > _MAX_PIXELS:
        raise ValueError("texture pixel limit exceeded")
    mode = _integer(mode, "mode", 0, 1)
    distance = "none" if max_distance is None else _scalar(max_distance, "max distance", 0)
    hv, hf = _mesh_size(high_vertices, high_triangles)
    lv, lf = _mesh_size(low_vertices, low_triangles)
    _sequence(corner_uv, "corner UV faces", lf, lf)

    tokens = ["shading", "bake", str(width), str(height), str(mode), distance]
    tokens.extend((str(hv), str(hf), str(lv), str(lf)))
    _mesh_tokens(tokens, high_vertices, high_triangles, hv)
    _mesh_tokens(tokens, low_vertices, low_triangles, lv)
    for uv in corner_uv:
        _rows(tokens, _sequence(uv, "corner UV", 3, 3), 2, "UV", 0, 1)
    command = " ".join(tokens)
    del tokens

    records = _reply(command)
    header = next(records)
    if len(header) != 4 or header[:3] != ["map", str(width), str(height)]:
        raise RuntimeError("invalid shading map header")
    try:
        written = int(header[3])
    except ValueError as exc:
        raise RuntimeError("invalid shading map count") from exc
    if not 1 <= written <= size:
        raise RuntimeError("invalid shading map count")
    texels = [None] * size
    last = -1
    count = 0
    for fields in records:
        if len(fields) != 5 or fields[0] != "p":
            raise RuntimeError("invalid shading texel record")
        try:
            index = int(fields[1])
        except ValueError as exc:
            raise RuntimeError("invalid shading texel index") from exc
        if not last < index < size:
            raise RuntimeError("out-of-range or unordered shading texel")
        texels[index] = _vectors(fields[2:])
        last = index
        count += 1
    if count != written:
        raise RuntimeError("shading texel count mismatch")
    return texels
