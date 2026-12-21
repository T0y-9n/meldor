# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure surface correspondence, UV drift and texture drift after simplification."""

from array import array
from bisect import bisect_right
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from math import acos, ceil, degrees, dist, fsum, hypot, isfinite, sqrt


_MAPS = ("base_color", "roughness", "metallic", "ao")
_MESH_LIMIT = 262_144
_IMAGE_PIXELS = 4096 * 4096
_EDGE_EPSILON = 1e-5
_POSITION_LIMIT = 1e8
_UV_LIMIT = 1e6
_NEARBY_LIMIT = 65_536


class _CannotMeasure(ValueError):
    """The evaluated input cannot be measured."""


@dataclass(slots=True)
class _Triangle:
    vertices: tuple
    points: tuple
    normal: tuple
    area2: float
    normals: tuple
    uvs: tuple | None
    # Each entry describes the edge opposite the same-index triangle corner.
    edges: list


@dataclass(slots=True)
class _Surface:
    triangles: list
    tree: object
    bounds: tuple
    degenerate: int
    has_uv: bool


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    x, y, z = a
    u, v, w = b
    return y * w - z * v, z * u - x * w, x * v - y * u


def _multiply(matrix, point):
    return tuple(_dot(row, point) for row in matrix)


def _bounded(values, limit):
    return all(isfinite(value) and abs(value) <= limit for value in values)


def _mix(values, weights):
    return tuple(sum(a * b for a, b in zip(column, weights)) for column in zip(*values))


def _weights(point, triangle):
    origin, p1, p2 = triangle.points
    a, b, q = _sub(p1, origin), _sub(p2, origin), _sub(point, origin)
    w1 = _dot(_cross(q, b), triangle.normal) / triangle.area2
    w2 = _dot(_cross(a, q), triangle.normal) / triangle.area2
    weights = 1 - w1 - w2, w1, w2
    # The BVH uses single precision. Allow a small excursion around an edge.
    if not all(-2e-4 <= w <= 1.0002 for w in weights):
        return None
    clamped = tuple(max(0.0, w) for w in weights)
    total = sum(clamped)
    return tuple(w / total for w in clamped)


def _normal(triangle, weights):
    if any(normal is None for normal in triangle.normals):
        return None
    mixed = _mix(triangle.normals, weights)
    length = hypot(*mixed)
    if length <= 1e-8 * max(hypot(*normal) for normal in triangle.normals):
        return None
    return tuple(value / length for value in mixed)


def _uv(triangle, weights):
    if triangle.uvs is None or any(uv is None for uv in triangle.uvs):
        return None
    return _mix(triangle.uvs, weights)


def _boundary(triangle, weights, kind):
    return any(edge == kind and w <= _EDGE_EPSILON for edge, w in zip(triangle.edges, weights))


def _edge_uvs(triangle, a, b):
    return (triangle.uvs[a], triangle.uvs[b]) if triangle.uvs is not None else (None, None)


def _mark_edges(triangles):
    edges = {}
    for index, triangle in enumerate(triangles):
        for opposite, (a, b) in enumerate(((1, 2), (2, 0), (0, 1))):
            if triangle.vertices[a] > triangle.vertices[b]:
                a, b = b, a
            key = triangle.vertices[a], triangle.vertices[b]
            edges.setdefault(key, []).append((index, opposite, a, b))
    for refs in edges.values():
        if len(refs) != 2:
            for index, opposite, _, _ in refs:
                triangles[index].edges[opposite] = "open"
            continue
        (i, edge_i, a, b), (j, edge_j, c, d) = refs
        left, right = _edge_uvs(triangles[i], a, b), _edge_uvs(triangles[j], c, d)
        if all(uv is not None for uv in (*left, *right)) and any(
            dist(u, v) > 1e-7 for u, v in zip(left, right)
        ):
            triangles[i].edges[edge_i] = triangles[j].edges[edge_j] = "seam"


