# SPDX-License-Identifier: GPL-3.0-or-later
"""Read a mesh without flushing edit mode. Only link a fully checked result."""

from contextlib import contextmanager
import json
from types import SimpleNamespace

import bmesh
import bpy
from mathutils import Vector

from .fillet import bevel
from .reduction import reduce
from .subdivision import refine


def _pair(edge):
    return tuple(sorted(edge.vertices))


@contextmanager
def _mesh(obj):
    if obj.mode != 'EDIT':
        yield obj.data
        return
    # A copy also protects selection history and unsaved edit-mode coordinates.
    bm = bmesh.from_edit_mesh(obj.data).copy()
    disposable = bpy.data.meshes.new("Meldor edit snapshot")
    try:
        bm.to_mesh(disposable)
        yield disposable
    finally:
        bm.free()
        bpy.data.meshes.remove(disposable)


def _snapshot(obj, context, *, group=False, corner_normals=False, collapse=False):
    if obj is None or obj.type != 'MESH' or obj.mode not in {'OBJECT', 'EDIT'}:
        raise ValueError("Choose a mesh in Object or Edit Mode")
    if context.scene.library or context.view_layer.objects.get(obj.name) != obj:
        raise ValueError("Choose an object in the current local scene")
    context.view_layer.update()
    with _mesh(obj) as mesh:
        if not mesh.polygons or any(e.is_loose for e in mesh.edges):
            raise ValueError("Use a surface mesh without wire edges")
        faces = [list(p.vertices) for p in mesh.polygons]
        if len({i for f in faces for i in f}) != len(mesh.vertices):
            raise ValueError("Remove isolated vertices before changing the topology")
        if collapse and len(mesh.uv_layers) > 2:
            raise ValueError("Reduce supports at most two UV maps")
        if not collapse and len(mesh.uv_layers) > 1:
            raise ValueError("Use one UV map per mesh for this operation")
        layers = mesh.uv_layers
        layer, extra = layers if len(layers) == 2 else (layers.active, None)
        roles = tuple((uv.active, uv.active_render, uv.active_clone) for uv in layers)

        def coordinates(uv):
            if uv is None:
                return None
            return [[tuple(uv.uv[i].vector) for i in face.loop_indices] for face in mesh.polygons]

        slots = [slot.material for slot in obj.material_slots]
        # A partial face assignment can leave unpainted faces in an empty slot.
        if any(m is None for m in slots) and not (
                collapse and any(m and m.get("meldor_face_image_sha256") for m in slots)):
            raise ValueError("Remove empty material slots")
        if mesh.shape_keys or obj.data.shape_keys or mesh.color_attributes or (obj.vertex_groups and (not group or len(obj.vertex_groups) > 1)):
            raise ValueError("Use an unrigged mesh without shape keys, groups or color attributes")
        normals = None
        if mesh.has_custom_normals:
            if not corner_normals or obj.mode != 'OBJECT':
                raise ValueError("Custom normals require Collapse in Object Mode")
            vectors = [tuple(n.vector) for n in mesh.corner_normals]
            if len(vectors) != len(mesh.loops):
                raise ValueError("Missing custom normals")
            normals = [vectors[p.loop_start:p.loop_start + p.loop_total] for p in mesh.polygons]
        ce = mesh.attributes.get("crease_edge")
        cv = mesh.attributes.get("crease_vert")
        weights = None
        if obj.vertex_groups:
            weights = [next((w.weight for w in v.groups if w.group == 0), 0.0) for v in mesh.vertices]
        return SimpleNamespace(
            weights=weights, ctx=context, obj=obj, matrix=obj.matrix_world.copy(), slots=slots,
            vertices=[tuple(v.co) for v in mesh.vertices], faces=faces, normals=normals,
            edges=[_pair(e) for e in mesh.edges],
            selected_edges=[_pair(e) for e in mesh.edges if e.select and not e.hide],
            selected_points=[v.index for v in mesh.vertices if v.select and not v.hide],
            selected_faces=[p.index for p in mesh.polygons if p.select and not p.hide],
            smooth=[p.use_smooth for p in mesh.polygons],
            materials=[p.material_index for p in mesh.polygons] if slots else None,
            seams=[_pair(e) for e in mesh.edges if e.use_seam],
            sharp=[_pair(e) for e in mesh.edges if e.use_edge_sharp],
            creases=[] if ce is None else [
                (*_pair(e), ce.data[e.index].value) for e in mesh.edges if ce.data[e.index].value],
            corners=[] if cv is None else [(d.index, cv.data[d.index].value)
                                           for d in mesh.vertices if cv.data[d.index].value],
            uv_name=layer.name if layer else None,
            uvs=coordinates(layer), extra_uvs=coordinates(extra),
            extra_uv_name=extra.name if extra else None, uv_roles=roles,
        )


