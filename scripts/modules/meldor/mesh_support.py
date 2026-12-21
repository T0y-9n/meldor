# SPDX-License-Identifier: GPL-3.0-or-later
import math

import bmesh
import bpy
from mathutils import Vector


def build_material(name, params):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    color = (*params[:3], 1.0)
    mat.diffuse_color = color
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    for key, value in [
        ("Base Color", color),
        ("Metallic", params[3]),
        ("Roughness", params[4]),
        ("Emission Color", color),
        ("Emission Strength", params[5]),
    ]:
        bsdf.inputs[key].default_value = value
    return mat


_NO_EXPLICIT_UV = object()


def uv_and_edges(mesh, faces, explicit_uv=_NO_EXPLICIT_UV):
    use_explicit_uv = explicit_uv is not _NO_EXPLICIT_UV
    if use_explicit_uv:
        if not isinstance(explicit_uv, list):
            raise ValueError("raw['uv'] must be a list of per-corner [u, v] pairs")
        if len(explicit_uv) != len(mesh.loops):
            raise ValueError(
                f"raw['uv'] length {len(explicit_uv)} does not match "
                f"mesh loop count {len(mesh.loops)}"
            )
        corner_uv = []
        for index, pair in enumerate(explicit_uv):
            if (
                not isinstance(pair, (list, tuple))
                or len(pair) != 2
                or any(
                    isinstance(value, bool) or not isinstance(value, (int, float))
                    for value in pair
                )
            ):
                raise ValueError(f"raw['uv'][{index}] must contain two numeric values")
            u, v = float(pair[0]), float(pair[1])
            if not math.isfinite(u) or not math.isfinite(v):
                raise ValueError(f"raw['uv'][{index}] must contain finite values")
            corner_uv.append((u, v))
    # Use the angle about the local axis for the curved skins, and a box
    # projection on the return walls and the other hard-surface parts.
    finish = mesh.materials[0].get("polaris_finish", mesh.materials[0].name)
    angular = finish in {"wide", "narrow", "panorama", "armor", "dock", "radome"}
    if angular:
        angles = [math.atan2(v.co.y, v.co.x) for v in mesh.vertices]
        span = max(angles) - min(angles)
    layer = mesh.uv_layers.new(name="UVMap")
    axes = list(zip(*[tuple(v.co) for v in mesh.vertices]))
    low = list(map(min, axes))
    size = [max(vals) - mn for vals, mn in zip(axes, low)]
    for f, smooth in zip(mesh.polygons, faces):
        f.use_smooth = smooth
        if use_explicit_uv:
            for i in f.loop_indices:
                layer.data[i].uv = corner_uv[i]
            continue
        axis = max(range(3), key=lambda i: abs(f.normal[i]))
        u, v = (axis + 1) % 3, (axis + 2) % 3
        wrap = angular and (
            finish == "radome"
            or (finish == "dock" and abs(f.normal.z) < 0.5)
            or (finish not in {"radome", "dock"} and smooth)
        )
        if wrap:
            center = math.atan2(f.center.y, f.center.x)
            if finish == "armor":
                # Use one fixed repeat count across every row of a tapered plate.
                repeats = max(1, round(max(axes[0]) * span / size[2]))
        for i in f.loop_indices:
            p = mesh.vertices[mesh.loops[i].vertex_index].co
            if wrap:
                theta = angles[mesh.loops[i].vertex_index]
                if abs(p.x) + abs(p.y) < 1e-9:
                    theta = center
                theta = center + math.remainder(theta - center, math.tau)
                a = theta / span + 0.5
                b = (p.z - low[2]) / size[2]
                if finish == "armor":
                    a *= repeats
                elif finish == "narrow":
                    # Reserve the centre lamp behind the real lens.
                    a -= 0.059
                    b -= 0.076
                elif finish == "wide":
                    a = (a - 0.5) * 0.656 + 0.5
                elif finish == "dock":
                    a = (theta / math.tau + 0.5) * 24
                elif finish == "radome":
                    a = theta / math.tau + 0.5
                    b = math.asin(max(-1, min(1, p.z / p.length))) / math.pi + 0.5
                elif finish == "panorama":
                    a = 0.38 + 0.24 * a
                    b = 0.758 + 0.23 * b
                layer.data[i].uv = (a, b)
                continue
            a = (p[u] - low[u]) / max(1e-8, size[u])
            b = (p[v] - low[v]) / max(1e-8, size[v])
            layer.data[i].uv = (a if f.normal[axis] >= 0 else 1 - a, b)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bm.normal_update()
    for e in bm.edges:
        if (
            len(e.link_faces) != 2
            or e.calc_face_angle(0) > 0.55
            or not all(f.smooth for f in e.link_faces)
        ):
            e.smooth = False
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
