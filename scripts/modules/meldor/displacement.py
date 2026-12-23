# SPDX-License-Identifier: GPL-3.0-or-later
"""Evaluate displacement and report geometric changes without editing a scene."""

from io import StringIO
from struct import Struct
import math

from . import baking as _b
from .dispatch import binary_query, query
from . import material_packet as _packet
from .mesh_material import _write_graph
from .subdivision import _BOUNDARY, _UV_SMOOTH, _ENGINE_ERRORS

__all__ = ["displace_material", "displace_modifier"]

_DIRECTION = ("x", "y", "z", "normal", "rgb_to_xyz", "custom_normal")
_COORDS = ("local", "global", "object", "uv")
_PROGRESS = ("linear", "quadratic", "easing", "diagonal", "spherical", "quadratic_sphere", "radial")
_SPACE = ("object", "world", "tangent")
_IDENTITY = ((1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0))
_MAX_WORK = 250_000_000
_MAX_FACES = 65_536
_EDGE_SAMPLES = (0.19098300562505255, 0.25, 0.5, 0.75, 0.8090169943749475)
_REASONS = ("none", "settings", "mesh", "coordinate", "work_or_size", "graph", "socket",
            "surface_required", "missing_uv", "unsupported_face", "offset")
_STOPS = ("detail_met", "level_limit", "face_limit", "work_limit", "detail_unchecked", "geometry")
_COUNTS = ("passed", "geometry_ok", "evaluated", "loose", "flipped_faces", "flipped_face",
           "collapsed_faces", "winding_conflicts", "nonmanifold_edges", "closed", "closed_shells",
           "reversed_shells", "flat_shells", "seam_vertices", "seam_jumps", "seam_vertex",
           "edges", "coarse_edges", "edge_a", "edge_b", "inside_out")
_MEASURES = ("volume_before", "volume_after", "max_offset", "mean_offset", "worst_seam", "worst_detail")
_REAL, _XYZ, _UV = Struct(">d"), Struct(">ddd"), Struct(">dd")
_fields = _b._write_fields


def _enum(value, name, options):
    if type(value) is not str or value not in options:
        raise ValueError(f"{name} must be one of {', '.join(options)}")
    return options.index(value)


def _keys(data, name, allowed):
    if type(data) is not dict or data.keys() - set(allowed):
        raise ValueError(f"Unknown or invalid {name} fields")


def _matrix(write, matrix):
    rows = _b._seq(matrix, "affine matrix", 3, 4)
    if len(rows) == 4 and tuple(_b._seq(rows[3], "affine row", 4, 4)) != (0, 0, 0, 1):
        raise ValueError("Perspective transforms cannot be applied to a mesh")
    _b._write_vectors(write, rows[:3], 4, "affine matrix")


def _socket(write, value, graph, *, vector=False, linked=False):
    if type(value) is dict and value.keys() == {"link"}:
        index, output = _b._seq(value["link"], "link", 2, 2)
        _fields(write, ("l", _b._int(index, "node", 0, len(graph) - 2), _b._int(output, "output", 0, 63)))
    elif linked or type(value) is dict:
        raise ValueError("Expected a link to a numeric node output")
    elif vector:
        _fields(write, ("v", *(_b._real(v, "vector") for v in _b._seq(value, "vector", 3, 3))))
    else:
        _fields(write, ("s", _b._real(value, "socket")))


def _graph(write, spec, index):
    # The surface validator needs a terminal shader. It is never sampled.
    nodes = _b._seq(spec.get("nodes", ()), "nodes", 0, 127)
    graph = [*nodes, {"kind": "principled"}]
    _write_graph(write, graph, index, extended=True)
    return graph