def _read_surface(evaluated, graph, linear, inverse_transpose, tree_type):
    mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=graph)
    if mesh is None:
        raise _CannotMeasure("no_evaluated_mesh")
    try:
        if not mesh.polygons:
            raise _CannotMeasure("no_evaluated_faces")
        triangle_count = len(mesh.loops) - 2 * len(mesh.polygons)
        if max(len(mesh.vertices), len(mesh.loops), triangle_count) > _MESH_LIMIT:
            raise _CannotMeasure("evaluated_mesh_limit")
        mesh.calc_loop_triangles()
        active_uv = mesh.uv_layers.active
        uv_data = active_uv.uv if active_uv is not None else None
        corner_normals = mesh.corner_normals
        points = [_multiply(linear, vert.co) for vert in mesh.vertices]
        if any(not _bounded(point, _POSITION_LIMIT) for point in points):
            raise _CannotMeasure("invalid_evaluated_position")

        normals = []
        for item in corner_normals:
            normal = _multiply(inverse_transpose, item.vector)
            normals.append(normal if _bounded(normal, _POSITION_LIMIT) and any(normal) else None)
        if len(normals) != len(mesh.loops):
            normals = [None] * len(mesh.loops)

        uvs = None
        if uv_data is not None and len(uv_data) == len(mesh.loops):
            uvs = []
            for item in uv_data:
                uv = tuple(item.vector)
                uvs.append(uv if _bounded(uv, _UV_LIMIT) else None)

        triangles = []
        degenerate = 0
        for item in mesh.loop_triangles:
            verts = tuple(item.vertices)
            p, q, r = (points[index] for index in verts)
            cross = _cross(_sub(q, p), _sub(r, p))
            area2 = hypot(*cross)
            if area2 == 0:
                degenerate += 1
                continue
            loops = tuple(item.loops)
            triangles.append(_Triangle(
                verts, (p, q, r), tuple(v / area2 for v in cross), area2,
                tuple(normals[index] for index in loops),
                tuple(uvs[index] for index in loops) if uvs is not None else None, [None] * 3,
            ))
        if not triangles:
            raise _CannotMeasure("no_non_degenerate_triangles")
        _mark_edges(triangles)
        tree = tree_type.FromPolygons(points, [item.vertices for item in triangles], all_triangles=True)
        corners = (p for tri in triangles for p in tri.points)
        minima, maxima = list(triangles[0].points[0]), list(triangles[0].points[0])
        for point in corners:
            for axis, value in enumerate(point):
                minima[axis] = min(minima[axis], value)
                maxima[axis] = max(maxima[axis], value)
        return _Surface(triangles, tree, (minima, maxima), degenerate, uvs is not None)
    finally:
        evaluated.to_mesh_clear()


def _eval_inputs(bpy, high, low):
    context = bpy.context
    for name, obj in (("high", high), ("low", low)):
        if not isinstance(obj, bpy.types.Object) or obj.type != "MESH":
            raise _CannotMeasure(f"{name}:not_a_mesh_object")
        if obj.mode != "OBJECT" or context.view_layer.objects.get(obj.name) != obj:
            raise _CannotMeasure(f"{name}:not_in_object_mode_or_current_view_layer")
        if obj.instance_type != "NONE":
            raise _CannotMeasure(f"{name}:unrealized_instances")
    graph = context.evaluated_depsgraph_get()
    for instance in graph.object_instances:
        if instance.is_instance and instance.parent and instance.parent.original in (high, low):
            raise _CannotMeasure("unrealized_modifier_instances")

    high_eval, low_eval = high.evaluated_get(graph), low.evaluated_get(graph)
    matrices = [tuple(tuple(row) for row in obj.matrix_world) for obj in (high_eval, low_eval)]
    if not all(_bounded(row, _POSITION_LIMIT) for matrix in matrices for row in matrix):
        raise _CannotMeasure("invalid_evaluated_world_transform")
    # Assigning a world matrix decomposes it into rotation and scale. An
    # otherwise identical copy may differ by a few float32 rounding steps.
    # Keep translation exact and bound each basis column by its own length.
    a, b = matrices
    if (any(a[i][3] != b[i][3] for i in range(3))
            or any(hypot(*(a[i][j] - b[i][j] for i in range(3))) >
                   1e-6 * hypot(*(a[i][j] for i in range(3))) for j in range(3))):
        raise _CannotMeasure("different_evaluated_world_transforms_or_origins")
    common = high_eval.matrix_world.to_3x3()
    try:
        linear = tuple(tuple(row) for row in common)
        inverse_transpose = tuple(tuple(row) for row in common.inverted().transposed())
    except ValueError as exc:
        raise _CannotMeasure("singular_evaluated_world_transform") from exc
    return graph, high_eval, low_eval, linear, inverse_transpose


