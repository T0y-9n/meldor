# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure-array Python interface to the Wireframe kernel."""

from collections.abc import Sequence
import math
import struct

from .dispatch import query


_MAX_VERTICES = 4_000_000
_MAX_FACES = 16_000_000
_MAX_CORNERS = 16_000_000
_MAX_FACE_SIZE = _MAX_CORNERS
_MAX_COORD = 1_000_000.0
_INVALID = ("none", "settings", "mesh", "coordinate", "too_big", "non_manifold", "degenerate")


def _require(condition, message):
    if not condition:
        raise ValueError("wireframe: " + message)


def _sequence(value, name, minimum, maximum):
    _require(isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)),
             name + " must be a sequence")
    size = len(value)
    _require(minimum <= size <= maximum, "{} length {} outside {}..{}".format(name, size, minimum, maximum))
    return size


def _integer(value, name, maximum):
    _require(type(value) is int and 0 <= value <= maximum, "{} must be an integer in 0..{}".format(name, maximum))
    return value


def _real(value, name, minimum, maximum):
    _require(type(value) in (int, float), name + " must be a real number")
    value = float(value)
    _require(math.isfinite(value) and minimum <= value <= maximum, "{} outside {}..{}".format(name, minimum, maximum))
    return value


def _token(value):
    return "~{}".format(struct.unpack(">Q", struct.pack(">d", value))[0])


def _float_token(word):
    if word.startswith("~"):
        bits = int(word[1:])
        value = struct.unpack(">d", struct.pack(">Q", bits))[0]
    else:
        value = float(word)
    return value


def _decoded_index(word, upper, name):
    try:
        value = int(word)
    except (TypeError, ValueError) as error:
        raise ValueError("wireframe: invalid kernel {}".format(name)) from error
    _require(0 <= value < upper, "invalid kernel {}".format(name))
    return value


def _decode(text, *, input_vertices, input_faces):
    lines = iter(text.splitlines())
    header = next(lines, "").split()
    if header[:1] == ["rejected"]:
        reason = " ".join(header[1:])
        if len(header) >= 3 and header[1] == "engine":
            code = int(header[2])
            if 0 <= code < len(_INVALID):
                reason = "{} ({})".format(_INVALID[code], " ".join(header[3:]))
        raise ValueError("wireframe: " + reason)

    _require(len(header) == 8 and header[0] == "result", "invalid kernel result header")
    status, invalid = int(header[1]), int(header[2])
    bad = None if header[3] == "none" else int(header[3])
    n_vertices, n_faces, n_creases = map(int, header[4:7])
    crease_weight = _float_token(header[7])
    _require(status == 0 and invalid == 0 and bad is None, "kernel refused the mesh")
    _require(0 <= n_vertices <= _MAX_VERTICES + 2 * _MAX_CORNERS,
             "invalid kernel vertex count")
    _require(0 <= n_faces <= _MAX_FACES and 0 <= n_creases <= _MAX_CORNERS * 4,
             "invalid kernel output counts")

    checks_row = next(lines, "").split()
    _require(len(checks_row) == 11 and checks_row[0] == "checks", "invalid kernel checks row")
    checks = {
        "passed": checks_row[1] == "1",
        "used_vertices": int(checks_row[2]),
        "loose_vertices": int(checks_row[3]),
        "border_edges": int(checks_row[4]),
        "overlapping_edges": int(checks_row[5]),
        "worst_overlap": _float_token(checks_row[6]),
        "overlap_face": None if checks_row[7] == "none" else int(checks_row[7]),
        "max_safe_thickness": _float_token(checks_row[8]),
        "spikes": int(checks_row[9]),
        "worst_stretch": _float_token(checks_row[10]),
    }
    _require(checks_row[1] in ("0", "1"), "invalid checks boolean")
    _require(checks["used_vertices"] <= input_vertices and checks["loose_vertices"] <= input_vertices,
             "invalid kernel vertex report")
    _require(checks["overlap_face"] is None or checks["overlap_face"] < input_faces,
             "invalid kernel overlap face")

    vertices, vertex_source = [], []
    for _ in range(n_vertices):
        row = next(lines, "").split()
        _require(len(row) == 5 and row[0] == "v", "invalid kernel vertex row")
        point = tuple(_float_token(word) for word in row[1:4])
        _require(all(math.isfinite(value) for value in point), "non-finite kernel output vertex")
        vertices.append(point)
        source = int(row[4])
        _require(0 <= source < input_vertices, "invalid kernel vertex source")
        vertex_source.append(source)

    faces, face_source, face_material = [], [], []
    for _ in range(n_faces):
        row = next(lines, "").split()
        _require(len(row) >= 4 and row[0] == "f", "invalid kernel face row")
        source = int(row[1])
        material = int(row[2])
        count = int(row[3])
        _require(0 <= source < input_faces and 0 <= material <= 2 * _MAX_FACES,
                 "invalid kernel face source or material")
        _require(count >= 3 and len(row) == 4 + count, "invalid kernel face layout")
        face = [_decoded_index(word, n_vertices, "face index") for word in row[4:]]
        faces.append(face)
        face_source.append(source)
        face_material.append(material)

    crease_edges = []
    for _ in range(n_creases):
        row = next(lines, "").split()
        _require(len(row) == 3 and row[0] == "e", "invalid kernel crease row")
        a = _decoded_index(row[1], n_vertices, "crease index")
        b = _decoded_index(row[2], n_vertices, "crease index")
        _require(a != b, "invalid kernel crease edge")
        crease_edges.append((a, b))

    _require(next(lines, "") == "", "unexpected data after kernel output")
    _require(len(vertex_source) == n_vertices and len(face_source) == len(faces), "incomplete kernel sources")
    return dict(
        vertices=vertices,
        faces=faces,
        face_material=face_material,
        face_source=face_source,
        vertex_source=vertex_source,
        crease_edges=crease_edges,
        crease_weight=crease_weight,
        checks=checks,
    )


