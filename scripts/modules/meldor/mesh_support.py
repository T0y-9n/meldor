# SPDX-License-Identifier: GPL-3.0-or-later
import math
from array import array
from struct import pack

import bpy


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


def _corner_indices(mesh, attribute, field, values):
    # Read the packed corner buffer in loop order when Blender exposes it.
    attr = mesh.attributes.get(attribute)
    if (attr is not None and attr.domain == "CORNER" and attr.data_type == "INT"
            and len(attr.data) == len(values) and not mesh.is_editmode):
        attr.data.foreach_get("value", values)
    else:
        mesh.loops.foreach_get(field, values)


def _indexed_planar(mesh, count):
    import sys
    from .dispatch import uv_vectors

    nv, nf, nc = len(mesh.vertices), len(mesh.polygons), len(mesh.loops)
    if not count:
        return array("f", [0.0]) * (2 * nc), None
    xyz = array("f", [0.0]) * (3 * nv)
    normals = array("f", [0.0]) * (3 * nf)
    starts = array("i", [0]) * nf
    corners = array("i", [0]) * nc
    mesh.vertices.foreach_get("co", xyz)
    mesh.polygons.foreach_get("normal", normals)
    mesh.polygons.foreach_get("loop_start", starts)
    _corner_indices(mesh, ".corner_vert", "vertex_index", corners)
    starts.append(nc)
    end = starts[count]
    if sys.byteorder != "little":
        for values in (xyz, normals, starts, corners):
            values.byteswap()
    payload = b"".join((pack("<III", nv, count, end), xyz,
                        memoryview(normals)[:3 * count], memoryview(starts)[:count + 1],
                        memoryview(corners)[:end]))
    uv = uv_vectors("uv_indexed 2", payload, end)
    if end < nc:
        uv.extend(array("f", [0.0]) * (2 * (nc - end)))
    # Reuse little-endian buffers for the whole mesh even on a partial projection.
    return uv, (xyz, starts, corners)


_CURVED_FINISH = {"wide": 0, "narrow": 1, "panorama": 2, "armor": 3}


def _indexed_curved(mesh, kind):
    import sys
    from .dispatch import uv_vectors

    nv, nf, nc = len(mesh.vertices), len(mesh.polygons), len(mesh.loops)
    xyz = array("f", [0.0]) * (3 * nv)
    center_xyz = array("f", [0.0]) * (3 * nf)
    starts = array("i", [0]) * nf
    corners = array("i", [0]) * nc
    mesh.vertices.foreach_get("co", xyz)
    mesh.polygons.foreach_get("center", center_xyz)
    mesh.polygons.foreach_get("loop_start", starts)
    starts.append(nc)
    _corner_indices(mesh, ".corner_vert", "vertex_index", corners)

    # Keep the platform's atan2 and ties-to-even rounding at the input boundary.
    angles = array("d", map(math.atan2, xyz[1::3], xyz[0::3]))
    centers = array("d", map(math.atan2, center_xyz[1::3], center_xyz[0::3]))
    span = max(angles) - min(angles)
    z = xyz[2::3]
    height = max(z) - min(z)
    if not span or not height:
        raise ZeroDivisionError("float division by zero")
    repeats = max(1, round(max(xyz[0::3]) * span / height)) if kind == 3 else 1
    if sys.byteorder != "little":
        for buf in (xyz, starts, corners, angles, centers):
            buf.byteswap()
    payload = b"".join((pack("<IIIId", kind, nv, nf, nc, repeats),
                        xyz, starts, corners, angles, centers))
    return uv_vectors("uv_curved_indexed 1", payload, nc), (xyz, starts, corners)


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
    from .dispatch import UV_BATCH_CORNERS, uv_vectors

    if (finish in _CURVED_FINISH and not use_explicit_uv and not mesh.is_editmode
            and 0 < len(mesh.loops) <= UV_BATCH_CORNERS
            and 0 < len(mesh.vertices) <= UV_BATCH_CORNERS):
        from itertools import islice
        faces = list(islice(faces, len(mesh.polygons)))
        if len(faces) == len(mesh.polygons) and all(flag is True for flag in faces):
            values, geometry = _indexed_curved(mesh, _CURVED_FINISH[finish])
            return _commit_uv_and_edges(mesh, values, faces, geometry)

    if angular:
        angles = [math.atan2(v.co.y, v.co.x) for v in mesh.vertices]
        span = max(angles) - min(angles)
    # Mixed projections and oversized requests still use the streaming batches.
    if (not angular and not use_explicit_uv and 0 < len(mesh.loops) <= UV_BATCH_CORNERS
            and 0 < len(mesh.vertices) <= UV_BATCH_CORNERS):
        from itertools import islice
        smoothing = list(islice(faces, len(mesh.polygons)))
        values, geometry = _indexed_planar(mesh, len(smoothing))
        return _commit_uv_and_edges(mesh, values, smoothing, geometry)

    axes = list(zip(*[tuple(v.co) for v in mesh.vertices]))
    low = list(map(min, axes))
    size = [max(vals) - mn for vals, mn in zip(axes, low)]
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
    return _commit_uv_and_edges(mesh, values, smoothing)


