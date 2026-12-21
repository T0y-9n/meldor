# SPDX-License-Identifier: GPL-3.0-or-later
"""Pass selected polygon-mesh elements to the fillet kernel."""

import math
import struct
from collections.abc import Sequence

from .dispatch import query
from .modeler import number

_MAX_VERTICES = 8_192
_MAX_FACES = 8_192
_MAX_CORNERS = 24_576
_MAX_FACE_SIZE = 128
_MAX_MATERIAL = 2_147_483_647
_MAX_COORD = 1_000_000
_WIDTHS = {"offset": 0, "width": 1, "depth": 2, "percent": 3, "absolute": 4}
_MITERS = {"sharp": 0, "arc": 1, "patch": 2}
_FILLS = {"grid": 0, "poly": 1}
_KINDS = ("original", "strip", "patch")
_STATUSES = ("done", "partial", "invalid", "rejected")
_ERRORS = (
    "none", "settings", "count", "non_finite", "range", "index", "face",
    "non_manifold", "attribute", "selection", "unsupported", "geometry",
    "overlap", "degenerate", "flipped", "topology", "intersection",
)


class FilletError(ValueError):
    """A fillet rejected by the kernel, with its diagnostics in report."""

    def __init__(self, reason, report):
        super().__init__(f"fillet: {reason}")
        self.report = report


def _require(valid, reason):
    if not valid:
        raise ValueError(f"fillet: {reason}")


def _size(values, label, minimum, maximum):
    _require(isinstance(values, Sequence) and not isinstance(values, (str, bytes, bytearray)),
             f"{label} must be a sequence")
    size = len(values)
    _require(minimum <= size <= maximum, f"{label} length {size} outside {minimum}..{maximum}")
    return size


def _index(value, maximum, label="index"):
    _require(type(value) is int and 0 <= value < maximum, f"{label} out of range")
    return value


def _bool(value, label):
    _require(type(value) is bool, f"{label} must be a bool")
    return int(value)


def _mode(value, options, label):
    _require(isinstance(value, str) and value in options, f"unsupported {label}")
    return options[value]


def _token(value, minimum, maximum, label, *, positive=False):
    _require(type(value) in (int, float) and minimum <= value <= maximum
             and (not positive or value > 0), f"{label} out of range")
    value = number(value)
    if type(value) is int:
        return str(value)
    bits, = struct.unpack("<Q", struct.pack("<d", value))
    return f"~{bits}"


def _coordinates(values, dimensions, label):
    _size(values, label, dimensions, dimensions)
    return [_token(value, -_MAX_COORD, _MAX_COORD, label) for value in values]


def _edge(values, nv):
    _size(values, "edge", 2, 2)
    i, j = (_index(v, nv, "edge vertex") for v in values)
    _require(i != j, "edge endpoints must differ")
    return (min(i, j), max(i, j))


def _selection(faces, edges, points, face_selection, affect, nv, nc):
    _size(edges, "edges", 0, nc)
    _size(points, "points", 0, nv)
    _size(face_selection, "face selection", 0, len(faces))
    if affect is None:
        affect = "vertices" if points else "edges"
    mode = _mode(affect, {"edges": 0, "vertices": 1}, "affect")
    if mode == 1:
        _require(points and not edges and not face_selection,
                 "vertex mode requires points and excludes edge and face selections")
        selected = [(_index(point, nv, "selected point"),) for point in points]
        _require(len(set(selected)) == len(selected), "duplicate selected point")
        return mode, selected

    _require(not points and (edges or face_selection), "edge mode requires edges or face selection")
    selected = [_edge(pair, nv) for pair in edges]
    seen = set(selected)
    _require(len(seen) == len(selected), "duplicate selected edge")
    for f in face_selection:
        face = faces[_index(f, len(faces), "selected face")]
        a = face[-1]
        for b in face:
            pair = (min(a, b), max(a, b))
            if pair not in seen:
                selected.append(pair)
                seen.add(pair)
            a = b
    _require(len(selected) <= nc, "too many selected edges")
    return mode, selected


def _row(lines, tag, width=None):
    row = next(lines, "").split()
    _require(row and row[0] == tag and (width is None or len(row) == width + 1),
             f"invalid {tag} row in kernel response")
    return row[1:]


def _slot(text):
    if text == "-":
        return None
    value = int(text)
    _require(value >= 0, "negative kernel index")
    return value


def _optional_index(text, upper):
    value = _slot(text)
    return None if value is None else _index(value, upper, "kernel index")


def _real_row(row):
    values = list(map(float, row))
    _require(all(map(math.isfinite, values)), "non-finite kernel result")
    return values


