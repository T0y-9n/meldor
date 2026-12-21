# SPDX-License-Identifier: GPL-3.0-or-later
"""Inspect ports and swept clearance from the exported triangle boundary.

Removing the annular end faces separates the exterior skin from the internal
passages. A passage is usable only if its inner rims share a skin isolated from
the exterior, and the specified centerline has continuous clearance.
"""

import math
from collections import Counter, defaultdict

EPS = 1e-6


def sub(p, q):
    return (p[0] - q[0], p[1] - q[1], p[2] - q[2])


def plus(p, q, t):
    return (p[0] + t * q[0], p[1] + t * q[1], p[2] + t * q[2])


def dot(p, q):
    return p[0] * q[0] + p[1] * q[1] + p[2] * q[2]


def cross(p, q):
    return (
        p[1] * q[2] - p[2] * q[1],
        p[2] * q[0] - p[0] * q[2],
        p[0] * q[1] - p[1] * q[0],
    )


def length2(p):
    return dot(p, p)


def point_edge2(p, a, b):
    d, v = sub(b, a), sub(p, a)
    if not dot(d, d):
        return length2(v)
    t = min(1, max(0, dot(v, d) / dot(d, d)))
    return length2(plus(v, d, -t))


def edge_edge2(p, q, a, b):
    u, v, w = sub(q, p), sub(b, a), sub(a, p)
    n = cross(u, v)
    det = length2(n)
    interior = math.inf
    if det > 0:
        s = dot(cross(w, v), n) / det
        t = dot(cross(w, u), n) / det
        if 0 <= s <= 1 and 0 <= t <= 1:
            # Use points on both segments for the near-parallel case.
            interior = length2(sub(plus(p, u, s), plus(a, v, t)))
    return min(
        interior,
        point_edge2(p, a, b),
        point_edge2(q, a, b),
        point_edge2(a, p, q),
        point_edge2(b, p, q),
    )


def edge_triangle2(p, q, a, b, c):
    # The closest pair is a piercing point, an endpoint projected inside
    # the triangle, or a pair of points on its edges. No spatial sampling.
    n = cross(sub(b, a), sub(c, a))
    nn = length2(n)
    if not nn:
        raise ValueError("degenerate triangle in passage inspection")
    edges = ((a, b), (b, c), (c, a))

    def in_face(x):
        return all(dot(cross(sub(j, i), sub(x, i)), n) >= -nn * 1e-10 for i, j in edges)

    dp, dq = dot(sub(p, a), n), dot(sub(q, a), n)
    if dp * dq <= 0 and dp != dq:
        x = plus(p, sub(q, p), dp / (dp - dq))
        if in_face(x):
            return 0.0
    best = math.inf
    if in_face(p):
        best = dp * dp / nn
    if in_face(q):
        best = min(best, dq * dq / nn)
    for i, j in edges:
        best = min(best, edge_edge2(p, q, i, j))
    return best


def wall_spans(points, faces, path):
    """Measure closed intervals of material crossed by the route's centerline.

    A hit on a triangulation edge is counted once. Tangencies and incomplete
    pairs yield no thickness claim. The separate clearance test still fails.
    """
    hits = []
    distance = 0.0
    for p, q in zip(path, path[1:]):
        direction = sub(q, p)
        length = math.dist(p, q)
        for k, f in enumerate(faces):
            a, b, c = (points[i] for i in f)
            normal = cross(sub(b, a), sub(c, a))
            rate = dot(direction, normal)
            if rate == 0.0:
                continue
            t = dot(sub(a, p), normal) / rate
            if not -1e-10 <= t <= 1 + 1e-10:
                continue
            hit = plus(p, direction, t)
            sides = ((a, b), (b, c), (c, a))
            if all(
                dot(cross(sub(y, x), sub(hit, x)), normal) >= -length2(normal) * 1e-9
                for x, y in sides
            ):
                hits.append((distance + length * t, rate < 0, hit, k))
        distance += length
    groups = []
    for d, entering, hit, k in sorted(hits):
        if not groups or d - groups[-1][0] > 1e-8:
            groups.append((d, hit, set(), k))
        groups[-1][2].add(entering)
    spans = []
    for a, b in zip(groups, groups[1:]):
        if a[2] == {True} and b[2] == {False}:
            spans.append(
                {
                    "start": a[1],
                    "end": b[1],
                    "length_m": b[0] - a[0],
                    "triangles": [a[3], b[3]],
                }
            )
    return spans


