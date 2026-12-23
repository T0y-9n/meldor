# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only diagnostics for an evaluated Blender mesh."""

import heapq
import math
from collections import Counter, defaultdict

import bpy

from . import inspection

_MAX_VERTICES = 262_144
_MAX_EDGES = 524_288
_MAX_LOOPS = 786_432
_MAX_INTERSECTION_TRIANGLES = 65_536
_MAX_OVERLAP_PAIRS = 131_072
_MAX_COORD = 1e90
_INTERSECTION_SCOPE = "bvh_triangle_pairs_without_shared_vertices"


def _selected_mesh(context):
    selected = [obj for obj in getattr(context, "selected_objects", ()) if obj.type == "MESH"]
    active = getattr(context, "active_object", None)
    if active in selected:
        return active
    if len(selected) == 1:
        return selected[0]
    raise ValueError("Select one mesh or make the intended selected mesh active")


def _root(parents, i):
    while parents[i] != i:
        parents[i] = parents[parents[i]]
        i = parents[i]
    return i


def _join(parents, a, b):
    a, b = _root(parents, a), _root(parents, b)
    if a != b:
        parents[max(a, b)] = min(a, b)


def _edge(a, b):
    return (a, b) if a < b else (b, a)


def _boundary_loops(neighbors):
    seen = set()
    loops = irregular = 0
    for start in neighbors:
        if start in seen:
            continue
        pending = [start]
        seen.add(start)
        loop = True
        while pending:
            v = pending.pop()
            loop = loop and len(neighbors[v]) == 2
            for other in neighbors[v]:
                if other not in seen:
                    seen.add(other)
                    pending.append(other)
        if loop:
            loops += 1
        else:
            irregular += 1
    return loops, irregular


def _topology(count, edges, faces):
    uses = defaultdict(list)
    corners = []
    face_roots = list(range(len(faces)))
    unorientable_faces = set()
    degenerate_faces = set()
    duplicate_faces = 0
    seen_faces = set()
    for i, face in enumerate(faces):
        n = len(face)
        vertices = set(face)
        if n < 3 or len(vertices) != n:
            degenerate_faces.add(i)
        else:
            # Compare cycles regardless of start or direction.
            at = face.index(min(face))
            cycle = face[at:] + face[:at]
            key = min(cycle, cycle[:1] + cycle[:0:-1])
            if key in seen_faces:
                duplicate_faces += 1
                unorientable_faces.add(i)
            seen_faces.add(key)
        start = len(corners)
        corners.extend(face)
        for k, a in enumerate(face):
            next_k = (k + 1) % n
            b = face[next_k]
            if a < b:
                uses[a, b].append((i, start + k, start + next_k, 1))
            elif a > b:
                uses[b, a].append((i, start + next_k, start + k, -1))

    fan_roots = list(range(len(corners)))
    neighbors = defaultdict(list)
    non_manifold_vertices = set()
    non_manifold_edges = conflicts = boundary_edges = 0
    for (a, b), incidences in uses.items():
        f, ca, cb, direction = incidences[0]
        if len(incidences) == 1:
            boundary_edges += 1
            neighbors[a].append(b)
            neighbors[b].append(a)
            unorientable_faces.add(f)
        elif len(incidences) > 2:
            non_manifold_edges += 1
            non_manifold_vertices.update((a, b))
            unorientable_faces.add(f)
        elif direction == incidences[1][3]:
            conflicts += 1
            unorientable_faces.add(f)
        for other, oa, ob, _ in incidences[1:]:
            _join(face_roots, f, other)
            _join(fan_roots, ca, oa)
            _join(fan_roots, cb, ob)

    first_fan = {}
    for loop, v in enumerate(corners):
        root = _root(fan_roots, loop)
        if first_fan.setdefault(v, root) != root:
            non_manifold_vertices.add(v)
    for v, links in neighbors.items():
        if len(links) != 2:
            non_manifold_vertices.add(v)

    roots = [_root(face_roots, i) for i in range(len(faces))]
    for i, face in enumerate(faces):
        if any(v in non_manifold_vertices for v in face):
            unorientable_faces.add(i)
    blocked = {roots[i] for i in unorientable_faces | degenerate_faces}
    loops, irregular = _boundary_loops(neighbors)
    surface_vertices = set(first_fan)
    connected = surface_vertices | {v for edge in edges for v in edge}
    stats = {
        "closed": bool(faces) and not (boundary_edges or non_manifold_edges or non_manifold_vertices),
        "boundary_edges": boundary_edges,
        "boundary_loops": loops,
        "irregular_boundary_components": irregular,
        "non_manifold_edges": non_manifold_edges,
        "non_manifold_vertices": len(non_manifold_vertices),
        "winding_conflict_edges": conflicts,
        "loose_edges": sum(_edge(a, b) not in uses for a, b in edges),
        "isolated_vertices": count - len(connected),
        "wire_only_vertices": len(connected - surface_vertices),
        "surface_components": len(set(roots)),
        "duplicate_faces": duplicate_faces,
    }
    return stats, roots, blocked, degenerate_faces