def _report(lines, selected):
    row = _row(lines, "report", 13)
    status, error = map(int, row[:2])
    _index(status, len(_STATUSES), "kernel status")
    _index(error, len(_ERRORS), "kernel error")
    scale, = _real_row(row[6:7])
    beveled, new, removed, strip, patch, skips = map(int, row[7:])
    _require(0 <= skips <= selected and min(beveled, new, removed, strip, patch) >= 0,
             "invalid kernel report counts")
    skipped = []
    for _ in range(skips):
        item, reason = map(int, _row(lines, "skip", 2))
        _index(item, selected, "skipped selection")
        _index(reason, len(_ERRORS), "skip reason")
        skipped.append(dict(item=item, error=_ERRORS[reason], error_code=reason))
    return dict(status=_STATUSES[status], status_code=status, error=_ERRORS[error],
                error_code=error, error_item=_optional_index(row[2], selected),
                error_vertex=_slot(row[3]), error_faces=[_slot(row[4]), _slot(row[5])],
                clamp=scale, beveled=beveled, new_vertices=new, removed_vertices=removed,
                strip_faces=strip, patch_faces=patch, skipped=skipped)


def _decode(response, *, input_nv, input_nf, selected, has_uv):
    lines = iter(response.splitlines())
    first = next(lines, "")
    if first.startswith("rejected "):
        reason = first.removeprefix("rejected ")
        raise FilletError(reason, {"status": "rejected", "error": reason})
    if first.startswith("report "):
        report = _report(iter(response.splitlines()), selected)
        _require(report["status"] in ("invalid", "rejected"), "missing kernel mesh")
        raise FilletError(report["error"], report)

    nv, nf, nc, uv, ns, nm = map(int, _row(iter((first,)), "result", 6))
    _require(0 < nv <= nc and 0 < 3 * nf <= nc and uv == int(has_uv)
             and 0 <= ns <= nc and 0 <= nm <= nc, "invalid kernel mesh counts")
    report = _report(lines, selected)
    _require(report["error"] == "none" and 0 < report["clamp"] <= 1
             and report["status"] == ("partial" if report["skipped"] else "done")
             and report["beveled"] + len(report["skipped"]) == selected,
             "kernel result was not verified")

    vertices, vertex_origins, vertex_elements = [], [], []
    for _ in range(nv):
        origin, element, *xyz = _row(lines, "v", 5)
        vertex_origins.append(_optional_index(origin, input_nv))
        vertex_elements.append(_optional_index(element, input_nv))
        vertices.append(_real_row(xyz))

    faces, face_sources, face_origins, face_kinds, face_elements, materials = [], [], [], [], [], []
    corner_count = 0
    for _ in range(nf):
        row = _row(lines, "f")
        _require(len(row) >= 8, "invalid kernel face")
        source, origin, kind, element, material, *indices = row
        kind = _KINDS[_index(int(kind), len(_KINDS), "face kind")]
        source = _optional_index(source, input_nf)
        origin = _optional_index(origin, input_nf)
        _require(source == origin if kind == "original" else origin is None,
                 "invalid kernel face source")
        domain = {"original": input_nf, "strip": selected, "patch": input_nv}
        face_elements.append(_index(int(element), domain[kind], "face element"))
        face_sources.append(source)
        face_origins.append(origin)
        face_kinds.append(kind)
        materials.append(_index(int(material), _MAX_MATERIAL + 1, "kernel material"))
        face = [_index(int(i), nv, "kernel vertex") for i in indices]
        faces.append(face)
        corner_count += len(face)
    _require(corner_count == nc, "invalid kernel corner count")
    uvs = [[_real_row(_row(lines, "uv", 2)) for _ in face] for face in faces] if uv else None
    sharp = [_edge(tuple(map(int, _row(lines, "sharp", 2))), nv) for _ in range(ns)]
    seams = [_edge(tuple(map(int, _row(lines, "seam", 2))), nv) for _ in range(nm)]
    _require(next(lines, None) is None, "extra kernel rows")
    return dict(vertices=vertices, faces=faces, uvs=uvs, face_sources=face_sources,
                face_origins=face_origins, face_kinds=face_kinds, face_elements=face_elements,
                vertex_origins=vertex_origins, vertex_elements=vertex_elements,
                materials=materials, sharp=sharp, seams=seams, report=report)


