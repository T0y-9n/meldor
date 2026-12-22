# SPDX-License-Identifier: GPL-3.0-or-later
"""Apply UV results to an independent copy of an Object Mode mesh.

Package entry point: from .uv_object import uv_object
"""

from array import array
from collections.abc import Sequence
import math

import bpy

from . import parts, uv_packing


def _edge_key(a, b):
    return (min(a, b), max(a, b))


def _finite_point(values, size, label):
    if not isinstance(values, Sequence) or len(values) != size:
        raise ValueError(f"Invalid {label}")
    for value in values:
        if type(value) not in (int, float) or not -3.4028234663852886e38 <= value <= 3.4028234663852886e38:
            raise ValueError(f"Non-finite or out-of-range {label}")
    return tuple(values)


def _prepare_source(obj, context, options):
    if not isinstance(obj, bpy.types.Object) or obj.type != 'MESH' or obj.data is None:
        raise ValueError("A mesh object is required")
    if context.mode != 'OBJECT' or obj.mode != 'OBJECT' or obj.data.is_editmode:
        raise ValueError("UV processing requires Object Mode")
    if context.scene is None or context.view_layer.objects.get(obj.name) != obj:
        raise ValueError("The source must be in the current view layer")
    collection = context.scene.collection
    if not collection.is_editable:
        raise ValueError("The current scene cannot receive a new object")
    if any(key in options for key in ("uvs", "seams", "pins")):
        raise ValueError("UVs, seams and pins come from the source mesh")

    mesh = obj.data
    if len(mesh.polygons) == 0:
        raise ValueError("The source mesh has no faces")
    if (len(mesh.vertices) > uv_packing._MAX_VERTICES
            or len(mesh.loops) > uv_packing._MAX_CORNERS
            or len(mesh.polygons) > uv_packing._MAX_FACES
            or len(mesh.loops) - 2 * len(mesh.polygons) > uv_packing._MAX_TRIANGLES):
        raise ValueError("The source mesh exceeds the UV input limits")
    layer = mesh.uv_layers.active
    if layer is None and options.get("mode") == "pack":
        raise ValueError("Pack mode requires an active UV layer")
    return mesh, layer, collection


def _world_vertices(obj, mesh, scene):
    matrix = obj.matrix_world
    if not all(math.isfinite(value) for row in matrix for value in row):
        raise ValueError("The object transform must be finite")
    linear = matrix.to_3x3()
    determinant = linear.determinant()
    unit_scale = float(scene.unit_settings.scale_length)
    if not math.isfinite(determinant) or determinant == 0:
        raise ValueError("The object transform must have a finite, nonzero scale")
    if not math.isfinite(unit_scale) or unit_scale <= 0:
        raise ValueError("The scene unit scale must be finite and positive")

    # Work in world directions and metres while retaining the original mesh
    # coordinates on the copy. Translation does not affect UV geometry.
    rows = tuple(tuple(row) for row in linear)
    vertices = []
    for vertex in mesh.vertices:
        point = _finite_point(tuple(vertex.co), 3, "vertex coordinate")
        vertices.append(tuple(unit_scale * sum(a * b for a, b in zip(row, point))
                              for row in rows))
    return vertices


def _mesh_faces(mesh):
    loop_rows = [tuple(face.loop_indices) for face in mesh.polygons]
    if any(not 3 <= len(row) <= uv_packing._MAX_FACE_SIZE for row in loop_rows):
        raise ValueError("The source contains an unsupported face size")
    loop_indices = [i for row in loop_rows for i in row]
    if (len(loop_indices) != len(mesh.loops) or len(set(loop_indices)) != len(mesh.loops)
            or any(not 0 <= i < len(mesh.loops) for i in loop_indices)):
        raise ValueError("The mesh has an invalid face-corner layout")
    faces = [tuple(mesh.loops[i].vertex_index for i in row) for row in loop_rows]
    edges = {}
    for i in loop_indices:
        index = mesh.loops[i].edge_index
        if not 0 <= index < len(mesh.edges):
            raise ValueError("A face corner references a missing edge")
        key = _edge_key(*mesh.edges[index].vertices)
        if key in edges and edges[key] != index:
            raise ValueError("The mesh has ambiguous face edges")
        edges[key] = index
    return faces, loop_rows, edges


def _read_uvs(mesh, layer, loop_rows):
    if layer is None:
        return None, []
    # The legacy pin getter reads without instantiating an absent pin layer.
    # The modern pin collection uses an optional per-corner Boolean attribute.
    legacy = getattr(layer, "data", ())
    if len(legacy) == len(mesh.loops):
        uv_rows = [[_finite_point(tuple(legacy[i].uv), 2, "input UV") for i in row]
                   for row in loop_rows]
        pins = [corner for corner, i in enumerate(i for row in loop_rows for i in row)
                if legacy[i].pin_uv]
        return uv_rows, pins

    coords = layer.uv
    pin_attr = mesh.attributes.get(".pn." + layer.name)
    if len(coords) != len(mesh.loops) or (pin_attr is not None
            and (pin_attr.domain != 'CORNER' or pin_attr.data_type != 'BOOLEAN'
                 or len(pin_attr.data) != len(mesh.loops))):
        raise ValueError("The active UV layer has an invalid corner layout")
    uv_rows = [[_finite_point(tuple(coords[i].vector), 2, "input UV") for i in row]
               for row in loop_rows]
    pins = [corner for corner, i in enumerate(i for row in loop_rows for i in row)
            if pin_attr is not None and pin_attr.data[i].value]
    return uv_rows, pins


