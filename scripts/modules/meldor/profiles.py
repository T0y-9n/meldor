# SPDX-License-Identifier: GPL-3.0-or-later
"""Check section topology and bound the size of a cage before tessellation."""

import math


def need(ok, message):
    if not ok:
        raise ValueError(message)


def count(n, low=3, high=512):
    need(type(n) is int and low <= n <= high, "invalid section count")
    return n


def sections(args, stride, minimum=2):
    need(
        len(args) % stride == 0 and minimum <= len(args) // stride <= 512,
        "invalid section list",
    )
    return [args[i : i + stride] for i in range(0, len(args), stride)]


def turn(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def crosses(a, b, c, d):
    for i in (0, 1):
        if max(a[i], b[i]) < min(c[i], d[i]) or max(c[i], d[i]) < min(a[i], b[i]):
            return False
    return turn(a, b, c) * turn(a, b, d) <= 0 and turn(c, d, a) * turn(c, d, b) <= 0


def meridian(args):
    n = count(args[0])
    loop = count(args[1], 0, 1)
    points = sections(args[2:], 2, 3 if loop else 2)
    for i, (r, _) in enumerate(points):
        need(
            r > 0 or (r == 0 and not loop and i in (0, len(points) - 1)),
            "axis vertices must be endpoints",
        )
    size = len(points) * n
    if not loop:
        if points[0][0]:
            points.insert(0, [0, points[0][1]])
        if points[-1][0]:
            points.append([0, points[-1][1]])
    edges = list(zip(points, points[1:] + points[:1]))
    need(
        sum(a[0] * b[1] - a[1] * b[0] for a, b in edges) > 0,
        "counterclockwise section required",
    )
    for i, (a, b) in enumerate(edges):
        c = points[i - 1]
        need(
            math.dist(a, b) > 1e-10
            and (turn(c, a, b) != 0 or dot(delta(a, c), delta(b, a)) > 0),
            "zero length or folded edge",
        )
        for j in range(i + 2, len(edges)):
            if i or j != len(edges) - 1:
                need(not crosses(a, b, *edges[j]), "self-crossing section")
    return size


def delta(a, b):
    return [x - y for x, y in zip(a, b)]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def unit(v):
    d = math.hypot(*v)
    need(d > 1e-10, "zero tangent")
    return [x / d for x in v]


def path_size(kind, args):
    n = count(args[0])
    wall = args[1]
    need(wall >= 0, "negative wall")
    if kind == "loft":
        frames = sections(args[2:], 8)
        need(all(min(f[6:]) > wall for f in frames), "wall closes a section")
        path = [f[:3] for f in frames]
        directions = [unit(f[3:6]) for f in frames]
    else:
        need(args[2] > wall, "wall closes sweep")
        path = sections(args[3:], 3)
        directions = [
            unit(delta(path[min(i + 1, len(path) - 1)], path[max(i - 1, 0)]))
            for i in range(len(path))
        ]
    for i, (a, b) in enumerate(zip(path, path[1:])):
        t = unit(delta(b, a))
        p, q = directions[i : i + 2]
        need(
            dot(p, q) > -1 + 1e-8 and min(dot(p, t), dot(q, t)) > 0,
            "section faces away from path",
        )
    return n * len(path) * (2 if wall else 1)


def check_shape(kind, args, boolean=False):
    """Return a conservative cage size. The boolean cutter must be convex."""
    size = len(args)
    if kind == "box" and size == 4:
        w, d, h, bevel = args
        need(0 <= 2 * bevel < min(w, d, h), "invalid box")
        return 24 if bevel else 8
    if kind == "cylinder" and size == 5:
        radius, h, bore, bevel, n = args
        need(
            bore == 0 and 0 <= 2 * bevel < min(radius, h),
            "cut bores in a separate step",
        )
        return count(n) * (4 if bevel else 2)
    if kind == "sphere" and size == 2:
        r, n = args
        need(r > 0, "positive sphere radius required")
        return count(n, 6, 96 if boolean else 512) * (n // 2)
    if kind == "frustum" and size == 4:
        a, b, h, n = args
        need(min(a, b) >= 0 and max(a, b) > 0 and h > 0, "invalid frustum")
        return 2 * count(n)
    if kind == "rim_cylinder" and size == 4:
        r, h, bevel, n = args
        need(0 < bevel < min(h / 2, r * math.cos(math.pi / count(n))), "invalid rim")
        return 4 * n
    if kind == "rim_box" and size == 6:
        w, d, h, bevel, n, mask = args
        count(mask, 1, 4)
        need(
            0 < 2 * bevel < min(w, d)
            and h > bevel * (0 if mask == 4 else 2 if mask == 3 else 1),
            "invalid box rim",
        )
        return 8 * (1 + count(n, 1, 64))
    if boolean:
        raise ValueError(f"invalid convex operand {kind}")
    if kind == "revolve" and size >= 6:
        return meridian(args)
    if kind == "rect_loft":
        rings = sections(args, 3)
        need(all(min(w, d) > 0 for _, w, d in rings), "empty rectangle")
        need(
            rings[0][0] < rings[1][0] and rings[-2][0] < rings[-1][0],
            "end rectangles need a nonzero height",
        )
        for i, (a, b) in enumerate(zip(rings, rings[1:])):
            if a[0] == b[0] and i:
                need(rings[i - 1][0] < a[0], "repeated shoulder")
            need(
                a[0] < b[0] or (a[0] == b[0] and (a[1] - b[1]) * (a[2] - b[2]) > 0),
                "overlapping rectangles",
            )
        return 4 * len(rings)
    if kind in ("loft", "sweep") and size >= 3:
        return path_size(kind, args)
    if kind == "tray" and size == 6:
        w, d, h, wall, b, n = args
        need(0 < wall < min(w / 2, d / 2, h) and 0 <= 2 * b < min(w, d), "invalid tray")
        return 16 * (1 + count(n, 1, 64))
    if kind == "arc" and size == 7:
        rx, rz, start, stop, r, steps, n = args
        need(0 < stop - start < 360 and 0 < r < min(rx, rz), "invalid arc")
        return (count(steps, 2) + 1) * count(n)
    if kind == "torus" and size == 4:
        major, minor, n, sides = args
        need(0 < minor < major, "invalid torus")
        return count(n) * count(sides)
    raise ValueError(f"invalid profile {kind}")
