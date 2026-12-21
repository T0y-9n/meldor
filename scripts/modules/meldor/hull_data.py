# SPDX-License-Identifier: GPL-3.0-or-later
"""Read loft attributes and measure fixed stations against the design."""

import math


ERRORS = (
    "no error",
    "settings",
    "section count",
    "point count",
    "non-finite value",
    "coordinate range",
    "station order",
    "section frame",
    "duplicate point",
    "zero area",
    "profile self-intersection",
    "index or seam",
    "open and closed profiles",
    "centreline",
    "incompatible anchors",
    "fold",
    "skin self-intersection",
    "output size",
    "degenerate face",
    "end cap",
)


def read_hull(mesh, op, args):
    if op == "hull_error":
        name, section, code, item, a, b = args
        where = f"{name}/{section}"
        detail = f" at item {int(item) - 1}" if int(item) else ""
        if int(a) and int(b):
            detail += f" at faces {int(a) - 1}, {int(b) - 1}"
        raise ValueError(f"{where}: {ERRORS[int(code)]}{detail}")
    if op == "ring":
        key, size, deviation = args
        size = int(size)
        deviation = float(deviation)
        rings = mesh.setdefault("rings", {})
        if key in rings or not 3 <= size <= 4096 or not 0 <= deviation < math.inf:
            raise ValueError("invalid hull section")
        rings[key] = {"start": len(mesh["v"]), "count": size, "deviation_m": deviation}
        mesh.setdefault("source_points", [])
    elif op == "hv":
        x, y, z, point, side = args
        point = int(point)
        p = [float(x), float(y), float(z)]
        if not all(map(math.isfinite, p)) or point < 0 or side not in ("1", "-1"):
            raise ValueError("invalid hull vertex")
        mesh["v"].append(p)
        mesh["source_points"].append(point * int(side))
    elif op == "uv":
        values = list(map(float, args))
        if (
            not mesh["f"]
            or len(values) != len(mesh["f"][-1]) * 2
            or not all(math.isfinite(x) for x in values)
        ):
            raise ValueError("invalid hull UVs")
        mesh.setdefault("uv", []).extend(
            [u, v] for u, v in zip(values[::2], values[1::2])
        )


def measure_hull(mesh, hull):
    """Check the actual output, including resampled and reflected rings."""
    sections = hull["sections"]
    name = hull["name"]
    rings = mesh.get("rings", {})
    if list(rings) != [s["id"] for s in sections]:
        raise ValueError(f"{name}: missing or reordered sections")
    if len(mesh.get("uv", [])) != sum(map(len, mesh["f"])):
        raise ValueError(f"{name}: incomplete hull UVs")
    if len(mesh.get("source_points", [])) != len(mesh["v"]):
        raise ValueError(f"{name}: missing point indices")
    report = {}
    start = 0
    for s in sections:
        key = s["id"]
        ring = rings[key]
        end = start + ring["count"]
        points = mesh["v"][start:end]
        if (
            ring["start"] != start
            or end > len(mesh["v"])
            or any(p[0] != s["x"] for p in points)
        ):
            raise ValueError(f"{name}/{key}: displaced section")
        width = s.get("width", 1)
        if hull.get("mirror"):
            yz = {(y, z) for _, y, z in points}
            if any((-y, z) not in yz for y, z in yz):
                raise ValueError(f"{name}/{key}: asymmetrical hull")
        if s.get("fixed"):
            original = {(y * width, z) for y, z in s["points"]}
            actual = {(y, z) for _, y, z in points}
            if ring["deviation_m"] or not original <= actual:
                raise ValueError(f"{name}/{key}: fixed section moved")
        ys = [p[1] for p in points]
        report[key] = {
            "x_m": s["x"],
            "width_m": max(ys) - min(ys),
            "fixed": s.get("fixed", False),
            "deviation_m": ring["deviation_m"],
        }
        start = end
    if start != len(mesh["v"]):
        raise ValueError(f"{name}: unassigned vertices")
    return report


def saved_uv_error(source, corners):
    """Match UV sets at each vertex even when a GLB splits a texture seam."""
    from collections import defaultdict
    from struct import Struct

    floats = Struct("<3f")
    expected = defaultdict(set)
    actual = defaultdict(set)
    offset = source.get("uv_offset", [0, 0])
    ids = (idx for face in source["f"] for idx in face)
    for idx, (u, v) in zip(ids, source["uv"], strict=True):
        position = floats.unpack(floats.pack(*source["v"][idx]))
        expected[position].add((u + offset[0], v + offset[1]))
    for position, uv in corners:
        actual[tuple(position)].add(tuple(uv))
    if actual.keys() != expected.keys():
        raise ValueError("hull vertices changed in export")
    # Count both directions so a missing seam or an extra island cannot pass.
    error = 0.0
    for p, want in expected.items():
        for left, right in ((want, actual[p]), (actual[p], want)):
            for uv in left:
                error = max(error, min(math.dist(uv, other) for other in right))
    if not error <= 1e-6:
        raise ValueError(f"hull UVs changed in export by {error:.8g}")
    return error