def _materials(write, mesh, materials, face_material, image_count):
    specs = _b._seq(materials, "materials", 1, 128)
    _fields(write, (len(specs),))
    total = 0
    for i, spec in enumerate(specs):
        _keys(spec, "material", ("nodes", "height", "vector", "midlevel", "scale", "normal", "space"))
        vector = "vector" in spec
        if vector == ("height" in spec) or (vector and "normal" in spec):
            raise ValueError("Use height with an optional linked normal, or vector alone")
        space = spec.get("space", "tangent" if vector else "object")
        _fields(write, (int(vector), _enum(space, "space", _SPACE if vector else _SPACE[:2])))
        graph = _graph(write, spec, i)
        total += len(graph)
        if total > 2048:
            raise ValueError("All materials together may use at most 2048 nodes including terminals")
        value = spec["vector" if vector else "height"]
        if type(value) is dict and "image" in value:
            _keys(value, "image input", ("image", "channel", "interpolation", "extension"))
            if not mesh.uvs or not image_count:
                raise ValueError("Image displacement requires pixels and a UV map")
            _fields(write, ("i", _b._int(value["image"], "image", 0, image_count - 1),
                            _b._choice(value.get("interpolation", "linear"), "interpolation", _packet._INTERPOLATION),
                            _b._choice(value.get("extension", "repeat"), "extension", _packet._EXTENSION),
                            _enum(value.get("channel", "color"), "channel", ("color", "red", "green", "blue"))))
        else:
            _socket(write, value, graph, vector=vector)
        _socket(write, spec.get("midlevel", 0.0 if vector else 0.5), graph)
        _socket(write, spec.get("scale", 1.0), graph)
        if not vector:
            _fields(write, (int("normal" in spec),))
            if "normal" in spec:
                _socket(write, spec["normal"], graph, vector=True, linked=True)
    nf = len(mesh.faces)
    if face_material is None and len(specs) == 1:
        face_material = [0] * nf
    assignment = _b._seq(face_material, "face_material", nf, nf)
    _fields(write, (_b._int(i, "material index", 0, len(specs) - 1) for i in assignment))


def _texture(write, texture, count):
    if texture is None:
        _fields(write, (0,))
        return
    if type(texture) is not dict:
        raise ValueError("Expected a texture specification")
    kind = texture.get("kind")
    if kind == "samples":
        _keys(texture, "samples", ("kind", "values"))
        _fields(write, (4,))
        _b._write_vectors(write, _b._seq(texture.get("values"), "samples", count, count), 4, "samples")
        return
    if kind == "nodes":
        _keys(texture, "nodes", ("kind", "nodes", "output"))
        _fields(write, (3,))
        graph = _graph(write, texture, 0)
        _socket(write, texture.get("output"), graph, linked=True)
        return
    common = ("kind", "brightness", "contrast", "clamp")
    if kind == "blend":
        _keys(texture, "blend", (*common, "progression", "flip_axis"))
        _fields(write, (1, _enum(texture.get("progression", "linear"), "progression", _PROGRESS),
                        _b._flag(texture.get("flip_axis", False), "flip_axis")))
    elif kind == "wood":
        _keys(texture, "wood", (*common, "wood", "wave"))
        _fields(write, (2, _enum(texture.get("wood", "bands"), "wood", ("bands", "rings")),
                        _enum(texture.get("wave", "sin"), "wave", ("sin", "saw", "tri"))))
    else:
        raise ValueError("Texture kind must be blend, wood, nodes or samples")
    _fields(write, (_b._real(texture.get("brightness", 1.0), "brightness"),
                    _b._real(texture.get("contrast", 1.0), "contrast"),
                    _b._flag(texture.get("clamp", True), "clamp")))


def _modifier(write, mesh, detail, *, direction, space, coords, strength, midlevel, texture,
              texture_matrix, weights, invert, custom_normals):
    nv = len(mesh.positions)
    _fields(write, (_enum(direction, "direction", _DIRECTION), _enum(space, "space", ("local", "global")),
                    _enum(coords, "coords", _COORDS), _b._real(strength, "strength"),
                    _b._real(midlevel, "midlevel"), int(texture_matrix is not None)))
    if texture_matrix is not None:
        if coords != "object":
            raise ValueError("texture_matrix requires object coordinates")
        _matrix(write, texture_matrix)
    invert = _b._flag(invert, "invert")
    _fields(write, (int(weights is not None),))
    if weights is not None:
        _fields(write, (invert,))
        _fields(write, (_b._real(w, "weight", 0, 1) for w in _b._seq(weights, "weights", nv, nv)))
    elif invert:
        raise ValueError("invert requires weights")
    if direction == "custom_normal":
        rows = _b._seq(custom_normals, "custom_normals", nv, nv)
        _b._write_vectors(write, rows, 3, "custom_normals")
    elif custom_normals is not None:
        raise ValueError("Set direction to custom_normal to use custom_normals")
    _texture(write, texture, nv + mesh.corners * (int(coords == "uv") + len(_EDGE_SAMPLES) * detail))


