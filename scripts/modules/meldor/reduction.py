# SPDX-License-Identifier: GPL-3.0-or-later
"""Reduce polygon meshes through the kernel's mesh command."""

import math
from collections.abc import Sequence

from .dispatch import query
from .modeler import encode_value, number

_MAX_VERTICES = 131_072
_MAX_TRIANGLES = 65_536
_MAX_PLANAR_TRIANGLES = 4_096
_MAX_FACE_SIZE = 128
_MAX_COORD = 1_000_000
_MAX_MATERIAL = 2_147_483_647
_MODES = {"collapse": 0, "unsubdivide": 1, "planar": 2}
_AXES = {"X": 0, "Y": 1, "Z": 2, None: 3}
_STOPS = {0: "target", 1: "blocked", 2: "complete", 3: "no_grid", 5: "safety"}
_SKIPS = (
    "protected", "attribute", "material", "uv", "open", "guard", "symmetry",
    "local_limit", "cost", "irregular", "angle", "delimit_normal", "delimit_material",
    "delimit_seam", "delimit_sharp", "delimit_uv", "hole", "self_intersect", "uv_fold",
)
_EDGE_ROWS = {"seam": "seams", "sharp": "sharp", "protected": "protected_edges"}
_ERRORS = {
    "engine": ("none", "settings", "count", "coordinate", "face", "degenerate",
               "non_manifold", "duplicate", "attribute", "edge_list"),
    "polygon": ("none", "face_index", "degenerate", "non_manifold", "duplicate"),
}


def _require(ok, message):
    if not ok:
        raise ValueError(f"reduce: {message}")


def _size(value, name, low, high):
    _require(isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)),
             f"{name} must be a sequence")
    n = len(value)
    _require(low <= n <= high, f"{name} length {n} outside {low}..{high}")
    return n


def _int(value, name, low, high):
    _require(type(value) is int and low <= value <= high, f"{name} outside {low}..{high}")
    return value


def _real(value, name, low, high):
    _require(type(value) in (int, float) and low <= value <= high, f"{name} outside {low}..{high}")
    return number(value)


def _coords(point, name, n):
    _size(point, name, n, n)
    return [encode_value(_real(x, name, -_MAX_COORD, _MAX_COORD)) for x in point]


def _row(lines, tag, width=None):
    row = next(lines, "").split()
    _require(row and row[0] == tag and (width is None or len(row) == width + 1),
             f"invalid {tag} row in kernel response")
    return row[1:]


def _point(values):
    point = list(map(float, values))
    _require(all(map(math.isfinite, point)), "non-finite kernel coordinate")
    return point


def _report(status, stop, done, before, tb, nf, ta, target, nv, normalized, skips, *,
            mode, ratio, goal):
    _require(status in (0, 1) and stop in _STOPS, "invalid kernel status")
    engine_stop = _STOPS[stop]
    goal_met = None if goal is None else nf <= goal
    requested_triangles = int(ratio * tb) if mode == "collapse" else None
    partial = status == 1
    reason = engine_stop
    if engine_stop != "safety" and goal_met is False:
        partial, reason = True, "face_goal_unmet"
    elif goal_met and engine_stop == "blocked" and requested_triangles is not None and ta <= requested_triangles:
        partial, reason = False, "face_goal_met"
    return dict(
        mode=mode, status="partial" if partial else "done", stop=reason,
        engine_status="partial" if status else "done", engine_stop=engine_stop, done=done,
        faces_before=before, normalized_faces=normalized, faces_after=nf, vertices_after=nv,
        triangles_before=tb, triangles_after=ta, target_triangles=target if mode == "collapse" else None,
        requested_triangles=requested_triangles, actual_triangle_ratio=ta / tb,
        max_faces=goal, face_goal_met=goal_met, skipped=dict(zip(_SKIPS, skips)),
    )