def wireframe(vertices, faces, *, thickness=0.02, offset=0.0, even=True, relative=False,
              boundary=False, replace=True, crease=False, crease_weight=1.0,
              material_offset=0, material_count=0, face_material=(), weights=(),
              weight_floor=0.0, invert=False, max_faces=16_000_000, spike_limit=4.0):
    """Build a Wireframe result from arrays without touching Blender objects.

    `vertices` is a sequence of xyz triples and `faces` a sequence of index
    sequences. Optional `face_material` has one material index per input face.
    Optional `weights` has one vertex-group weight per input vertex. The result
    contains positions, polygon arrays, provenance, crease edges and checks.
    """
    nv = _sequence(vertices, "vertices", 0, _MAX_VERTICES)
    nf = _sequence(faces, "faces", 0, _MAX_FACES)
    _require(nv > 0 or nf == 0, "faces require vertices")
    thickness = _real(thickness, "thickness", 0.0, _MAX_COORD)
    offset = _real(offset, "offset", -1.0, 1.0)
    crease_weight = _real(crease_weight, "crease_weight", 0.0, 1.0)
    weight_floor = _real(weight_floor, "weight_floor", 0.0, 1.0)
    spike_limit = _real(spike_limit, "spike_limit", 1.0, 1e12)
    for name, value in (("even", even), ("relative", relative), ("boundary", boundary),
                        ("replace", replace), ("crease", crease), ("invert", invert)):
        _require(type(value) is bool, name + " must be a bool")
    material_offset = _integer(material_offset, "material_offset", _MAX_FACES)
    material_count = _integer(material_count, "material_count", _MAX_FACES)
    max_faces = _integer(max_faces, "max_faces", _MAX_FACES)
    _require(max_faces >= 1, "max_faces must be at least 1")

    _require(3 * nv + 4 * nf + 19 <= 8_000_000, "wireframe request exceeds the token budget")
    points = []
    for point in vertices:
        _sequence(point, "vertex", 3, 3)
        points.append(tuple(_real(component, "coordinate", -_MAX_COORD, _MAX_COORD) for component in point))

    polygons = []
    corner_count = 0
    for face in faces:
        size = _sequence(face, "face", 3, _MAX_FACE_SIZE)
        _require(corner_count + size <= _MAX_CORNERS, "corner count exceeds the engine limit")
        polygon = []
        seen = set()
        for index in face:
            index = _integer(index, "face vertex", max(0, nv - 1))
            _require(index not in seen, "face contains a repeated vertex")
            seen.add(index)
            polygon.append(index)
        polygons.append(tuple(polygon))
        corner_count += size
    _require(corner_count <= _MAX_CORNERS, "corner count exceeds the engine limit")
    _require(corner_count >= 3 * nf, "invalid corner count")

    if face_material is None:
        materials = ()
    else:
        material_count_input = _sequence(face_material, "face_material", 0, nf)
        if material_count_input == 0:
            materials = ()
        else:
            _require(material_count_input == nf, "face_material must have one index per face")
            materials = tuple(_integer(index, "material index", _MAX_FACES) for index in face_material)
    if weights is None:
        vertex_weights = ()
    else:
        weight_count = _sequence(weights, "weights", 0, nv)
        if weight_count == 0:
            vertex_weights = ()
        else:
            _require(weight_count == nv, "weights must have one value per vertex")
            vertex_weights = tuple(_real(weight, "weight", 0.0, 1.0) for weight in weights)

    header = (
        _token(thickness), _token(offset), int(even), int(relative), int(boundary), int(replace),
        int(crease), _token(crease_weight), material_offset, material_count, _token(weight_floor),
        int(invert), max_faces, _token(spike_limit), nv, nf, corner_count,
        int(bool(materials)), int(bool(vertex_weights)),
    )
    _require(19 + 3 * nv + nf + corner_count + len(materials) + len(vertex_weights) <= 8_000_000,
             "wireframe request exceeds the token budget")
    payload = []
    for point in points:
        payload.extend(_token(component) for component in point)
    for face in polygons:
        payload.append(len(face))
        payload.extend(face)
    payload.extend(materials)
    payload.extend(_token(weight) for weight in vertex_weights)
    command = "wireframe " + " ".join(map(str, header + tuple(payload)))
    _require(len(command) < 32 * 1024 * 1024, "wireframe request exceeds the byte limit")
    return _decode(query(command), input_vertices=nv, input_faces=nf)
