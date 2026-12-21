# SPDX-License-Identifier: GPL-3.0-or-later
"""Build only absent shapes. Keep material and UV variants out of the mesh kernel."""

from dataclasses import dataclass
import math
from .dispatch import run as run_native

from .features import tube_caps
from .fit import digest
from .modeler import encode_value, number, read_mesh, require


def span(mesh):
    z = [p[2] for p in mesh["v"]]
    return max(z) - min(z)


def body(mesh):
    data = [len(mesh["v"]), len(mesh["f"])]
    for vertex in mesh["v"]:
        data.extend(vertex)
    for face in mesh["f"]:
        data.extend((len(face), *face))
    return data


def resize(mesh, how):
    if how[0] != "ports":
        return list(how)
    caps = tube_caps(mesh)
    indices = [
        next(i for i, f in enumerate(mesh["f"]) if sorted(f) == caps[end])
        for end in ("in", "out")
    ]
    return ["ports", *indices, *how[1:]]


@dataclass(frozen=True)
class Shape:
    base: str
    operation: tuple = ()

    def commands(self, label, mesh):
        if self.operation[0] in ("mesh", "hull"):
            args = [self.operation[0], label, mesh["material"], *self.operation[1:]]
        else:
            args = [
                "reshape",
                label,
                mesh["material"],
                *resize(mesh, self.operation),
                *body(mesh),
            ]
        return (
            " ".join(map(encode_value, args)) + f"\nplace {label} {label} 0 0 0 0 0\n"
        )


def shape_for(tag, recipe, params):
    if "in" in params or "out" in params:
        return Shape(tag, ("ports", params.get("in", 0.0), params.get("out", 0.0)))
    if not {"diameter_m", "height_m"}.intersection(params):
        return Shape(tag)
    if recipe and recipe[2] == "cylinder":
        _, _, kind, r, h, hole, bevel, n = recipe
        r = params.get("diameter_m", 2 * r) / 2
        h = params.get("height_m", h)
        require(
            r > hole + 2 * bevel and h > 2 * bevel,
            "diameter or height cuts through the bore or bevel",
        )
        return Shape(tag, ("mesh", kind, r, h, hole, bevel, n))
    if "diameter_m" in params:
        require("height_m" not in params, "a sphere has only one diameter")
        if recipe and recipe[2] == "sphere":
            return Shape(tag, ("mesh", "sphere", params["diameter_m"] / 2, recipe[-1]))
        return Shape(tag, ("diameter", params["diameter_m"]))
    return Shape(tag, ("height", params["height_m"]))


def normalize(tag, recipe, mesh, values, materials, station):
    """Canonical settings relative to one immutable prototype, never its last edit."""
    defaults = {"material": mesh["material"], "uv_offset": [0.0, 0.0]}
    if recipe and recipe[2] == "cylinder":
        defaults.update(diameter_m=2 * recipe[3], height_m=recipe[4])
    elif recipe and recipe[2] == "sphere":
        defaults["diameter_m"] = 2 * recipe[3]
    elif station and tag in {"Radar", "Beacon"}:
        defaults["diameter_m"] = 2 * math.hypot(*mesh["v"][0])
    elif (recipe and recipe[2] in ("box", "extrude", "shell")) or (
        station
        and (tag in {"Mast", "Crown", "RadarBase", "Tie"} or tag.endswith("_Strip"))
    ):
        defaults["height_m"] = span(mesh)
    if station and tag.endswith("_Post"):
        defaults["socket_z_m"] = 0.0
    require(
        isinstance(values, dict) and values.keys() <= defaults.keys(),
        f"unsupported edit on {tag}",
    )
    out = {}
    for key, value in values.items():
        if key == "uv_offset":
            require(
                isinstance(value, list) and len(value) == 2,
                "UV offset needs two coordinates",
            )
            value = [float(number(x)) for x in value]
        elif key == "material":
            require(isinstance(value, str) and value in materials, "unknown material")
        else:
            value = float(number(value))
            if key != "socket_z_m":
                require(value > 0, "nonpositive dimension")
        if value != defaults[key]:
            out[key] = value
    return out


def label(shape, params):
    look = {k: params[k] for k in ("material", "uv_offset") if k in params}
    if not shape.operation and not look:
        return shape.base
    return "Edit." + digest([shape.base, shape.operation, look])[:32]


def generate_missing(ref, shapes, kernel):
    """One batch. The response itself is the accounting record for geometry work."""
    if not shapes:
        return {}
    names = {f"Shape.{j}": s for j, s in enumerate(shapes)}
    meshes = ref["meshes"]
    data = "".join(s.commands(name, meshes[s.base]) for name, s in names.items())
    result = run_native(
        kernel,
        input=data,
        capture_output=True,
        timeout=180,
        encoding="utf-8",
        errors="replace",
    )
    require(result.returncode == 0, result.stderr[-1200:] or "local kernel failed")
    emitted = read_mesh(result.stdout, ref["materials"])["meshes"]
    require(emitted.keys() == names.keys(), "incomplete local mesh batch")
    built = {}
    for name, m in emitted.items():
        shape = names[name]
        if shape.operation[0] not in ("mesh", "hull"):
            src = meshes[shape.base]
            require(
                m["f"] == src["f"] and len(m["v"]) == len(src["v"]),
                "reshape changed topology",
            )
            m["smooth"] = src["smooth"]
        built[shape] = m
    return built


def variant(mesh, params, tag):
    if not any(k in params for k in ("material", "uv_offset")):
        return mesh
    out = dict(mesh, material=params.get("material", mesh["material"]), base_mesh=tag)
    if "uv_offset" in params:
        out["uv_offset"] = params["uv_offset"]
    if "material" in params:
        out["material_override"] = True
    return out