def _samples(triangles, count):
    remaining = count
    if count >= len(triangles):
        for triangle in triangles:
            yield triangle, (1 / 3, 1 / 3, 1 / 3)
        remaining -= len(triangles)
    if remaining == 0:
        return
    ends = []
    area = 0.0
    for triangle in triangles:
        area += triangle.area2
        ends.append(area)
    for index in range(remaining):
        target = (index + 0.5) / remaining * area
        triangle = triangles[min(bisect_right(ends, target), len(triangles) - 1)]
        u = sqrt((0.5 + index * 0.6180339887498949) % 1)
        v = (0.5 + index * 0.7548776662466927) % 1
        # Stay inside the face, including when a sequence value is near zero.
        weights = tuple(0.005 + 0.985 * w for w in (1 - u, u * (1 - v), u * v))
        yield triangle, weights


def _correspond(source, target, triangle, weights, limit, epsilon):
    point = _mix(triangle.points, weights)
    hit, _, index, _ = target.tree.find_nearest(point, limit)
    if hit is None:
        return "no_surface_within_distance", None
    other = target.triangles[index]
    if _dot(triangle.normal, other.normal) < 0.5:
        return "surface_normals_disagree", None
    projected = _weights(hit, other)
    if projected is None:
        return "unstable_barycentric_hit", None
    if _boundary(other, projected, "open"):
        return "hit_open_or_nonmanifold_edge", None
    found_distance = dist(point, hit)
    if found_distance > limit:
        return "no_surface_within_distance", None
    back, _, back_index, _ = source.tree.find_nearest(hit, limit + epsilon)
    if (back is None or dist(back, point) > epsilon + 0.15 * found_distance
            or _dot(source.triangles[back_index].normal, triangle.normal) < 0.5):
        return "round_trip_position_or_normal_disagrees", None
    if set(triangle.vertices).isdisjoint(source.triangles[back_index].vertices):
        return "round_trip_hit_a_different_sheet", None
    return None, (hit, other, projected, found_distance)


def _nearby_ambiguous(nearby, triangle, surface, source_normal):
    # Another sheet within the BVH's position tolerance can give an arbitrary UV.
    vertices = set(triangle.vertices)
    for _, _, index, _ in nearby:
        candidate = surface.triangles[index]
        if (vertices.isdisjoint(candidate.vertices)
                and _dot(candidate.normal, source_normal) >= 0.5):
            return True
    return False


def _stats(values):
    if not values:
        return None
    count = len(values)
    ordered = sorted(values)
    return {
        "count": count, "mean": fsum(values) / count,
        "rms": sqrt(fsum(value * value for value in values) / count),
        "p95": ordered[ceil(0.95 * count) - 1], "max": ordered[-1],
    }


def _direction(source, target, count, texture, limit, epsilon):
    rejected, unavailable = Counter(), Counter()
    distances, angles, drift, uv_pairs = [], [], [], []
    nearby_checked = 0
    for index, (triangle, weights) in enumerate(_samples(source.triangles, count)):
        problem, matched = _correspond(source, target, triangle, weights, limit, epsilon)
        if problem:
            rejected[problem] += 1
            continue
        hit, other, projected, distance = matched
        nearby = target.tree.find_nearest_range(hit, epsilon)
        nearby_checked += len(nearby)
        if nearby_checked > _NEARBY_LIMIT:
            rejected["nearby_search_work_limit"] += count - index
            break
        if _nearby_ambiguous(nearby, other, target, triangle.normal):
            rejected["nearby_surface_ambiguous"] += 1
            continue
        distances.append(distance)
        left, right = _normal(triangle, weights), _normal(other, projected)
        if left is None or right is None:
            unavailable["invalid_interpolated_corner_normal"] += 1
        else:
            angles.append(degrees(acos(max(-1.0, min(1.0, _dot(left, right))))))
        if _boundary(other, projected, "seam"):
            unavailable["hit_uv_seam"] += 1
            continue
        left, right = _uv(triangle, weights), _uv(other, projected)
        if left is None or right is None:
            unavailable["missing_or_invalid_corner_uv"] += 1
            continue
        drift.append(hypot((left[0] - right[0]) * texture[0], (left[1] - right[1]) * texture[1]))
        uv_pairs.append((left, right))
    return {
        "requested_samples": count, "matched_samples": len(distances),
        "rejected": dict(rejected), "unavailable": dict(unavailable),
        "distance": _stats(distances), "normal_angle_deg": _stats(angles),
        "uv_px": _stats(drift), "maps": {},
    }, uv_pairs


