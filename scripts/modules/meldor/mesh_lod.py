# SPDX-License-Identifier: GPL-3.0-or-later
"""Produce editable distance variants of a static mesh with measured silhouettes."""

import json
import math

import bpy

from . import lod_views
from .mesh_object import _snapshot, _no_creases, _reduced, mesh_report


def _surface(obj, matrix, origin):
    # Use the triangles Blender will draw, including its tessellation of n-gons.
    mesh = obj.data
    mesh.calc_loop_triangles()
    if len(mesh.loop_triangles) < 4 or len(mesh.vertices) < 4:
        raise ValueError("A distance model needs at least four triangles and four vertices")
    linear = matrix.to_3x3()
    shift = matrix.translation - origin
    vertices = [tuple(linear @ v.co + shift) for v in mesh.vertices]
    faces = [tuple(t.vertices) for t in mesh.loop_triangles]
    return dict(v=vertices, f=faces)


def _check(source, obj, detail, ratio, original, before):
    report = mesh_report(obj)
    if any(abs(x - y) > 1e-5 * max(1, abs(x)) for a, b in zip(source.matrix, obj.matrix_world)
           for x, y in zip(a, b)):
        raise ValueError("Apply shear on a copy before generating distance models")
    candidate = _surface(obj, obj.matrix_world, source.matrix.translation)
    views = lod_views.compare_mesh_views(original, candidate, detail)
    count = len(candidate["f"])
    budget = math.floor(before * ratio)
    if count != report["triangles"] or before != report["triangles_before"]:
        raise ValueError("Triangle count changed during mesh conversion")
    accepted = (count <= budget and count < before and views["passed"]
                and report["report"]["status"] == "done")
    return dict(object=obj, triangles=count, target=budget, ratio=ratio, views=views,
                passed=accepted, stop=report["report"]["stop"])


def _outline_pins(original, views, pinned, *, all_edges=False):
    # Locate the original edges that project closest to the measured errors.
    bounds = lod_views._bounds(original["v"])
    cameras = lod_views._cameras(bounds, bounds, views["projected_long_side_px"], longest=True)
    result = set()
    for name, row in views["views"].items():
        bad = [p for p in row["directed"].values() if p["distance_squared"] > views["limit_px"] ** 2]
        if not bad and not all_edges:
            continue
        a, b, c, d, e, f, cx, cy, scale = cameras[name]
        points = [(lod_views._WIDTH / 2 + (a*x + b*y + c*z - cx) * scale,
                   lod_views._HEIGHT / 2 - (d*x + e*y + f*z - cy) * scale)
                  for x, y, z in original["v"]]
        edges = {}
        for i, j, k in original["f"]:
            x, y = points[i]
            u, v = points[j]
            s, t = points[k]
            area = (u - x) * (t - y) - (v - y) * (s - x)
            if abs(area) < 1e-12:
                continue
            for left, right in ((i, j), (j, k), (k, i)):
                key = (left, right) if left < right else (right, left)
                count, first = edges.get(key, (0, area))
                edges[key] = (count + 1, first if area * first > 0 else 0)
        if all_edges:
            for (i, j), (count, side) in edges.items():
                if count == 1 or side == 0:
                    result.update((i, j))
            continue
        for p in bad:
            best, keep = math.inf, ()
            x, y = p["x"] + 0.5, p["y"] + 0.5
            for (i, j), (count, side) in edges.items():
                if (count > 1 and side) or (i in pinned and j in pinned):
                    continue
                u, v = points[i]
                dx, dy = points[j][0] - u, points[j][1] - v
                size = dx*dx + dy*dy
                k = max(0, min(1, ((x-u)*dx + (y-v)*dy) / size)) if size else 0
                distance = (u + k*dx - x)**2 + (v + k*dy - y)**2
                if distance < best:
                    best, keep = distance, (i, j)
            result.update(keep)
    return result - pinned


def _rank(entry):
    views = entry["views"]
    lost = sum(r["holes"][0] != r["holes"][1] or r["components"][0] != r["components"][1]
               for r in views["views"].values())
    return (not entry["passed"], lost, entry["triangles"] > entry["target"],
            views["maximum_px"], sum(r["outer_max_distance_px"] for r in views["views"].values()))


