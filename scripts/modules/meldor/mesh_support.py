# SPDX-License-Identifier: GPL-3.0-or-later
import math
from array import array
from struct import pack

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
    axes = list(zip(*[tuple(v.co) for v in mesh.vertices]))
    low = list(map(min, axes))
    size = [max(vals) - mn for vals, mn in zip(axes, low)]
    from .dispatch import UV_BATCH_CORNERS, uv_vectors

    values = array('f', [0.0]) * (2 * len(mesh.loops))
    smoothing = []
    planar = bytearray(pack("<6d", *low, *size)) if low else bytearray()
    indices = array('I')

    def project_batch():
        result = uv_vectors("uv_planar 1", planar, len(indices))
        for j, i in enumerate(indices):
            values[2 * i], values[2 * i + 1] = result[2 * j], result[2 * j + 1]

    for f, smooth in zip(mesh.polygons, faces):
        smoothing.append(smooth)
        if use_explicit_uv:
            for i in f.loop_indices:
                values[2 * i], values[2 * i + 1] = corner_uv[i]
            continue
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
        else:
            if indices and len(indices) + f.loop_total > UV_BATCH_CORNERS:
                project_batch()
                del planar[48:]  # Keep the global origin and size for the next batch.
                del indices[:]
            if f.loop_total > UV_BATCH_CORNERS:
                # Planar mapping depends on the original face normal and global
                # bounds only. Balance pieces so each has at least three corners.
                pieces = (f.loop_total + UV_BATCH_CORNERS - 1) // UV_BATCH_CORNERS
                for piece in range(pieces):
                    begin = f.loop_start + piece * f.loop_total // pieces
                    end = f.loop_start + (piece + 1) * f.loop_total // pieces
                    planar.extend(pack("<3fI", *f.normal, end - begin))
                    for i in range(begin, end):
                        planar.extend(pack("<3f", *mesh.vertices[mesh.loops[i].vertex_index].co))
                        indices.append(i)
                    project_batch()
                    del planar[48:]
                    del indices[:]
                continue
            planar.extend(pack("<3fI", *f.normal, f.loop_total))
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
                values[2 * i], values[2 * i + 1] = a, b
            else:
                planar.extend(pack("<3f", *p))
                indices.append(i)
    if indices:
        project_batch()
    # Defer mesh changes until every planar face has been accepted.
    layer = mesh.uv_layers.new(name="UVMap")
    if values:
        if len(smoothing) < len(mesh.polygons):
            first = 2 * mesh.polygons[len(smoothing)].loop_start
            initial = array('f', [0.0]) * len(values)
            layer.uv.foreach_get("vector", initial)
            values[first:] = initial[first:]
        layer.uv.foreach_set("vector", values)
    for f, smooth in zip(mesh.polygons, smoothing):
        f.use_smooth = smooth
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