def _image_pixels(image, image_type, min_channels, *, copy):
    if not isinstance(image, image_type):
        raise _CannotMeasure("not_an_image")
    if image.source not in {"FILE", "GENERATED"} or image.use_multiview:
        raise _CannotMeasure("requires_single_file_or_generated_image")
    w, h = image.size
    if w < 1 or h < 1:
        raise _CannotMeasure("image_has_no_pixels")
    if w * h > _IMAGE_PIXELS:
        raise _CannotMeasure("image_pixel_limit")
    values = image.pixels
    stride, remainder = divmod(len(values), w * h)
    if remainder or stride not in (1, 2, 3, 4):
        raise _CannotMeasure("invalid_image_pixel_layout")
    if stride < min_channels:
        raise _CannotMeasure("base_color_requires_rgb_channels")
    pixels = array("f", [0.0]) * len(values) if copy else None
    if pixels is not None:
        values.foreach_get(pixels)
    return pixels, w, h, stride


def _lookup(data, uv, channels):
    pixels, width, height, stride = data
    x = min(width - 1, max(0.0, uv[0] * width - 0.5))
    y = min(height - 1, max(0.0, uv[1] * height - 0.5))
    x0, y0 = int(x), int(y)
    x1, y1 = min(x0 + 1, width - 1), min(y0 + 1, height - 1)
    dx, dy = x - x0, y - y0
    values = [0.0] * channels
    for px, py, weight in (
        (x0, y0, (1 - dx) * (1 - dy)), (x1, y0, dx * (1 - dy)),
        (x0, y1, (1 - dx) * dy), (x1, y1, dx * dy),
    ):
        if weight:
            offset = (py * width + px) * stride
            for channel in range(channels):
                values[channel] += weight * pixels[offset + channel]
    return values


def _map_report(pairs, data, channels):
    errors, values = Counter(), []
    if not pairs:
        return {"error": None, "unavailable": {"no_corresponding_uv_samples": 0}}
    for left, right in pairs:
        # Allow only rounding noise at the unit-tile boundary.
        if not all(-1e-7 <= value <= 1.0000001 for value in (*left, *right)):
            errors["uv_outside_unit_tile"] += 1
            continue
        a, b = _lookup(data, left, channels), _lookup(data, right, channels)
        error = dist(a, b) / sqrt(channels)
        if isfinite(error):
            values.append(error)
        else:
            errors["nonfinite_sampled_pixel"] += 1
    return {"error": _stats(values), "unavailable": dict(errors)}


def _measure_maps(maps, reports, pairs, bpy):
    for name, image in maps.items():
        channels = 3 if name == "base_color" else 1
        try:
            data = _image_pixels(image, bpy.types.Image, channels, copy=any(pairs))
        except _CannotMeasure as exc:
            reason = str(exc)
        except (RuntimeError, ValueError, TypeError, ReferenceError) as exc:
            reason = f"image_read_failed: {exc}"
        else:
            for report, samples in zip(reports, pairs):
                report["maps"][name] = _map_report(samples, data, channels)
            del data
            continue
        for report, samples in zip(reports, pairs):
            report["maps"][name] = {"error": None, "unavailable": {reason: len(samples)}}