def _projected_budget(horizontal, vertical):
    # Sweep rectangles in one projection. Two Fenwick trees count the active
    # intervals that start at or before the top, minus those ending below the
    # bottom. Include touching boundaries. Never allocate a list of pairs.
    coords = sorted({y for interval in vertical for y in interval})
    rank = {value: i + 1 for i, value in enumerate(coords)}
    starts = [0] * (len(coords) + 1)
    ends = [0] * len(starts)

    def update(tree, i, delta):
        while i < len(tree):
            tree[i] += delta
            i += i & -i

    def prefix(tree, i):
        total = 0
        while i:
            total += tree[i]
            i -= i & -i
        return total

    active = []
    pairs = 0
    for (left, right), (bottom, top) in sorted(zip(horizontal, vertical, strict=True)):
        while active and active[0][0] < left:
            _, lo, hi = heapq.heappop(active)
            update(starts, lo, -1)
            update(ends, hi, -1)
        lo, hi = rank[bottom], rank[top]
        pairs += prefix(starts, hi) - prefix(ends, lo - 1)
        if pairs > _MAX_OVERLAP_PAIRS:
            return False
        update(starts, lo, 1)
        update(ends, hi, 1)
        heapq.heappush(active, (right, lo, hi))
    return True


def _intersection_budget(points, triangles):
    if len(triangles) > _MAX_INTERSECTION_TRIANGLES:
        return False
    if len(triangles) * (len(triangles) - 1) // 2 <= _MAX_OVERLAP_PAIRS:
        return True
    # An overlap must overlap in projection. Bound the number of possible
    # pairs before asking Blender to materialize its overlap list.
    projections = []
    for axis in range(3):
        ranges = []
        for a, b, c in triangles:
            extent = (points[a][axis], points[b][axis], points[c][axis])
            ranges.append((min(extent), max(extent)))
        projections.append(ranges)
        ends = []
        pairs = 0
        for low, high in sorted(ranges):
            while ends and ends[0] < low:
                heapq.heappop(ends)
            pairs += len(ends)
            if pairs > _MAX_OVERLAP_PAIRS:
                break
            heapq.heappush(ends, high)
        else:
            return True
    # A subdivided panel can have long rows and columns even though very
    # few faces overlap in both directions. Keep the same pair limit.
    return any(_projected_budget(projections[i], projections[j]) for i, j in ((0, 1), (0, 2), (1, 2)))


def _intersection(points, triangles):
    result = {"status": "not_applicable", "pairs": None, "scope": _INTERSECTION_SCOPE,
              "coplanar_overlap_guaranteed": False, "reason": None}
    if not triangles:
        return result
    if not _intersection_budget(points, triangles):
        result.update(status="not_checked", reason="work_limit")
        return result
    try:
        pairs = inspection.self_intersections(points, triangles)
    except (RuntimeError, ValueError):
        result.update(status="not_checked", reason="bvh_error")
    else:
        result.update(status="checked", pairs=pairs)
    return result