def _fill_mesh(mesh, source, data, smooth, materials):
    """Populate the final mesh and the temporary review mesh identically."""
    mesh.from_pydata(data["vertices"], [], data["faces"])
    if mesh.validate(clean_customdata=False):
        raise ValueError("The mesh would need corrections after conversion")
    for mat in materials:
        mesh.materials.append(mat)
    layer = mesh.uv_layers.new(name=source.uv_name, do_init=False) if source.uv_name else None
    for face, vertices, sm in zip(mesh.polygons, data["faces"], smooth, strict=True):
        if list(face.vertices) != list(vertices):
            raise ValueError("Corner order changed during conversion")
        face.use_smooth = sm
        if source.slots:
            index = data["materials"][face.index]
            if not 0 <= index < len(source.slots):
                raise ValueError("A material slot is missing")
            face.material_index = index
        if layer:
            for i, uv in zip(face.loop_indices, data["uvs"][face.index], strict=True):
                layer.uv[i].vector = uv
    if source.extra_uv_name:
        extra = mesh.uv_layers.new(name=source.extra_uv_name, do_init=False)
        for face, row in zip(mesh.polygons, data["extra_uvs"], strict=True):
            for i, uv in zip(face.loop_indices, row, strict=True):
                extra.uv[i].vector = uv
        for uv, flags in zip(mesh.uv_layers, source.uv_roles, strict=True):
            for flag, enabled in zip(("active", "active_render", "active_clone"), flags):
                if enabled:
                    setattr(uv, flag, True)
    edges = {_pair(e): e.index for e in mesh.edges}
    for key, field in (("seams", "use_seam"), ("sharp", "use_edge_sharp")):
        for pair in data.get(key, ()):
            setattr(mesh.edges[edges[tuple(sorted(pair))]], field, True)
    if data.get("creases"):
        ce = mesh.attributes.new(name="crease_edge", type='FLOAT', domain='EDGE')
        for a, b, value in data["creases"]:
            ce.data[edges[tuple(sorted((a, b)))]].value = value
    if data.get("corners"):
        cv = mesh.attributes.new(name="crease_vert", type='FLOAT', domain='POINT')
        for index, value in data["corners"]:
            cv.data[index].value = value
    if data.get("normals") is not None:
        from array import array
        from .weighted_object import store_corner_normals
        vectors = array('f', (c for face in data["normals"] for n in face for c in n))
        store_corner_normals(mesh, vectors)
    else:
        mesh.update()
    mesh.calc_loop_triangles()


def _transfer_face_uv(original, result):
    # Never mark a hand-edited layer as safe to overwrite.
    from array import array
    from hashlib import sha256

    name = original.get("meldor_face_uv")
    if not isinstance(name, str) or name not in original.uv_layers or name not in result.uv_layers:
        return

    def stamp(mesh):
        coords = array('f', [0]) * (2 * len(mesh.loops))
        mesh.uv_layers[name].uv.foreach_get("vector", coords)
        return sha256(coords).hexdigest()

    if original.get("meldor_face_uv_stamp") == stamp(original):
        result["meldor_face_uv"] = name
        result["meldor_face_uv_stamp"] = stamp(result)


def _finish(source, data, smooth, operation, beside):
    title = source.obj.name + " · " + operation
    mesh = bpy.data.meshes.new(title)
    result = None
    try:
        _fill_mesh(mesh, source, data, smooth, source.slots)
        if operation == "Reduce" and source.obj.mode == 'OBJECT':
            _transfer_face_uv(source.obj.data, mesh)
        result = bpy.data.objects.new(title, mesh)
        if source.weights is not None:
            group = result.vertex_groups.new(name=source.obj.vertex_groups[0].name)
            for i, weight in enumerate(data["weights"]):
                if weight:
                    group.add([i], weight, 'REPLACE')
        transform = source.matrix.copy()
        if beside:
            right = max((transform @ Vector(v)).x for v in source.vertices)
            left = min((transform @ v.co).x for v in mesh.vertices)
            width = right - min((transform @ Vector(v)).x for v in source.vertices)
            transform.translation.x += right - left + max(width * 0.1, 0.01)
        result.matrix_world = transform
        result["meldor_report"] = json.dumps({
            "operation": operation, "source": source.obj.name, "faces": len(mesh.polygons),
            "triangles_before": sum(len(f) - 2 for f in source.faces),
            "triangles": len(mesh.loop_triangles), "report": data["report"],
        }, allow_nan=False, separators=(",", ":"))
        source.ctx.scene.collection.objects.link(result)
        source.ctx.view_layer.update()
        return result
    except Exception:
        if result is not None:
            bpy.data.objects.remove(result, do_unlink=True)
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)
        raise


