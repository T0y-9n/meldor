# SPDX-License-Identifier: GPL-3.0-or-later
"""Evaluate a material on local surface samples without creating scene data."""

from io import StringIO

from . import baking
from .dispatch import query
from .mesh_material import (_MAX_NODES, _error, _real, _require, _shader_rejection,
                            _vector, _write_graph)

_FIELDS = (
    ("base_color", 3), ("alpha", 1), ("metallic", 1), ("roughness", 1), ("ior", 1),
    ("normal", 3), ("emission", 3), ("diffuse_roughness", 1), ("subsurface_weight", 1),
    ("subsurface_radius", 3), ("subsurface_scale", 1), ("subsurface_ior", 1),
    ("subsurface_anisotropy", 1), ("specular_ior_level", 1), ("specular_tint", 3),
    ("anisotropic", 1), ("anisotropic_rotation", 1), ("transmission", 1),
    ("dispersion_scale", 1), ("dispersion_abbe", 1), ("coat_weight", 1),
    ("coat_roughness", 1), ("coat_ior", 1), ("coat_tint", 3), ("coat_normal", 3),
    ("sheen_weight", 1), ("sheen_roughness", 1), ("sheen_tint", 3),
    ("thin_film_thickness", 1), ("thin_film_ior", 1),
)
_SAMPLE_FIELDS = {"position", "normal", "geo_normal", "generated", "uv", "footprint",
                  "d_generated", "d_uv", "incoming", "backfacing"}
_ZERO = (0.0, 0.0, 0.0)


def _write_sample(write, point):
    if type(point) is not dict or point.keys() - _SAMPLE_FIELDS:
        raise ValueError("A sample must contain only supported fields")
    normal = point.get("normal", (0.0, 0.0, 1.0))
    for name, default in (("position", _ZERO), ("normal", normal),
                          ("geo_normal", normal), ("generated", _ZERO)):
        value = point.get(name, default)
        row = _vector(value, name, 3)
        if name in {"normal", "geo_normal"} and not any(value):
            raise ValueError(f"{name} cannot be zero")
        baking._write_fields(write, row)
    uv = baking._seq(point.get("uv", _ZERO), "uv", 2, 3)
    baking._write_fields(write, _vector(tuple(uv) + (0.0,) * (3 - len(uv)), "uv", 3))
    baking._write_fields(write, (baking._real(point.get("footprint", 0.0), "footprint", 0.0),))
    for name, size in (("d_generated", 3), ("d_uv", 2)):
        rows = baking._seq(point.get(name, (_ZERO,) * size), name, size, size)
        for row in rows:
            baking._write_fields(write, _vector(row, name, 3))
    incoming = point.get("incoming", normal)
    baking._write_fields(write, _vector(incoming, "incoming", 3))
    if not any(incoming):
        raise ValueError("incoming cannot be zero")
    baking._write_fields(write, (baking._flag(point.get("backfacing", False), "backfacing"),))


def sample_material(graph, points):
    """Read the shader at 1 to 4096 local points. Each point is a dictionary.

    Use two or three UV coordinates. The default view follows the normal.
    Results include linear emission before packing and optical parameters.
    """
    graph = baking._seq(graph, "graph", 1, _MAX_NODES)
    points = baking._seq(points, "points", 1, 4096)
    with StringIO() as out:
        out.write("materialnodes 1 eval")
        _write_graph(out.write, graph, 0, extended=True)
        baking._write_fields(out.write, (len(points),))
        for point in points:
            _write_sample(out.write, point)
        command = out.getvalue()
    try:
        result = query(command)
    except (ValueError, RuntimeError) as exc:
        raise _error("Material sampling failed.", "材質を評価できませんでした。",
                     stage="transport", reason=str(exc)) from exc
    _require(type(result) is str and len(result) <= 128 + len(points) * 820 and result.isascii(),
             "sample size")
    if result.startswith("rejected "):
        _shader_rejection(result.split(" "))
    lines = result.split("\n")
    _require(len(lines) == 1 + len(points) and lines[0] == f"ok eval {len(points)}", "sample count")
    samples = []
    count = sum(n for _, n in _FIELDS)
    for index, line in enumerate(lines[1:]):
        fields = line.split(" ")
        _require(len(fields) == count + 2 and fields[:2] == ["sample", str(index)], "sample order")
        surface = {}
        at = 2
        for key, n in _FIELDS:
            values = tuple(_real(word, -float("inf"), key) for word in fields[at:at+n])
            surface[key] = values[0] if n == 1 else values
            at += n
        samples.append(surface)
    return samples