def _read_sharp(mesh):
    previous = bytearray(len(mesh.edges))
    attr = mesh.attributes.get("sharp_edge")
    if attr is not None:
        if attr.domain != "EDGE" or attr.data_type != "BOOLEAN" or len(attr.data) != len(previous):
            raise ValueError("Invalid sharp_edge attribute")
        attr.data.foreach_get("value", memoryview(previous).cast("?"))
    return previous


def _edge_normals(mesh):
    # Polygon.normal returns +Z for a zero normal. Edit-mode sharp selection
    # uses the zero vector instead. Never change the UV projection's input.
    normals = array("f", [0.0]) * (3 * len(mesh.polygons))
    mesh.polygons.foreach_get("normal", normals)
    areas = array("f", [0.0]) * len(mesh.polygons)
    mesh.polygons.foreach_get("area", areas)
    for face, area in enumerate(areas):
        if area == 0.0:
            i = 3 * face
            normals[i] = normals[i + 1] = normals[i + 2] = 0.0
    return normals


def _edge_sharp_mask(mesh, smoothing, geometry, previous):
    import sys
    from .dispatch import UV_BATCH_CORNERS, binary_query

    ne, nf, nc = len(mesh.edges), len(mesh.polygons), len(mesh.loops)
    if not ne or not nf or max(ne, nc) > UV_BATCH_CORNERS:
        return None, None
    # Leave other input types to Blender's own property conversion.
    if not all(type(value) is bool for value in smoothing):
        return None, None
    flags = array("b", smoothing)
    if len(flags) < nf:
        existing = array("b", [0]) * nf
        mesh.polygons.foreach_get("use_smooth", existing)
        existing[:len(flags)] = flags
        flags = existing
    nv = len(mesh.vertices)
    if geometry is None:
        starts = array("i", [0]) * nf
        mesh.polygons.foreach_get("loop_start", starts)
        starts.append(nc)
        if sys.byteorder != "little":
            starts.byteswap()
        if nv <= UV_BATCH_CORNERS:
            xyz = array("f", [0.0]) * (3 * nv)
            corners = array("i", [0]) * nc
            mesh.vertices.foreach_get("co", xyz)
            _corner_indices(mesh, ".corner_vert", "vertex_index", corners)
            if sys.byteorder != "little":
                xyz.byteswap()
                corners.byteswap()
    else:
        xyz, starts, corners = geometry
    edges = array("i", [0]) * nc
    _corner_indices(mesh, ".corner_edge", "edge_index", edges)
    if sys.byteorder != "little":
        edges.byteswap()
    if nv <= UV_BATCH_CORNERS:
        payload = b"".join((pack("<IIII", ne, nf, nc, nv), starts, edges, flags, xyz, corners, previous))
        reply = binary_query("uv_edge_geometry 1", payload)
    else:
        # Loose vertices can exceed the batch limit even when all faces fit.
        normals = _edge_normals(mesh)
        if sys.byteorder != "little":
            normals.byteswap()
        payload = b"".join((pack("<III", ne, nf, nc), starts, edges, flags, normals, previous))
        reply = binary_query("uv_edge_faces 2", payload)
    if not isinstance(reply, str) or len(reply) != ne or reply.strip("01"):
        raise RuntimeError("Invalid UV edge mask")
    sharp = reply.encode("ascii").translate(bytes.maketrans(b"01", b"\x00\x01"))
    if previous != sharp and 1 in previous and any(a > b for a, b in zip(previous, sharp)):
        raise RuntimeError("Invalid UV edge mask: existing sharp edge cleared")
    return flags, sharp