def _sub(a, b):
    return tuple(a[i] - b[i] for i in range(3))


def _dot(a, b):
    return math.fsum(a[i] * b[i] for i in range(3))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _finite_coordinates(rows):
    if any(not math.isfinite(x) or abs(x) > _MAX_COORD for row in rows for x in row):
        raise ValueError("Non-finite or out-of-range mesh coordinates or transform")


def _transform(evaluated, points, unit):
    matrix = evaluated.matrix_world
    linear = [tuple(float(matrix[i][j]) for j in range(3)) for i in range(3)]
    origin = [float(matrix[i][3]) * unit for i in range(3)]
    scale = [float(x) for x in evaluated.scale]
    _finite_coordinates([*linear, origin, scale])
    determinant = _dot(linear[0], _cross(linear[1], linear[2]))
    vectors = [tuple(_dot(row, point) * unit for row in linear) for point in points]
    _finite_coordinates(vectors)
    return vectors, origin, {
        "local_scale": scale,
        "negative_scale_axes": [axis for axis, value in zip("XYZ", scale) if value < 0],
        "world_determinant": determinant,
        "world_mirrored": determinant < 0,
        "world_singular": determinant == 0,
    }


def _bounds(points, origin):
    if not points:
        return {"min_m": None, "max_m": None, "size_m": None}
    axes = list(zip(*points))
    low = [min(axis) for axis in axes]
    high = [max(axis) for axis in axes]
    return {"min_m": [lo + o for lo, o in zip(low, origin)],
            "max_m": [hi + o for hi, o in zip(high, origin)],
            "size_m": [hi - lo for hi, lo in zip(high, low)]}


def _shell_measurements(points, triangles, roots, blocked, mirrored):
    anchors = {}
    terms = defaultdict(list)
    for f, (i, j, k) in triangles:
        root = roots[f]
        if root in blocked:
            continue
        origin = anchors.setdefault(root, points[i])
        a, b, c = (_sub(points[v], origin) for v in (i, j, k))
        terms[root].append(_dot(a, _cross(b, c)) / 6.0)
    winding = Counter(outward=0, inward=0, indeterminate=0,
                      unchecked=len(set(roots) - terms.keys()))
    volumes = []
    for shell in terms.values():
        volume = math.fsum(shell)
        if abs(volume) <= 1e-12 * math.fsum(map(abs, shell)):
            winding["indeterminate"] += 1
        else:
            volumes.append(volume)
            winding["inward" if (volume < 0) != mirrored else "outward"] += 1
    return dict(winding), volumes