def _evaluate(data, emit, *, material, image_specs, object_matrix=_IDENTITY, uv_set=0, texture_space=None,
              check_detail=True, seam_tolerance=0.0001, detail_tolerance=0.001, adjust=False,
              levels=0, max_levels=None, max_faces=_MAX_FACES, max_work=_MAX_WORK, limit=True,
              boundary="keep_corners", uv_smooth="keep_boundaries"):
    mesh = _b._Mesh(data, "mesh")
    detail = _b._flag(check_detail, "check_detail")
    adjust = _b._flag(adjust, "adjust")
    levels = _b._int(levels, "levels", 0, 6 if material else 0)
    top = levels if max_levels is None else _b._int(max_levels, "max_levels", levels, 6 if material else 0)
    if top > levels and not detail:
        raise ValueError("Automatic refinement requires check_detail")
    if top and (len(mesh.uvs) > 1 or mesh.colors or mesh.normals):
        raise ValueError("Subdivision supports one UV set and no custom corner colors or normals")
    with StringIO() as out:
        out.write("displace 1 material" if material else "displace 1 modifier")
        _fields(out.write, (_b._real(seam_tolerance, "seam_tolerance", 0),
                            _b._real(detail_tolerance, "detail_tolerance", 0), detail, adjust,
                            _b._int(max_work, "max_work", 1, _MAX_WORK), levels, top,
                            _b._int(max_faces, "max_faces", len(mesh.faces), _MAX_FACES),
                            _b._flag(limit, "limit"), _b._choice(boundary, "boundary", _BOUNDARY),
                            _b._choice(uv_smooth, "uv_smooth", _UV_SMOOTH),
                            _b._int(uv_set, "uv_set", 0, max(0, len(mesh.uvs) - 1)), int(texture_space is not None)))
        if texture_space is not None:
            _b._write_vectors(out.write, _b._seq(texture_space, "texture_space", 2, 2), 3, "texture_space")
        _matrix(out.write, object_matrix)
        mesh.write(out.write)
        emit(out.write, mesh, detail)
        if out.tell() > _b._MAX_REQUEST:
            raise ValueError("Displacement request exceeds the byte limit")
        if image_specs:
            text = out.getvalue().encode("ascii")
            parts = [Struct("<II").pack(len(text), len(image_specs)), text]
            for i, (w, h, pixels) in enumerate(image_specs):
                parts.extend((_packet._IMAGE.pack(w, h), _packet._pixel_bytes(pixels, i)))
            response = binary_query("displacemaps 1", b"".join(parts))
        else:
            response = query(out.getvalue())
    return _response(response, mesh, levels, top, max_faces, max_work, detail, adjust)


def _expect(condition, field):
    if not condition:
        raise RuntimeError(f"Invalid displacement result ({field})")


def _reject(payload):
    fields = payload.split()
    if len(fields) == 1 and fields[0].isascii() and fields[0].isidentifier():
        code = fields[0]
        if code in {"result_coordinate", "response_size"}:
            raise RuntimeError(f"Displacement output exceeds its limits ({code})")
        raise ValueError(f"Displacement request rejected ({code})")
    _expect(len(fields) == 4 and fields[0] in ("subdivision", "displacement"), "rejection")
    stage = fields[0]
    code, index, extra = map(_b._out_int, fields[1:])
    reasons = _REASONS if stage == "displacement" else _ENGINE_ERRORS
    _expect(0 <= code < len(reasons) and extra >= 0, "reason")
    reason = reasons[code] if code else "incomplete"
    error = ValueError(f"{stage} rejected ({reason}, index {index}, detail {extra})")
    error.diagnostic = dict(stage=stage, reason=reason, index=index, detail=extra)
    raise error


