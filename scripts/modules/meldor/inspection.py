# SPDX-License-Identifier: GPL-3.0-or-later
"""Independent inspection of the realized Blender scene, in metres.

Blenderに渡った形を使い、食い込みや接続の外れをメートル単位で調べます。
"""

import math
from collections import Counter, defaultdict

from mathutils import Vector
from mathutils.bvhtree import BVHTree

EPS = 0.00008


def between(box, p):
    return all(box.lo[i] - EPS <= p[i] <= box.hi[i] + EPS for i in range(3))


class Body:
    def __init__(self, obj, faces):
        self.name = obj.name
        self.points = [obj.matrix_world @ v.co for v in obj.data.vertices]
        self.faces = faces
        bounds = list(zip(*self.points))
        self.lo = tuple(map(min, bounds))
        self.hi = tuple(map(max, bounds))
        self._tree = None

    @property
    def tree(self):
        if self._tree is None:
            self._tree = BVHTree.FromPolygons(
                self.points, self.faces, all_triangles=True, epsilon=0.0
            )
        return self._tree

    def may_touch(self, b):
        return all(
            self.hi[i] + EPS >= b.lo[i] and self.lo[i] - EPS <= b.hi[i]
            for i in range(3)
        )

    def contains(self, p):
        if not between(self, p):
            return False
        _, _, _, d = self.tree.find_nearest(p)
        if d is None or d < EPS:
            return False
        # A grazing ray can land on both triangles of a seam or skip a thin wall.
        # Disagreement is settled by a full solid-angle winding number, not a vote.
        votes = [
            self.parity(p, Vector(d).normalized())
            for d in (
                (1.0, 0.228195, 0.583913),
                (-0.63577, 1.0, -0.277493),
                (0.356103, -0.42705, 1.0),
            )
        ]
        if not all(x == votes[0] for x in votes):
            winding = self.winding(p)
            if abs(winding - round(winding)) > 0.001:
                raise ValueError(f"ambiguous solid angle on {self.name}: {winding}")
            print("POLARIS winding", self.name, round(winding, 6))
            return abs(winding) > 0.5
        return votes[0]

    def winding(self, p):
        # Double precision, including the subtraction at large world coordinates.
        offsets = [tuple(float(q[i]) - p[i] for i in range(3)) for q in self.points]
        lengths = [math.hypot(*v) for v in offsets]

        def dot(a, b):
            return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]

        def half_angle(i, j, k):
            a, b, c = offsets[i], offsets[j], offsets[k]
            x, y, z = lengths[i], lengths[j], lengths[k]
            cross = (
                b[1] * c[2] - b[2] * c[1],
                b[2] * c[0] - b[0] * c[2],
                b[0] * c[1] - b[1] * c[0],
            )
            return math.atan2(
                dot(a, cross), x * y * z + dot(a, b) * z + dot(b, c) * x + dot(c, a) * y
            )

        return math.fsum(half_angle(*face) for face in self.faces) / (2 * math.pi)

    def parity(self, p, direction):
        count = 0
        while count < 512:
            hit, _, index, _ = self.tree.ray_cast(p, direction)
            if index is None:
                return count % 2 == 1
            count += 1
            p = hit + direction * (4 * EPS)
        raise ValueError(f"unresolved inside test for {self.name}")


def distance_sample(a, b):
    # Upper bound on the separation; never used to certify minimum clearance.
    return min(
        dst.tree.find_nearest(p)[3] for src, dst in ((a, b), (b, a)) for p in src.points
    )


def self_intersections(points, triangles):
    tree = BVHTree.FromPolygons(points, triangles, all_triangles=True)
    return sum(
        1
        for i, j in tree.overlap(tree)
        if i < j and set(triangles[i]).isdisjoint(triangles[j])
    )


def inspect(objects, joints, station):
    expected = {tuple(sorted((a, b))): why for a, b, why in joints}
    triangles = {}
    self_hits = []
    manifold = []
    bodies = {}
    for obj in objects:
        data = obj.data
        if data not in triangles:
            data.calc_loop_triangles()
            fs = [tuple(x.vertices) for x in data.loop_triangles]
            triangles[data] = fs
            hits = self_intersections([v.co for v in data.vertices], fs)
            if hits:
                self_hits.append([data.name, hits])
            edges = Counter(
                tuple(sorted(e)) for f in data.polygons for e in f.edge_keys
            )
            bad = sum(n != 2 for n in edges.values())
            if bad:
                manifold.append([data.name, bad])
        bodies[obj.name] = Body(obj, triangles[data])

    confirmed = set()
    clashes = []
    graph = defaultdict(set)
    active = []
    for a in sorted(bodies.values(), key=lambda b: b.lo[2]):
        active = [b for b in active if b.hi[2] + EPS >= a.lo[2]]
        for b in active:
            if not a.may_touch(b):
                continue
            key = tuple(sorted((a.name, b.name)))
            cross = a.tree.overlap(b.tree)
            if cross:
                if key in expected:
                    confirmed.add(key)
                else:
                    clashes.append([*key, "surface", len(cross)])
            elif a.contains(b.points[0]) or b.contains(a.points[0]):
                clashes.append([*key, "contained", 0])
        active.append(a)
    floating = []
    for (a, b), why in expected.items():
        if (a, b) not in confirmed:
            d = distance_sample(bodies[a], bodies[b])
            if d > EPS:
                floating.append([a, b, why, round(d, 6)])
                continue
            confirmed.add((a, b))
        graph[a].add(b)
        graph[b].add(a)
    seen = set()
    if station:
        todo = ["Hull"]
        while todo:
            a = todo.pop()
            if a not in seen:
                seen.add(a)
                todo.extend(graph[a] - seen)
    disconnected = sorted(
        k
        for k in bodies
        if k not in seen and station and (k in graph or k.startswith("L"))
    )
    return {
        "instances": len(bodies),
        "meshes": len(triangles),
        "triangles": sum(len(b.faces) for b in bodies.values()),
        "contacts": len(confirmed),
        "declared": len(expected),
        "interference": clashes,
        "self_intersections": self_hits,
        "non_manifold": manifold,
        "missing_joints_upper_bound_m": floating,
        "disconnected": disconnected,
        "valid": not (self_hits or clashes or floating or disconnected or manifold),
    }