def _discard(result):
    mesh = result.data
    bpy.data.objects.remove(result, do_unlink=True)
    if not mesh.users:
        bpy.data.meshes.remove(mesh)


def _hide_variant(source, item):
    item.hide_render = True
    for layer in source.ctx.scene.view_layers:
        if layer.objects.get(item.name) == item:
            item.hide_set(True, view_layer=layer)


def _level(source, original, detail, ratio, created):
    before = len(original["f"])
    retained = tuple(created)
    pinned = set()
    best = None
    limit = 7 if before <= 8192 else 2
    whole = False
    for attempt in range(limit):
        item = _reduced(source, False, "LOD" + str(detail), dict(ratio=ratio, pins=sorted(pinned)))
        created.append(item)
        _hide_variant(source, item)
        entry = _check(source, item, detail, ratio, original, before)
        entry["protected_vertices"] = len(pinned)
        if best is None or _rank(entry) < _rank(best):
            best = entry
        if entry["passed"] or attempt + 1 == limit:
            break
        if whole:
            # If protecting the full outline blocks reduction, return to the
            # original and protect only the worst measured screen locations.
            pinned.clear()
            whole = False
        elif entry["triangles"] > entry["target"]:
            break
        if attempt == 0:
            outline = _outline_pins(original, entry["views"], pinned, all_edges=True)
            if 0 < len(outline) <= len(source.vertices) * ratio * 0.9:
                pinned = outline
                whole = True
                continue
        extra = _outline_pins(original, best["views"] if not pinned else entry["views"], pinned)
        if not extra:
            break
        pinned.update(extra)
    best["attempts"] = attempt + 1
    for obj in tuple(created):
        if obj != best["object"] and obj not in retained:
            created.remove(obj)
            _discard(obj)
    name = source.obj.name + " · LOD" + str(detail)
    best["object"].name = name
    best["object"].data.name = name
    return best


def _lod_source(obj, ctx):
    if obj is None or obj.type != 'MESH' or obj.mode != 'OBJECT' or ctx.mode != 'OBJECT':
        raise ValueError("Choose a static mesh in Object Mode")
    if obj.find_armature() or obj.parent_type == 'BONE' or any(
        a and (a.action or a.drivers or a.nla_tracks) for a in (obj.animation_data, obj.data.animation_data)
    ):
        raise ValueError("Choose a static mesh without animation or rigging")
    if obj.modifiers or obj.instance_type != 'NONE':
        raise ValueError("Apply modifiers and realize instances on a copy first")
    if len(obj.data.loops) - 2 * len(obj.data.polygons) > 65_536:
        raise ValueError("Distance models support up to 65,536 input triangles")
    ctx.view_layer.update()
    source = _snapshot(obj, ctx, group=True)
    _no_creases(source)
    original = _surface(obj, source.matrix, source.matrix.translation)
    return source, original


def lod_object(obj, *, medium=0.60, far=0.30, context=None):
    """Keep the source visible. Build both levels directly from the same base mesh.

    The two returned objects are independent, hidden in the scene's view layers
    and disabled for rendering. Inspect passed before using either candidate.
    Structural errors roll back both additions.
    """
    ctx = context or bpy.context
    if any(type(x) not in (float, int) or not 0 < x < 1 for x in (medium, far)) or far >= medium:
        raise ValueError("Use 0 < far < medium < 1")
    source, original = _lod_source(obj, ctx)
    before = len(original["f"])
    if math.floor(before * far) < 4:
        raise ValueError("Choose a far budget of at least four triangles")
    results = dict(source=obj, near_triangles=before)
    created = []
    try:
        for detail, (key, ratio) in enumerate((("medium", medium), ("far", far)), 1):
            results[key] = _level(source, original, detail, ratio, created)
        if results["far"]["triangles"] >= results["medium"]["triangles"]:
            results["far"].update(passed=False, stop="no_further_reduction")
        for key in ("medium", "far"):
            entry = results[key]
            metadata = {k: v for k, v in entry.items() if k != "object"}
            output = entry["object"]
            output["meldor_lod"] = json.dumps(dict(metadata, level=key, source=obj.name,
                                                    near_triangles=before),
                                                allow_nan=False, separators=(",", ":"))
        return results
    except Exception:
        for result in reversed(created):
            _discard(result)
        raise