def _fallback_sharp(mesh, previous, normals):
    # Outside the batch limit, or after Blender converted non-Boolean face values.
    # Only a pair of smooth faces can leave an unmarked edge smooth.
    first = array("i", [-1]) * len(mesh.edges)
    sharp = bytearray(b"\x01") * len(mesh.edges)
    # Match the f32 products, additions and cutoff used by the native operation.
    threshold = array("f", [0.8525245])[0]
    dot = array("f", [0.0]) * 3
    polygons, loops = mesh.polygons, mesh.loops
    for face in polygons:
        for corner in face.loop_indices:
            edge = loops[corner].edge_index
            other = first[edge]
            if other == -1:
                first[edge] = face.index
                continue
            if other >= 0 and not previous[edge] and face.use_smooth and polygons[other].use_smooth:
                a, b = 3 * face.index, 3 * other
                dot[0] = normals[a] * normals[b]
                dot[1] = normals[a + 1] * normals[b + 1]
                dot[2] = normals[a + 2] * normals[b + 2]
                dot[0] += dot[1]
                dot[0] += dot[2]
                sharp[edge] = dot[0] < threshold
            else:
                sharp[edge] = 1
            first[edge] = -2
    return sharp


def _write_sharp(mesh, sharp):
    attr = mesh.attributes.get("sharp_edge")
    if attr is None:
        # Only reached when at least one edge needs a new mark.
        mesh.edges[sharp.index(1)].use_edge_sharp = True
        attr = mesh.attributes["sharp_edge"]
    attr.data.foreach_set("value", memoryview(sharp).cast("?"))


def _write_smoothing(mesh, flags):
    """Write a complete use_smooth mask through Blender's inverse face attribute."""
    faces = mesh.polygons
    if mesh.is_editmode or len(flags) != len(faces) or getattr(flags, "typecode", None) != "b":
        faces.foreach_set("use_smooth", flags)
        return
    if not flags:
        return

    raw = flags.tobytes()
    if raw.count(0) + raw.count(1) != len(raw):
        faces.foreach_set("use_smooth", flags)
        return

    attr = mesh.attributes.get("sharp_face")
    if attr is None:
        # An absent sharp_face means every face is smooth. Let Blender create
        # the built-in attribute only when a flat face is actually needed.
        first_flat = raw.find(b"\x00")
        if first_flat < 0:
            return
        faces[first_flat].use_smooth = False
        attr = mesh.attributes.get("sharp_face")

    if (attr is None or attr.domain != "FACE" or attr.data_type != "BOOLEAN"
            or len(attr.data) != len(faces)):
        faces.foreach_set("use_smooth", flags)
        return

    # Preserve an existing attribute even when all its values become false.
    # RNA's Boolean buffer fast path expects '?' rather than a signed byte.
    sharp = raw.translate(bytes.maketrans(b"\x00\x01", b"\x01\x00"))
    attr.data.foreach_set("value", memoryview(sharp).cast("?"))


def _commit_uv_and_edges(mesh, values, smoothing, geometry=None):
    previous = _read_sharp(mesh)
    flags, sharp = _edge_sharp_mask(mesh, smoothing, geometry, previous)
    # Defer mesh changes until every planar face has been accepted.
    layer = mesh.uv_layers.new(name="UVMap")
    if values:
        if len(smoothing) < len(mesh.polygons):
            first = 2 * mesh.polygons[len(smoothing)].loop_start
            initial = array('f', [0.0]) * len(values)
            layer.uv.foreach_get("vector", initial)
            values[first:] = initial[first:]
        layer.uv.foreach_set("vector", values)
    if flags is None:
        for f, smooth in zip(mesh.polygons, smoothing):
            f.use_smooth = smooth
    elif smoothing:
        _write_smoothing(mesh, flags)
    if sharp is None:
        sharp = _fallback_sharp(mesh, previous, _edge_normals(mesh))
    if sharp != previous:
        _write_sharp(mesh, sharp)
    mesh.update()