def bevel(vertices, faces, *, uvs=None, edges=(), points=(), width=0.1, segments=2,
          face_selection=(), affect=None, width_mode="offset", profile=0.5, clamp=True,
          miter_outer="sharp", miter_inner="sharp", spread=0.1, fill="grid",
          weights=(), materials=None, material=None, sharp=(), seams=(),
          mark_seam=False, mark_sharp=False, strict=True):
    """Bevel one selection in an oriented polygon mesh, with zero-based indices.

    vertices contains xyz triples and faces contains oriented vertex loops.
    uvs, when supplied, contains (u, v) pairs per face corner, in loop order.
    Edges are vertex-index pairs and points are vertex indices. face_selection
    adds every side of each indexed face (shared sides once). Explicit edges
    precede generated edges. Generated edges are visited in face_selection
    order, from each loop's closing side through its remaining sides.
    Weights in (0, 1] follow that resolved selection, or are omitted.
    affect is inferred from points, or may explicitly be "vertices" or
    "edges". Points and edge/face selections require separate calls.

    Width modes are offset, width (chord), depth, percent and absolute.
    Vertex mode supports offset, percent and absolute. Segments: 1..64
    subject to the work budget. Profile: 0..1. Outer miter: sharp, arc, patch.
    Inner miter: sharp, arc. spread is the positive inner arc spread.
    fill is grid or poly. clamp permits verified width reduction. strict=False
    allows the kernel to skip unsupported selected elements if any remain.
    materials contains optional input face material indices. material overrides
    only the generated faces. sharp and seams are input edge pairs, with
    mark_sharp and mark_seam carrying marked beveled edges to both strip sides.

    A verified result has vertices, faces, uvs (None if omitted), materials,
    sharp, seams, report and provenance. face_sources maps every face to the
    closest adjacent source by normal, using matching material then lower
    face index to break ties. Surviving faces keep their exact source.
    face_origins contains only exact old face IDs, with None for new faces.
    face_kinds is original/strip/patch. face_elements indexes input faces,
    resolved selection edges or input vertices respectively. selection lists
    the resolved vertex indices or canonical edge pairs and affect names its
    mode. vertex_origins gives retained input vertex IDs and vertex_elements
    gives the input corner vertex for new points. Absent provenance is None.

    Invalid Python inputs raise ValueError. Kernel refusal raises FilletError,
    a ValueError subclass with diagnostics on .report. A partial verified
    result has report["status"] == "partial" and lists skipped elements.
    """
    nv = _size(vertices, "vertices", 1, _MAX_VERTICES)
    nf = _size(faces, "faces", 1, _MAX_FACES)
    nc = sum(_size(face, "face", 3, _MAX_FACE_SIZE) for face in faces)
    _require(nc <= _MAX_CORNERS, "too many input corners")
    for face in faces:
        for vertex in face:
            _index(vertex, nv, "face vertex")

    mode, selected = _selection(faces, edges, points, face_selection, affect, nv, nc)
    width_id = _mode(width_mode, _WIDTHS, "width mode")
    _require(mode == 0 or width_id not in (1, 2), "unsupported vertex width mode")
    width_token = _token(width, 0, 100 if width_id == 3 else _MAX_COORD, "width", positive=True)
    _index(segments, 65, "segments")
    _require(segments > 0, "segments must be positive")
    profile_token = _token(profile, 0, 1, "profile")
    spread_token = _token(spread, 0, _MAX_COORD, "spread", positive=True)
    inner = _mode(miter_inner, _MITERS, "inner miter")
    _require(inner != 2, "unsupported inner miter")
    outer = _mode(miter_outer, _MITERS, "outer miter")
    fill_id = _mode(fill, _FILLS, "fill")
    material_id = "-" if material is None else _index(material, _MAX_MATERIAL + 1, "material")
    sharp_count = _size(sharp, "sharp edges", 0, nc)
    seam_count = _size(seams, "seams", 0, nc)
    count = len(selected)
    weight_count = _size(weights, "weights", 0, count)
    _require(weight_count in (0, count), "weights must match the resolved selection count")
    if materials is not None:
        _size(materials, "materials", nf, nf)
    if uvs is not None:
        _size(uvs, "UV faces", nf, nf)

    parts = ["fillet", "mesh", *map(str, (
        mode, width_id, width_token, segments, profile_token, _bool(clamp, "clamp"), outer,
        inner, spread_token, fill_id, material_id, _bool(mark_seam, "mark_seam"),
        _bool(mark_sharp, "mark_sharp"), _bool(strict, "strict"), nv, nf, nc,
        int(uvs is not None), int(materials is not None), sharp_count, seam_count,
        count, int(weight_count != 0),
    ))]
    for vertex in vertices:
        parts.extend(_coordinates(vertex, 3, "vertex coordinate"))
    for face in faces:
        parts.append(str(len(face)))
        parts.extend(map(str, face))
    if uvs is not None:
        for face, uv_face in zip(faces, uvs):
            _size(uv_face, "face UVs", len(face), len(face))
            for uv in uv_face:
                parts.extend(_coordinates(uv, 2, "UV coordinate"))
    if materials is not None:
        parts.extend(str(_index(m, _MAX_MATERIAL + 1, "material")) for m in materials)
    for pairs in (sharp, seams):
        for pair in pairs:
            parts.extend(map(str, _edge(pair, nv)))
    for element in selected:
        parts.extend(map(str, element))
    parts.extend(_token(weight, 0, 1, "weight", positive=True) for weight in weights)
    command = " ".join(parts)
    del parts
    result = _decode(query(command), input_nv=nv, input_nf=nf, selected=count, has_uv=uvs is not None)
    result["affect"] = "vertices" if mode == 1 else "edges"
    result["selection"] = [element[0] for element in selected] if mode == 1 else selected
    return result