def _decode(text, *, input_vertices, input_faces, triangles, has_uv, has_material,
            pins, weights, mode, ratio, goal, has_normals=False):
    lines = iter(text.splitlines())
    header = next(lines, "").split()
    if header[:1] == ["rejected"]:
        reason = " ".join(header[1:])
        if len(header) == 3 and header[1] in _ERRORS and header[2].isdigit():
            code = int(header[2])
            names = _ERRORS[header[1]]
            if code < len(names):
                reason = names[code]
        raise ValueError(f"reduce: {reason}")
    _require(len(header) == 11 and header[0] == "result", "invalid kernel result header")
    status, stop, done, before, tb, nf, ta, target, nv, normalized = map(int, header[1:])
    _require(before == input_faces and tb == triangles and 1 <= nf <= ta <= tb
             and 1 <= nv <= input_vertices and before <= normalized <= tb
             and 0 <= target <= tb and done >= 0, "inconsistent kernel counts")
    skipped = list(map(int, _row(lines, "skipped", len(_SKIPS))))
    _require(min(skipped) >= 0, "invalid skipped counts")
    report = _report(status, stop, done, before, tb, nf, ta, target, nv, normalized, skipped,
                     mode=mode, ratio=ratio, goal=goal)

    vertices, vertex_source = [], []
    for _ in range(nv):
        source, *point = _row(lines, "v", 4)
        vertex_source.append(_int(int(source), "vertex source", 0, input_vertices - 1))
        vertices.append(_point(point))
    _require(len(set(vertex_source)) == nv, "repeated kernel vertex source")
    faces, face_sources, materials = [], [], []
    for _ in range(nf):
        row = _row(lines, "f")
        _require(len(row) >= 6, "incomplete kernel face")
        material, count = map(int, row[:2])
        _require(1 <= count <= len(row) - 5, "invalid kernel face source count")
        face_sources.append([_int(int(i), "face source", 0, input_faces - 1)
                             for i in row[2:2 + count]])
        faces.append([_int(int(i), "face index", 0, nv - 1) for i in row[2 + count:]])
        materials.append(_int(material, "material", 0, _MAX_MATERIAL))
    _require(sum(len(face) - 2 for face in faces) == ta, "inconsistent kernel triangle count")
    uvs = [[_point(_row(lines, "uv", 2)) for _ in face] for face in faces] if has_uv else None
    attributes = {name: [] for name in _EDGE_ROWS.values()}
    if has_normals:
        normals = [[_point(_row(lines, "n", 3)) for _ in face] for face in faces]
        _require(all(abs(sum(x*x for x in n) - 1.0) <= 0.0001 for face in normals for n in face),
                 "invalid corner normal in kernel response")
        attributes["normals"] = normals
    for line in lines:
        row = line.split()
        _require(len(row) == 3 and row[0] in _EDGE_ROWS, "invalid kernel edge row")
        i, j = (_int(int(token), "edge index", 0, nv - 1) for token in row[1:])
        _require(i != j, "invalid kernel edge endpoints")
        attributes[_EDGE_ROWS[row[0]]].append((i, j))
    pinned = set(pins)
    return dict(
        vertices=vertices, faces=faces, uvs=uvs, materials=materials if has_material else None,
        vertex_source=vertex_source, face_sources=face_sources, report=report,
        pins=[i for i, original in enumerate(vertex_source) if original in pinned],
        weights=[weights[i] for i in vertex_source] if weights is not None else None, **attributes,
    )