def map_quality(high, low, *, maps=None, texture=(1024, 1024), max_samples=2048):
    """Compare two evaluated Blender mesh objects in the current view layer.

    Objects must be in Object Mode with identical evaluated world matrices.
    Coordinates use the shared origin and world scale. Samples are drawn from
    both surfaces within one total budget (2 to 16384). The distance limit is
    2% of the combined bounds diagonal. Rejections include incompatible face
    normals, open edge hits, ambiguous nearby sheets and failed round trips.
    Small features may be missed by the sample-based diagnostic.

    With the active UVs, drift is a pixel distance at the given texture size.
    Optional maps use one image per key, bilinear sampling in the 0–1 tile,
    and Blender's exposed pixel values. RGB error is the RMS of component
    differences. Roughness, metallic and AO compare red-channel values.

    The result includes status (measured, partial or unmeasurable), reasons,
    distance_limit and high_to_low/low_to_high reports. Each metric gives
    count, mean, rms, p95 and max or None when unavailable. Each direction
    counts rejected samples and keeps per-map reasons for unavailable values.
    Measured indicates coverage of the requested samples. The caller sets
    acceptance thresholds.
    Invalid options raise ValueError. Evaluated data failures report a reason.
    """
    if (type(max_samples) is not int or not 2 <= max_samples <= 16_384
            or not isinstance(texture, (tuple, list)) or len(texture) != 2
            or any(type(side) is not int or not 1 <= side <= 65_536 for side in texture)):
        raise ValueError("max_samples must be 2–16384 and texture must have two integer sides of 1–65536")
    if maps is None:
        maps = {}
    if not isinstance(maps, Mapping) or any(key not in _MAPS for key in maps):
        raise ValueError("maps must contain only base_color, roughness, metallic and ao")

    import bpy
    from mathutils.bvhtree import BVHTree

    result = {
        "status": "unmeasurable", "reasons": [], "distance_limit": None,
        "high_to_low": None, "low_to_high": None,
    }
    reason_prefix = ""
    try:
        graph, high_eval, low_eval, linear, normal_matrix = _eval_inputs(bpy, high, low)
        reason_prefix = "high:"
        high_surface = _read_surface(high_eval, graph, linear, normal_matrix, BVHTree)
        reason_prefix = "low:"
        low_surface = _read_surface(low_eval, graph, linear, normal_matrix, BVHTree)
    except _CannotMeasure as exc:
        result["reasons"].append(f"{reason_prefix}{exc}")
        return result
    except (RuntimeError, ValueError, ReferenceError, OverflowError) as exc:
        result["reasons"].append(f"{reason_prefix}mesh_evaluation_failed: {exc}")
        return result

    lower = tuple(map(min, high_surface.bounds[0], low_surface.bounds[0]))
    upper = tuple(map(max, high_surface.bounds[1], low_surface.bounds[1]))
    diagonal = dist(lower, upper)
    extent = max(abs(value) for value in (*lower, *upper))
    # Account for the float precision of BVH vertices relative to the shared origin.
    epsilon = max(diagonal * 1e-6, extent * 3e-7)
    limit = diagonal * 0.02
    if epsilon >= limit:
        result["reasons"].append("mesh_extent_too_small_for_bvh_precision")
        return result

    result["distance_limit"] = limit
    reports, pairs = [], []
    for key, source, target, count in (
        ("high_to_low", high_surface, low_surface, max_samples // 2),
        ("low_to_high", low_surface, high_surface, max_samples - max_samples // 2),
    ):
        report, uv_pairs = _direction(source, target, count, texture, limit, epsilon)
        result[key] = report
        reports.append(report)
        pairs.append(uv_pairs)

    _measure_maps(maps, reports, pairs, bpy)
    reasons = result["reasons"]
    for name, surface in (("high", high_surface), ("low", low_surface)):
        if surface.degenerate:
            reasons.append(f"{name}:degenerate_triangles_excluded:{surface.degenerate}")
        if not surface.has_uv:
            reasons.append(f"{name}:missing_active_uv")
    for key in ("high_to_low", "low_to_high"):
        report = result[key]
        for code in (*report["rejected"], *report["unavailable"]):
            reasons.append(f"{key}:{code}")
        for map_name, stats in report["maps"].items():
            reasons.extend(f"{key}:{map_name}:{code}" for code in stats["unavailable"])

    if any(report["matched_samples"] for report in reports):
        result["status"] = "partial" if reasons else "measured"
    return result