def mesh_report(obj):
    """Read the operation report saved on a new mesh object."""
    return json.loads(obj["meldor_report"])


def _no_creases(src):
    if src.creases or src.corners:
        raise ValueError("This operation cannot preserve crease weights")


def bevel_object(obj, *, context=None, beside=False, **options):
    """Bevel explicit elements, the active edit selection or all edges in Object Mode."""
    src, data, smooth = _bevel_data(obj, context or bpy.context, **options)
    return _finish(src, data, smooth, "Bevel", beside)


def _bevel_data(obj, context, **options):
    """Compute once without linking any preview objects into a scene."""
    src = _snapshot(obj, context)
    _no_creases(src)
    if not {"points", "edges", "face_selection"}.intersection(options):
        if obj.mode == 'EDIT':
            vertex, edge, face = src.ctx.tool_settings.mesh_select_mode
            if edge:
                options["edges"] = src.selected_edges
            elif face:
                options["face_selection"] = src.selected_faces
            elif vertex:
                options["points"] = src.selected_points
        else:
            options["edges"] = src.edges
    material = options.get("material")
    if material is not None and not 0 <= material < len(src.slots):
        raise ValueError("Choose a material slot on the source mesh")
    data = bevel(src.vertices, src.faces, uvs=src.uvs, materials=src.materials,
                 seams=src.seams, sharp=src.sharp, **options)
    smooth = [src.smooth[i] if i is not None else True for i in data["face_origins"]]
    return src, data, smooth


def reduce_object(obj, *, context=None, beside=False, protect_selection=False, **options):
    """Reduce a base mesh. The lod method returns a pair of distance variants."""
    if options.get("mode") == "auto":
        from .adaptive import auto_reduce
        if beside or protect_selection:
            raise ValueError("Automatic reduction uses the original transform in Object Mode")
        del options["mode"]
        return auto_reduce(obj, context=context, **options)
    if options.get("mode") == "lod":
        from .mesh_lod import lod_object
        if beside or protect_selection or set(options) - {"mode", "medium", "far"}:
            raise ValueError("Distance levels use the original transform and two ratios")
        del options["mode"]
        return lod_object(obj, context=context, **options)
    collapse = options.get("mode", "collapse") == "collapse"
    src = _snapshot(obj, context or bpy.context, group=True, corner_normals=collapse,
                    collapse=collapse and obj is not None and obj.mode == 'OBJECT')
    _no_creases(src)
    if protect_selection:
        if obj.mode != 'EDIT' or not src.selected_points:
            raise ValueError("Select the elements to protect in Edit Mode")
        options["pins"] = sorted(set(options.get("pins", ())) | set(src.selected_points))
        protected = {tuple(sorted(edge)) for edge in options.get("protected_edges", ())}
        options["protected_edges"] = sorted(protected | set(src.selected_edges))
    return _reduced(src, beside, "Reduce", options)


def _reduction_data(src, options):
    """Run the existing reduction kernel without creating an object."""
    if src.weights is not None:
        if "weights" in options:
            raise ValueError("Specify either vertex weights or one source vertex group")
        options["weights"] = src.weights

    def run(uvs):
        return reduce(src.vertices, src.faces, uvs=uvs, normals=src.normals, materials=src.materials,
                      seams=src.seams, sharp=src.sharp, **options)

    data = run(src.uvs)
    if src.extra_uvs is not None:
        # UV seams can change which edges collapse. Only pair identical results.
        second = run(src.extra_uvs)
        if data.keys() != second.keys() or any(
                data[k] != second[k] for k in data if k not in {"uvs", "report"}):
            raise ValueError("UV maps give different reductions")
        data["extra_uvs"] = second["uvs"]
    smooth = [all(src.smooth[i] for i in sources) for sources in data["face_sources"]]
    return data, smooth


def _reduced(src, beside, operation, options):
    data, smooth = _reduction_data(src, options)
    return _finish(src, data, smooth, operation, beside)


def subdivide_object(obj, *, context=None, beside=False, **options):
    """Refine a base mesh, retaining face materials, UVs, creases and edge marks."""
    src = _snapshot(obj, context or bpy.context)
    data = refine(src.vertices, src.faces, uvs=src.uvs, creases=src.creases,
                  corners=src.corners, seams=src.seams, sharp=src.sharp, **options)
    sources = data["face_source"]
    if src.slots:
        data["materials"] = [src.materials[i] for i in sources]
    smooth = [src.smooth[i] for i in sources]
    return _finish(src, data, smooth, "Subdivision", beside)