def reduce(vertices, faces, *, uvs=None, normals=None, materials=None, seams=(), sharp=(), pins=(),
           protected_edges=(), weights=None, mode="collapse", ratio=0.5, triangulate=False,
           symmetry=None, invert_group=False, group_strength=1.0, iterations=0,
           angle_deg=5.0, dissolve_boundaries=False, delimit_normal=True, delimit_material=False,
           delimit_seam=False, delimit_sharp=False, delimit_uv=False, max_faces=None):
    """Return the reduced mesh and a report, including safe partial results.

    Indices are zero-based. Supply xyz vertices, polygon loops, per-corner
    (u, v) pairs nested by face, and one integer material per face. The three
    edge lists contain vertex pairs on actual edges. Pins are vertex indices
    and weights are 0..1 values per vertex. Missing UVs, materials or weights
    are returned as None. Edge, pin and face indices in the returned mesh
    refer to output vertices. The source arrays refer to the original mesh.

    For Collapse, normals can hold a unit vector for every corner, nested
    by face. Split normals protect their vertices. Other normals follow the
    same interpolation as UVs. Only requests with normals return that key.

    Collapse uses a triangle ratio, with optional triangulation, symmetry
    across X/Y/Z through zero, and vertex-group inversion and strength.
    Unsubdivide uses 0..32 iterations. Planar uses 0..180 degrees, boundary
    dissolution, and the five delimiter flags. An optional max_faces checks
    the polygon count in all modes. If needed, Collapse tries a tighter
    triangle target. For Planar and Unsubdivide the face goal is a result check.
    Input polygons above four corners are triangulated with their source kept.
    Malformed or over-budget requests raise ValueError.
    """
    _require(isinstance(mode, str) and mode in _MODES, "unsupported mode")
    _require(symmetry is None or (isinstance(symmetry, str) and symmetry in _AXES),
             "symmetry must be X, Y, Z or None")
    ratio = _real(ratio, "ratio", 0, 1)
    strength = _real(group_strength, "group_strength", 0, 1)
    angle = _real(angle_deg, "angle_deg", 0, 180)
    _int(iterations, "iterations", 0, 32)
    if max_faces is not None:
        _int(max_faces, "max_faces", 0, _MAX_TRIANGLES)
    flags = (dissolve_boundaries, delimit_normal, delimit_material,
             delimit_seam, delimit_sharp, delimit_uv)
    _require(all(type(b) is bool for b in (triangulate, invert_group, *flags)),
             "triangulate, invert_group and planar flags must be bools")

    nv = _size(vertices, "vertices", 1, _MAX_VERTICES)
    budget = _MAX_PLANAR_TRIANGLES if mode == "planar" else _MAX_TRIANGLES
    nf = _size(faces, "faces", 1, budget)
    nc = 0
    for face in faces:
        nc += _size(face, "face", 3, _MAX_FACE_SIZE)
    triangles = nc - 2 * nf
    _require(triangles <= budget, f"work limit exceeded ({triangles} > {budget} triangles)")
    has_uv, has_material, has_weights = uvs is not None, materials is not None, weights is not None
    if has_uv:
        _size(uvs, "UV faces", nf, nf)
    if has_material:
        _size(materials, "materials", nf, nf)
    if has_weights:
        _size(weights, "weights", nv, nv)

    attrs = (seams, sharp, protected_edges)
    sizes = [_size(edges, name, 0, nc)
             for edges, name in zip(attrs, ("seams", "sharp", "protected_edges"))]
    n_pins = _size(pins, "pins", 0, nv)
    settings = (_MODES[mode], ratio, int(triangulate), _AXES[symmetry], int(invert_group),
                strength, iterations, angle, *map(int, flags))
    goal = "-" if max_faces is None else str(max_faces)
    header = (nv, nf, nc, int(has_uv), int(has_material), *sizes, n_pins, int(has_weights))
    if normals is not None:
        _require(mode == "collapse", "corner normals require collapse mode")
        _size(normals, "normal faces", nf, nf)
    kind = "mesh_normals" if normals is not None else "mesh"
    parts = ["reduce", kind, *map(encode_value, settings), goal, *map(str, header)]
    for point in vertices:
        parts.extend(_coords(point, "vertex", 3))
    for face in faces:
        parts.append(str(len(face)))
        parts.extend(str(_int(i, "vertex index", 0, nv - 1)) for i in face)
    if has_uv:
        for face, uv_face in zip(faces, uvs):
            _size(uv_face, "UV face", len(face), len(face))
            for uv in uv_face:
                parts.extend(_coords(uv, "UV", 2))
    if has_material:
        parts.extend(str(_int(m, "material", 0, _MAX_MATERIAL)) for m in materials)
    for edges in attrs:
        for pair in edges:
            _size(pair, "edge", 2, 2)
            parts.extend(str(_int(i, "edge index", 0, nv - 1)) for i in pair)
    parts.extend(str(_int(i, "pin index", 0, nv - 1)) for i in pins)
    if has_weights:
        parts.extend(encode_value(_real(w, "weight", 0, 1)) for w in weights)
    if normals is not None:
        for face, vectors in zip(faces, normals):
            _size(vectors, "normal face", len(face), len(face))
            for normal in vectors:
                parts.extend(_coords(normal, "normal", 3))
    command = " ".join(parts)
    del parts
    return _decode(query(command), input_vertices=nv, input_faces=nf, triangles=triangles,
                   has_uv=has_uv, has_material=has_material, pins=pins, weights=weights,
                   mode=mode, ratio=ratio, goal=max_faces, has_normals=normals is not None)