def connected(edges):
    adjacency = defaultdict(set)
    for a, b in edges:
        adjacency[a].add(b)
        adjacency[b].add(a)
    labels = {}
    for i in adjacency:
        if i in labels:
            continue
        stack = [i]
        labels[i] = i
        while stack:
            for j in adjacency[stack.pop()]:
                if j not in labels:
                    labels[j] = i
                    stack.append(j)
    return labels


def port_rims(points, faces, spec):
    at, n = spec["at"], spec["normal"]
    distances = [dot(sub(p, at), n) for p in points]
    flat = set()
    counts = Counter()
    for k, face in enumerate(faces):
        if all(abs(distances[i]) <= EPS for i in face):
            flat.add(k)
            for j, a in enumerate(face):
                counts[tuple(sorted((a, face[j - 1])))] += 1
    edges = [e for e, count in counts.items() if count == 1]
    labels = connected(edges)
    rings = defaultdict(list)
    for a, b in edges:
        rings[labels[a]].append((a, b))
    found = []
    for ring in rings.values():
        # Only loops enclosing the specified center count. Recover the centroid
        # by area, so that extra collinear vertices do not move the port.
        links = defaultdict(list)
        for a, b in ring:
            links[a].append(b)
            links[b].append(a)
        if any(len(pair) != 2 for pair in links.values()):
            continue
        first = ring[0][0]
        prev, cur = None, first
        turns, weights, centers = [], [], []
        for _ in ring:
            x, y = links[cur]
            nxt = y if x == prev else x
            u, v = sub(points[cur], at), sub(points[nxt], at)
            w = dot(n, cross(u, v))
            turns.append(math.atan2(w, dot(u, v)))
            weights.append(w)
            centers.append(plus(u, v, 1))
            prev, cur = cur, nxt
        if cur != first or abs(math.fsum(turns)) < math.pi:
            continue
        total = math.fsum(weights)
        if abs(total) < EPS**2:
            continue
        center = tuple(
            at[j] + math.fsum(p[j] * w for p, w in zip(centers, weights)) / (3 * total)
            for j in range(3)
        )
        radius = max(math.dist(points[i], center) for i in links)
        min_radius = math.sqrt(
            min(point_edge2(center, points[a], points[b]) for a, b in ring)
        )
        found.append((radius, min_radius, center, first, set(links)))
    found.sort(key=lambda item: item[0])
    result = {"id": spec.get("id", "mouth"), "valid": False}
    if len(found) != 2:
        result["reason"] = "expected two closed rims on the mounting plane"
        return result, set(), None
    inner, outer = found
    # The circumradius of the inner polygon and the inradius of the outer
    # give a conservative thickness bound, including any center offset.
    # An open vessel may have a flat for a grip. Its inner opening is
    # centered at the probe. A pipe port needs two concentric rims.
    error = (
        max(math.dist(at, r[2]) for r in found)
        if "radius" in spec
        else math.dist(at, inner[2])
    )
    wall = outer[1] - inner[0] - math.dist(inner[2], outer[2])
    result.update(
        center_error_m=error,
        radius_m=inner[0],
        rim_wall_lower_bound_m=wall,
        inscribed_radius_m=inner[1],
    )
    result["valid"] = (
        error <= EPS
        and ("radius" not in spec or abs(inner[0] - spec["radius"]) <= EPS)
        and ("min_wall" not in spec or wall + EPS >= spec["min_wall"])
        and max(distances) <= EPS
    )
    # Ignore unrelated coplanar faces. Flood only across shared edges of the annulus.
    incident = defaultdict(list)
    for k in flat:
        face = faces[k]
        for j, a in enumerate(face):
            incident[tuple(sorted((a, face[j - 1])))].append(k)
    stack = [k for k in flat if inner[3] in faces[k]]
    annulus = set()
    while stack:
        k = stack.pop()
        if k not in annulus:
            annulus.add(k)
            face = faces[k]
            for j, a in enumerate(face):
                stack.extend(incident[tuple(sorted((a, face[j - 1])))])
    if not any(outer[3] in faces[k] for k in annulus):
        result["valid"] = False
    return result, annulus, (inner[3], outer[3])