def _inspect_mesh(mesh, evaluated, unit):
    if len(mesh.vertices) > _MAX_VERTICES or len(mesh.edges) > _MAX_EDGES or len(mesh.loops) > _MAX_LOOPS:
        raise ValueError("Evaluated mesh exceeds the audit work limit")
    points = [tuple(float(x) for x in v.co) for v in mesh.vertices]
    _finite_coordinates(points)
    edges = [tuple(e.vertices) for e in mesh.edges]
    faces = [tuple(poly.vertices) for poly in mesh.polygons]
    topology, roots, blocked, degenerate_faces = _topology(len(points), edges, faces)
    world, origin, transform = _transform(evaluated, points, unit)

    mesh.calc_loop_triangles()
    triangles = []
    degenerate_triangles = 0
    tessellated = set()
    for tri in mesh.loop_triangles:
        i, j, k = tri.vertices
        f = tri.polygon_index
        tessellated.add(f)
        cross = _cross(_sub(points[j], points[i]), _sub(points[k], points[i]))
        if not any(cross):
            degenerate_triangles += 1
            degenerate_faces.add(f)
        else:
            triangles.append((f, (i, j, k)))
    degenerate_faces.update(set(range(len(faces))) - tessellated)
    topology.update(degenerate_faces=len(degenerate_faces), degenerate_triangles=degenerate_triangles)
    blocked.update(roots[f] for f in degenerate_faces)
    if transform["world_singular"]:
        blocked.update(roots)
    winding, volumes = _shell_measurements(world, triangles, roots, blocked, transform["world_mirrored"])
    intersection = _intersection(points, [ids for _, ids in triangles])

    count = topology["surface_components"]
    signed = math.fsum(volumes) if count and len(volumes) == count else None
    # The sum of shell volumes alone cannot establish a solid's union, or
    # distinguish nested cavities from independent or overlapping shells.
    volume = abs(signed) if (
        count == 1 and signed is not None and intersection["status"] == "checked"
        and intersection["pairs"] == 0
    ) else None
    issues = [
        name for name in (
            "boundary_edges", "non_manifold_edges", "non_manifold_vertices", "winding_conflict_edges",
            "loose_edges", "isolated_vertices", "duplicate_faces", "degenerate_faces",
        ) if topology[name]
    ]
    if not faces:
        issues.append("no_surface")
    if intersection["pairs"]:
        issues.append("self_intersections")
    if transform["world_singular"]:
        issues.append("singular_transform")
    if winding["indeterminate"]:
        issues.append("indeterminate_winding")
    if count == 1 and winding["inward"]:
        issues.append("inward_winding")
    warnings = [
        name for name, present in (
            ("multiple_surface_components", count > 1),
            ("negative_scale", bool(transform["negative_scale_axes"])),
            ("world_mirrored", transform["world_mirrored"]),
        ) if present
    ]
    if intersection["status"] == "not_checked":
        warnings.append("self_intersections_not_checked")
    status = "issues" if issues else ("incomplete" if intersection["status"] == "not_checked" else "ok")
    return {
        "status": status,
        "issue_codes": issues,
        "warning_codes": warnings,
        "counts": {"vertices": len(points), "edges": len(edges), "faces": len(faces),
                   "triangles": len(triangles) + degenerate_triangles},
        "topology": topology,
        "orientation": winding,
        "self_intersections": intersection,
        "transform": transform,
        "bounds_world": _bounds(world, origin),
        "signed_shell_volume_m3": signed,
        "volume_m3": volume,
    }


def audit_mesh(obj, *, context=None):
    """Return a JSON-ready dict for the evaluated mesh in Object Mode.

    Pass None to audit the active selected mesh (or the only selected mesh).
    Bounds are world-axis aligned, in metres. Orientation classifies each
    shell before reflection, while signed shell volume includes reflection.
    Closed refers to surface topology. Boundary loops include open outlines;
    a closed through-hole has no open boundary. Volume is reported for a
    single closed shell with consistent winding and no detected crossings.
    The BVH check excludes triangle pairs sharing a vertex and does not
    certify coplanar overlap. Large candidate sets are reported as unchecked.
    Serialize with json.dumps(result, allow_nan=False).
    """
    context = bpy.context if context is None else context
    obj = _selected_mesh(context) if obj is None else obj
    if getattr(obj, "type", None) != "MESH" or obj.mode != "OBJECT":
        raise ValueError("A mesh in Object Mode is required")
    unit = float(context.scene.unit_settings.scale_length)
    if not math.isfinite(unit) or not 0 < unit <= _MAX_COORD:
        raise ValueError("A finite, positive scene unit scale is required")
    evaluated = obj.evaluated_get(context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    if mesh is None:
        raise ValueError("The evaluated object has no mesh")
    try:
        report = _inspect_mesh(mesh, evaluated, unit)
    finally:
        evaluated.to_mesh_clear()
    report.update(object=obj.name, geometry="evaluated", metres_per_unit=unit)
    return report
