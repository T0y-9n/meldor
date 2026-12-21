# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure separation on the final boundary and keep the two witness faces."""

import math

from .passages import edge_triangle2


def compare(kernel, a, b, query):
    from .fitting import query as run_query
    from .modeler import encode_value, require
    from .variants import body

    require(query in {"distance", "deviation"}, "invalid surface query")
    lines = [" ".join(map(encode_value, ["body", *body(m)])) for m in (a, b)]
    (row,) = run_query(kernel, [*lines, query + " 0 1"])
    tag, *values = row
    require(tag == query, "unexpected surface response")
    if query == "distance":
        d, i, j = values
        i, j = int(i), int(j)
        require(0 <= i < len(a["f"]) and 0 <= j < len(b["f"]), "missing witness")
        require(0 <= float(d) < math.inf, "invalid clearance")
        return float(d), i, j
    distances = list(map(float, values))
    require(
        len(distances) == 2 and all(0 <= x < math.inf for x in distances),
        "invalid sampled distances",
    )
    return distances


def verify_wall(mesh, layers):
    """An independent measurement for Blender readback, without invoking the kernel."""
    points, faces = mesh["v"], mesh["f"]
    best = math.inf
    witness = None
    for source, target in (layers, layers[::-1]):
        triangles = []
        for k in target:
            xyz = [points[i] for i in faces[k]]
            axes = tuple(zip(*xyz))
            triangles.append((tuple(map(min, axes)), tuple(map(max, axes)), k, xyz))
        seen = set()
        for j in source:
            f = faces[j]
            for a, b in zip(f, f[1:] + f[:1]):
                edge = (min(a, b), max(a, b))
                if edge in seen:
                    continue
                seen.add(edge)
                p, q = points[a], points[b]
                lo, hi = tuple(map(min, zip(p, q))), tuple(map(max, zip(p, q)))
                for mn, mx, k, xyz in triangles:
                    if (
                        mn[0] > hi[0] + best
                        or mx[0] < lo[0] - best
                        or mn[1] > hi[1] + best
                        or mx[1] < lo[1] - best
                        or mn[2] > hi[2] + best
                        or mx[2] < lo[2] - best
                    ):
                        continue
                    d = math.sqrt(edge_triangle2(p, q, *xyz))
                    if d < best:
                        best = d
                        witness = (j, k) if source is layers[0] else (k, j)
    if witness is None:
        raise ValueError("no wall measurement")
    return best, *witness


def measure_wall(mesh, target, labels, caps, inner, outer, kernel):
    """Cut only the rim annuli from the adjacency graph, then measure both skins."""
    inside, outside = [], []
    result = {"minimum_m": target, "valid": False}
    if None in inner | outer or len(inner) != 1 or len(outer) != 1 or inner & outer:
        return {**result, "reason": "missing or joined skins"}
    for i, face in enumerate(mesh["f"]):
        if i in caps:
            continue
        label = labels.get(face[0])
        if label not in inner | outer:
            return {**result, "reason": "unclassified surface"}
        (inside if label in inner else outside).append(i)
    if min(len(inside), len(outside)) < 4:
        return {**result, "reason": "incomplete wall"}
    if kernel:
        a, b = [
            {"v": mesh["v"], "f": [mesh["f"][i] for i in layer]}
            for layer in (inside, outside)
        ]
        distance, i, j = compare(kernel, a, b, "distance")
        i, j = inside[i], outside[j]
    else:
        distance, i, j = verify_wall(mesh, (inside, outside))
    return {
        **result,
        "measured_m": distance,
        "inner_face": i,
        "outer_face": j,
        "valid": distance > 0 and distance + 1e-6 >= target,
    }