def _checked_result(result, loop_rows, edges, uvs, pins, keep_pin_positions):
    if not isinstance(result, dict) or result.get("status") not in ("done", "partial"):
        raise ValueError("The UV computation returned an invalid result")
    report = result.get("report")
    if not isinstance(report, dict) or report.get("finite") is not True:
        raise ValueError("The UV computation did not return a finite result")
    rows = result.get("uvs")
    if not isinstance(rows, Sequence) or len(rows) != len(loop_rows):
        raise ValueError("The UV result changed the face count")

    flat = array('f', [0.0]) * (2 * sum(map(len, loop_rows)))
    fixed = set(pins) if keep_pin_positions else set()
    corner = 0
    for f, indices in enumerate(loop_rows):
        row = rows[f]
        if not isinstance(row, Sequence) or len(row) != len(indices):
            raise ValueError("The UV result changed a corner count")
        for j, i in enumerate(indices):
            u, v = _finite_point(row[j], 2, "output UV")
            flat[2 * i], flat[2 * i + 1] = u, v
            if corner in fixed and (flat[2 * i], flat[2 * i + 1]) != uvs[f][j]:
                raise ValueError("The UV computation moved a pinned corner")
            corner += 1

    added = result.get("added_seams")
    if not isinstance(added, Sequence) or isinstance(added, (str, bytes)) or len(added) > len(edges):
        raise ValueError("The UV result has an invalid seam list")
    seam_indices = set()
    for edge in added:
        if (not isinstance(edge, Sequence) or len(edge) != 2
                or any(type(i) is not int for i in edge)):
            raise ValueError("The UV result contains an invalid seam")
        index = edges.get(_edge_key(*edge))
        if index is None or index in seam_indices:
            raise ValueError("The UV result contains a missing or duplicate seam edge")
        seam_indices.add(index)
    return flat, seam_indices


def _apply_uv(mesh, active_name, flat, seam_indices, new_uv=None):
    if active_name is None or new_uv is not None:
        layer = mesh.uv_layers.new(name=new_uv or "UVMap", do_init=False)
        if new_uv is not None and (not layer or layer.name != new_uv):
            raise ValueError("The requested UV map could not be created")
    else:
        layer = mesh.uv_layers.get(active_name)
    if layer is None or len(layer.uv) * 2 != len(flat):
        raise ValueError("The copied UV layer has an invalid corner layout")
    # Mesh.copy preserves per-layer pins and UV selection.
    layer.uv.foreach_set("vector", flat)
    for index in seam_indices:
        mesh.edges[index].use_seam = True
    mesh.update()


def _publish(obj, mesh, collection, active_name, flat, seam_indices, layer, new_uv=None):
    copied_mesh = new_obj = None
    try:
        copied_mesh = mesh.copy()
        _apply_uv(copied_mesh, active_name, flat, seam_indices, new_uv)
        new_obj = obj.copy()
        new_obj.data = copied_mesh
        new_obj.name = f"{obj.name} UV"
        # The independent copy must not claim membership in the source assembly.
        if parts.ID in new_obj:
            for attr in (parts.ID, parts.PART, parts.PROTOTYPE):
                if attr in new_obj:
                    del new_obj[attr]
        collection.objects.link(new_obj)
        layer.update()
        if layer.objects.get(new_obj.name) != new_obj:
            raise ValueError("The UV result is unavailable in the active view layer")
    except BaseException:
        try:
            if new_obj is not None:
                bpy.data.objects.remove(new_obj, do_unlink=True)
        finally:
            if copied_mesh is not None:
                bpy.data.meshes.remove(copied_mesh, do_unlink=True)
        raise
    return new_obj


def _layout(obj, mesh, layer, scene, options):
    """Measure and validate a layout before creating or changing a copy."""
    vertices = _world_vertices(obj, mesh, scene)
    faces, loop_rows, edges = _mesh_faces(mesh)
    uvs, pins = _read_uvs(mesh, layer, loop_rows)
    # Loose edges do not participate in UVs and keep their copied seam flags.
    seams = [edge for edge, index in edges.items() if mesh.edges[index].use_seam]
    result = uv_packing.pack_uv(vertices, faces, uvs=uvs, seams=seams, pins=pins, **options)
    keep_pin_positions = options.get("mode") == "unwrap" or options.get("lock_pinned", True)
    flat, seam_indices = _checked_result(result, loop_rows, edges, uvs, pins, keep_pin_positions)
    return result, flat, seam_indices


def uv_object(obj, *, context=None, new_uv=None, **options):
    """Return (new object, UV result) for a base mesh in Object Mode.

    Set new_uv to a free name for a separate bake map on the copy. The
    source UV maps and their pin flags do not constrain this new layout.
    A partial result is published as a new object so callers can inspect it.
    Pin flags are copied. Pin coordinates stay fixed in unwrap mode and
    whenever lock_pinned is enabled. The caller controls the selection.
    """
    context = bpy.context if context is None else context
    try:
        context.view_layer.update()
        mesh, layer, collection = _prepare_source(obj, context, options)
        if new_uv is not None:
            if (not isinstance(new_uv, str) or not new_uv.strip() or "\0" in new_uv
                    or len(new_uv.encode("utf-8")) > 63 or mesh.attributes.get(new_uv) is not None
                    or len(mesh.uv_layers) >= 8 or options.get("mode") == "pack"):
                raise ValueError("Use a free UV name for a new layout, not Pack mode")
            layer = None
        active_name = layer.name if layer is not None else None
        result, flat, seam_indices = _layout(obj, mesh, layer, context.scene, options)
        new_obj = _publish(obj, mesh, collection, active_name, flat, seam_indices, context.view_layer, new_uv)
    except (AttributeError, OverflowError, ReferenceError, RuntimeError, TypeError) as exc:
        raise ValueError(f"UV object processing failed: {exc}") from exc
    return new_obj, result
