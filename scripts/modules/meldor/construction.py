# SPDX-License-Identifier: GPL-3.0-or-later
"""Parametric tools for through fittings and open trays. All lengths are metres."""

import math
from copy import deepcopy
from .modeler import number, require

METAL = [0.22, 0.31, 0.36, 0.73, 0.33, 0]
SEAT = [0.31, 0.44, 0.47, 0.55, 0.36, 0]
ORIGIN = [0, 0, 0]
UP = [0, 0, 1]
DOWN = [0, 0, -1]
RIGHT = [1, 0, 0]

METHODS = {
    "shaft": ("revolve", "drill"),
    "bend": ("sweep", "loft"),
    "reducer": ("loft", "revolve"),
    "box": ("tray", "pocket"),
}
SIZES = {
    "shaft": {"diameter", "length", "shoulder", "land", "bore"},
    "bend": {"bend_radius", "lead", "bore", "wall"},
    "reducer": {"length", "land", "inlet", "outlet", "wall"},
    "box": {"width", "depth", "height", "wall"},
}


def check_recipe(spec):
    require(
        set(spec)
        == {
            "format",
            "part",
            "vary",
            "sections",
            "minimum_wall_m",
            "clearance_m",
            "dimensions_m",
        }
        and spec["format"] == "Polaris.Construction/1",
        "invalid construction parameters",
    )
    tag = spec["part"]
    dims = spec["dimensions_m"]
    require(
        tag in SIZES and set(dims) == SIZES[tag] and spec["vary"] in dims,
        "unexpected dimensions",
    )
    require(
        all(
            number(v) > 0
            for v in [*dims.values(), spec["minimum_wall_m"], spec["clearance_m"]]
        ),
        "positive lengths required",
    )
    n = spec["sections"]
    require(
        type(n) is int and 12 <= n <= 128 and n % 4 == 0,
        "use a multiple of four around the pipe",
    )
    return tag


def resize(spec, factor):
    check_recipe(spec)
    require(number(factor) > 0, "invalid scale")
    out = deepcopy(spec)
    out["dimensions_m"][out["vary"]] *= factor
    return out


def step(key, kind, values, at=ORIGIN, turn=ORIGIN, op="base"):
    return [op, key, kind, *at, *turn, *values]


def flat(rows):
    return [v for row in rows for v in row]


def turned(key, profile, n, at=ORIGIN, angles=ORIGIN):
    return step(key, "revolve", [n, 1, *flat(profile)], at, angles)


def cylinder(key, r, z0, z1, n, op):
    return step(key, "cylinder", [r, z1 - z0, 0, 0, n], [0, 0, (z1 + z0) / 2], op=op)


def shaft(d, n, method):
    r, h, land, bore = d["diameter"] / 2, d["length"], d["land"], d["bore"]
    outer = r + d["shoulder"]
    require(h > 2 * land and r > bore, "shaft shoulders or bore overlap")
    if method == "revolve":
        steps = [
            turned(
                "shaft",
                [
                    (outer, 0),
                    (outer, land),
                    (r, land),
                    (r, h - land),
                    (outer, h - land),
                    (outer, h),
                    (bore, h),
                    (bore, 0),
                ],
                n,
            )
        ]
    else:
        steps = [
            cylinder("barrel", r, 0, h, n, "base"),
            cylinder("lower", outer, 0, land, n, "union"),
            cylinder("upper", outer, h - land, h, n, "union"),
            cylinder("bore", bore, -land, h + land, n, "difference"),
        ]
    return steps, [(ORIGIN, DOWN, bore, outer), ([0, 0, h], UP, bore, outer)], []


def bend(d, n, method):
    r, lead, bore, t = d["bend_radius"], d["lead"], d["bore"], d["wall"]
    outer = bore + t
    require(r > outer, "bend radius folds the inner wall")
    path = [ORIGIN]
    tangent = [UP]
    for j in range(9):
        theta = j * math.pi / 16
        path.append([r * (1 - math.cos(theta)), 0, lead + r * math.sin(theta)])
        tangent.append([math.sin(theta), 0, math.cos(theta)])
    path.append([r + lead, 0, lead + r])
    tangent.append(RIGHT)
    if method == "sweep":
        s = step("bend", "sweep", [n, t, outer, *flat(path)])
    else:
        frames = [[*p, *u, outer, outer] for p, u in zip(path, tangent)]
        s = step("bend", "loft", [n, t, *flat(frames)])
    return (
        [s],
        [(ORIGIN, DOWN, bore, outer), (path[-1], RIGHT, bore, outer)],
        path[1:-1],
    )