def _checks(reply, name, nv, nf, nc, detail):
    tokens = reply.read(name, 512).split()
    _expect(len(tokens) == len(_COUNTS) + 1, name)
    c = dict(zip(_COUNTS, map(_b._out_int, tokens[:-1])))
    c.update(zip(_MEASURES, _b._unpack(Struct(">6d"), tokens[-1])))
    for key in ("passed", "geometry_ok", "closed", "inside_out"):
        _expect(c[key] in (0, 1), key)
        c[key] = bool(c[key])
    for key in ("evaluated", "loose", "seam_vertices"):
        _expect(0 <= c[key] <= nv, key)
    for key in ("flipped_faces", "collapsed_faces", "closed_shells"):
        _expect(0 <= c[key] <= nf, key)
    for key in ("nonmanifold_edges", "winding_conflicts", "edges"):
        _expect(0 <= c[key] <= nc, key)
    for key in ("reversed_shells", "flat_shells"):
        _expect(0 <= c[key] <= c["closed_shells"], key)
    for key in _MEASURES[2:]:
        _expect(c[key] >= 0.0, key)
    _expect(0 <= c["seam_jumps"] <= c["seam_vertices"] and 0 <= c["coarse_edges"] <= c["edges"]
            and (detail or not c["edges"]) and c["flipped_faces"] + c["collapsed_faces"] <= nf, name)
    _expect(-1 <= c["flipped_face"] < nf and (c["flipped_face"] >= 0) == bool(c["flipped_faces"])
            and -1 <= c["seam_vertex"] < nv and (c["seam_vertex"] >= 0) == (c["worst_seam"] > 0), name)
    a, b = c.pop("edge_a"), c.pop("edge_b")
    _expect((0 <= a < nv and 0 <= b < nv and a != b) if c["worst_detail"] else a == b == -1, "edge")
    c["coarse_edge"] = (a, b) if a >= 0 else None
    c["detail_checked"] = bool(c["edges"])
    geometry = not any(c[k] for k in ("flipped_faces", "collapsed_faces", "winding_conflicts",
                                       "nonmanifold_edges", "reversed_shells", "flat_shells"))
    _expect(c["inside_out"] == bool(c["reversed_shells"]) and geometry == c["geometry_ok"]
            and c["passed"] == (geometry and not c["seam_jumps"] and not c["coarse_edges"]), "checks")
    return c


def _rows(reply, tag, count, codec):
    values = []
    while len(values) < count:
        n = min(128, count - len(values))
        data = _b._hex(reply.read(tag, 6200), n * codec.size)
        values.extend(codec.iter_unpack(data))
    _expect(all(math.isfinite(v) and abs(v) <= _b._MAX_COORD for row in values for v in row), tag)
    return values