def inspect_passages(mesh, intent, kernel=None):
    pts, faces = mesh["v"], mesh["f"]
    ports, caps, rims = {}, set(), {}
    specs = {p["id"]: p for p in intent.get("ports", [])}
    for key, spec in specs.items():
        result, ring, ids = port_rims(pts, faces, spec)
        ports[key] = result
        if ids is not None:
            rims[key] = ids
        caps.update(ring)

    wall = intent.get("wall", {})
    if "mouth" in wall:
        opening, ring, ids = port_rims(pts, faces, wall["mouth"])
        if opening["valid"] and ids is not None:
            rims["mouth"] = ids
            caps.update(ring)

    # Remove cap annuli only in the inspection graph. The resulting inside
    # walls must form a component distinct from every outer rim.
    skins = connected(
        (i, face[j - 1])
        for k, face in enumerate(faces)
        if k not in caps
        for j, i in enumerate(face)
    )
    exterior = {skins.get(outer) for inner, outer in rims.values()}
    bore = {key: skins.get(inner) for key, (inner, outer) in rims.items()}
    for key, port in ports.items():
        if bore.get(key) is None or bore[key] in exterior:
            port["valid"] = False
            port.setdefault("reason", "inner and outer surfaces are not isolated")
    # Bound each face once. A face farther than the current minimum in even
    # one dimension cannot contain a closer point of the swept centerline.
    bounds = []
    for f in faces:
        axes = list(zip(*(pts[i] for i in f)))
        bounds.append((tuple(map(min, axes)), tuple(map(max, axes))))
    results = []
    for r in intent.get("routes", []):
        a, b = r["from"], r["to"]
        path = [specs[a]["at"], *r["via"], specs[b]["at"]]
        # A virtual cap is a supporting plane. A route may touch that plane
        # only at its own terminal. An outside detour cannot count as a passage.
        inside = all(
            dot(sub(p, s["at"]), s["normal"]) < -EPS
            for i, p in enumerate(path)
            for key, s in specs.items()
            if not ((i == 0 and key == a) or (i == len(path) - 1 and key == b))
        )
        connected_inside = (
            ports[a]["valid"] and ports[b]["valid"] and bore[a] == bore[b]
        )
        best = math.inf
        hit = None
        for p, q in zip(path, path[1:]):
            if math.dist(p, q) <= EPS:
                raise ValueError("zero-length passage segment")
            lo = tuple(map(min, zip(p, q)))
            hi = tuple(map(max, zip(p, q)))
            for k, f in enumerate(faces):
                mn, mx = bounds[k]
                margin = math.sqrt(best)
                if any(
                    mn[j] > hi[j] + margin or mx[j] < lo[j] - margin for j in range(3)
                ):
                    continue
                u, v, w = (pts[i] for i in f)
                d = edge_triangle2(p, q, u, v, w)
                if d < best:
                    best, hit = d, k
                    if best == 0:
                        break
            if best == 0:
                break
        measured = math.sqrt(best)
        ok = connected_inside and inside and measured + EPS >= r["radius"]
        results.append(
            {
                "from": a,
                "to": b,
                "open": ok,
                "connected": connected_inside,
                "inside": inside,
                "required_radius_m": r["radius"],
                "clearance_m": measured,
                "nearest_triangle": hit,
                "obstructions": wall_spans(pts, faces, path) if best == 0 else [],
            }
        )
    report = {"ports": list(ports.values()), "routes": results}
    if wall:
        from .proximity import measure_wall

        report["wall"] = measure_wall(
            mesh, wall["minimum_m"], skins, caps, set(bore.values()), exterior, kernel
        )
        mouth = wall.get("mouth", {})
        if "probe" in mouth:
            entry, end = mouth["at"], mouth["probe"]["end"]
            required = mouth["probe"]["radius"]
            distance2, hit = min(
                (edge_triangle2(entry, end, *(pts[j] for j in face)), i)
                for i, face in enumerate(faces)
            )
            distance = math.sqrt(distance2)
            opening_ok = (
                dot(sub(end, entry), mouth["normal"]) < -EPS
                and distance + EPS >= required
            )
            report["wall"]["valid"] &= opening_ok
            report["insertion"] = {
                "open": opening_ok,
                "clearance_m": distance,
                "nearest_triangle": hit,
                "required_radius_m": required,
            }
    return report