def reducer(d, n, method):
    h, land, t = d["length"], d["land"], d["wall"]
    a, b = d["inlet"], d["outlet"]
    require(h > 2 * land and a > b, "invalid reducer seats")
    rings = [(a, 0), (a, land), (b, h - land), (b, h)]
    if method == "loft":
        frames = [[0, 0, z, 0, 0, 1, r + t, r + t] for r, z in rings]
        s = step("transition", "loft", [n, t, *flat(frames)])
    else:
        s = turned("transition", [(r + t, z) for r, z in rings] + rings[::-1], n)
    return [s], [(ORIGIN, DOWN, a, a + t), ([0, 0, h], UP, b, b + t)], []


def box(d, n, method):
    w, y, h, t = d["width"], d["depth"], d["height"], d["wall"]
    require(min(w / 2, y / 2, h) > t, "box has no cavity")
    if method == "tray":
        steps = [step("tray", "tray", [w, y, h, t, 0, 1], [0, 0, h / 2])]
    else:
        steps = [
            step("stock", "box", [w, y, h, 0], [0, 0, h / 2]),
            step(
                "cavity",
                "box",
                [w - 2 * t, y - 2 * t, h, 0],
                [0, 0, h / 2 + t],
                op="difference",
            ),
        ]
    return steps, [], []


def construct(spec, method):
    tag = check_recipe(spec)
    require(method in METHODS[tag], "unknown construction method")
    d, n = spec["dimensions_m"], spec["sections"]
    steps, ports, via = {"shaft": shaft, "bend": bend, "reducer": reducer, "box": box}[
        tag
    ](d, n, method)
    wall = {"minimum_m": spec["minimum_wall_m"]}
    intent = {"wall": wall}
    solid = {"name": "body", "material": "metal", "steps": steps, "intent": intent}
    design = {
        "format": "Polaris.Model/1",
        "materials": {"metal": METAL, "seat": SEAT},
        "solids": [solid],
        "layout": [["place", "part", "body", 0, 0, 0, 0, 0]],
        "joints": [],
    }
    fixtures = {}

    def seat(key, steps, axis):
        design["solids"].append({"name": key, "material": "seat", "steps": steps})
        design["layout"].append(["place", key, key, 0, 0, 0, 0, 0])
        design["joints"].append(["part", key, "seat"])
        fixtures[key] = axis

    if ports:
        intent["ports"] = []
        for key, (p, axis, inner, outer) in zip(("inlet", "outlet"), ports):
            # Rim bound compares the circumscribed bore with the inscribed
            # outer polygon. The full skin test below checks the actual wall.
            limit = outer * math.cos(math.pi / n) - inner
            require(limit > 0, "no conservative rim clearance")
            intent["ports"].append(
                {
                    "id": key,
                    "at": p,
                    "normal": axis,
                    "radius": inner,
                    "min_wall": min(wall["minimum_m"], limit),
                }
            )
            start, end = (-0.06, 0) if axis == DOWN else (0, 0.06)
            angles = [0, 90, 0] if axis == RIGHT else ORIGIN
            flange = turned(
                "gauge",
                [(outer, start), (outer, end), (inner, end), (inner, start)],
                n,
                p,
                angles,
            )
            seat(key, [flange], axis)
        intent["routes"] = [
            {"from": "inlet", "to": "outlet", "via": via, "radius": spec["clearance_m"]}
        ]
    else:
        w, y, h, t = d["width"], d["depth"], d["height"], d["wall"]
        wall["mouth"] = {
            "at": [0, 0, h],
            "normal": UP,
            "probe": {"end": [0, 0, (h + t) / 2], "radius": spec["clearance_m"]},
        }
        frame = [
            step("stock", "box", [w, y, 0.06, 0], [0, 0, h + 0.03]),
            step(
                "window",
                "box",
                [w - 2 * t, y - 2 * t, 0.10, 0],
                [0, 0, h + 0.03],
                op="difference",
            ),
        ]
        seat("frame", frame, UP)
    return deepcopy(design), deepcopy(fixtures)