def _response(response, mesh, levels, top, max_faces, max_work, detail, adjust):
    reply = _b._Reply(response)
    if response.startswith("rejected "):
        _expect(len(response) <= 256 and "\n" not in response, "rejection")
        _reject(response[9:])
    parts = reply.read("displacement").split()
    _expect(len(parts) == 13 and parts[0] == "1", "header")
    stop, level, steps, nv, nf, nc, sets, attempts, evaluations, work, changed = map(_b._out_int, parts[1:-1])
    factor, = _b._unpack(_REAL, parts[-1])
    _expect(0 <= stop < len(_STOPS) and levels <= level <= top and steps == level - levels + 1
            and 3 <= nv <= 262144 and 1 <= nf <= max_faces and 3 * nf <= nc <= 32 * nf
            and sets == len(mesh.uvs) and 0 <= changed <= nv and 0 <= evaluations <= work <= max_work
            and 1 <= attempts <= (11 if adjust else 1) and 0 < factor <= 1
            and (factor == 1.0 or attempts > 1), "bounds")
    if level:
        _expect(nc == 4 * nf and sets <= 1, "subdivision")
    else:
        _expect((nv, nf, nc) == (len(mesh.positions), len(mesh.faces), mesh.corners), "topology")
    before = _checks(reply, "before", nv, nf, nc, detail)
    checks = _checks(reply, "checks", nv, nf, nc, detail)
    _expect((before == checks) if factor == 1.0 else (not before["geometry_ok"] and checks["geometry_ok"]),
            "adjustment")
    history = []
    for i in range(steps):
        fields = reply.read("level").split()
        _expect(len(fields) == 7, "level")
        at, vertices, faces, coarse, flipped, jumps = map(_b._out_int, fields[:-1])
        worst, = _b._unpack(_REAL, fields[-1])
        _expect(at == levels + i and 3 <= vertices <= 262144 and 1 <= faces <= max_faces and worst >= 0
                and 0 <= coarse <= (4 * faces if at else mesh.corners)
                and 0 <= flipped <= faces and 0 <= jumps <= vertices, "step")
        history.append(dict(levels=at, vertices=vertices, faces=faces, coarse_edges=coarse,
                            flipped_faces=flipped, seam_jumps=jumps, worst_detail=worst))
    _expect((vertices, faces, coarse, flipped, jumps, worst) ==
            (nv, nf, before["coarse_edges"], before["flipped_faces"], before["seam_jumps"],
             before["worst_detail"]), "last step")
    positions = _rows(reply, "p", nv, _XYZ)
    if level:
        parents, faces, uvs = [], [], []
        for _ in range(nf):
            fields = reply.read("q").split()
            _expect(len(fields) == 5, "quad")
            parent, *face = map(_b._out_int, fields)
            _expect(0 <= parent < len(mesh.faces) and min(face) >= 0 and max(face) < nv and len(set(face)) == 4,
                    "face source")
            parents.append(parent)
            faces.append(tuple(face))
        if sets:
            uvs.append(_rows(reply, "uv", nc, _UV))
    else:
        parents = list(range(nf))
        faces = [tuple(f) for f in mesh.faces]
        uvs = [[tuple(uv) for uv in layer] for layer in mesh.uvs]
    reply.end()
    return dict(positions=positions, faces=faces, uvs=uvs, face_source=parents, changed=changed,
                checks=checks, before=before, levels=level, steps=history, stop=_STOPS[stop], factor=factor,
                attempts=attempts, evaluations=evaluations, work=work)


def displace_modifier(mesh, *, direction="normal", space="local", coords="local", strength=1.0,
                      midlevel=0.5, texture=None, texture_matrix=None, weights=None, invert=False,
                      custom_normals=None, **options):
    """Return new positions and checks for a Displace modifier. The input is never changed.

    Direction accepts x, y, z, normal, custom_normal or rgb_to_xyz. Texture kinds are
    blend, wood, nodes and samples. Supply a list of weights to restrict displacement.
    adjust=True permits a measured strength reduction if geometry fails the checks.
    """
    def emit(write, geo, detail):
        _modifier(write, geo, detail, direction=direction, space=space, coords=coords,
                  strength=strength, midlevel=midlevel, texture=texture, texture_matrix=texture_matrix,
                  weights=weights, invert=invert, custom_normals=custom_normals)
    return _evaluate(mesh, emit, material=False, image_specs=(), **options)


def displace_material(mesh, materials, face_material=None, *, images=None, levels=0, max_levels=None, **options):
    """Sample height or vector specifications by face and inspect the displaced mesh.

    A node link is {"link": (node_index, output_index)}. A scalar height defaults to
    object space and a vector to tangent space. Set max_levels above levels to refine
    edges whose sampled deviation exceeds detail_tolerance. All distances are local.
    Use {"image": 0} for a UV image from images, with optional channel, interpolation
    and extension. Pixels are linear RGBA in row order, starting at the bottom left.
    """
    specs = _packet._image_specs(images)
    def emit(write, geo, detail):
        _materials(write, geo, materials, face_material, len(specs))
    return _evaluate(mesh, emit, material=True, image_specs=specs, levels=levels, max_levels=max_levels, **options)
