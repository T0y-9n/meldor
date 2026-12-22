# SPDX-License-Identifier: GPL-3.0-or-later
"""Apply weighted corner normals to an independent mesh copy."""

from array import array
import math

import bmesh
import bpy

from . import weighting


_FACE_STRENGTH = "__mod_weightednormals_faceweight"
_CUSTOM_NORMAL = "custom_normal"
_MESH_OPTIONS = {"sharp_edges", "flat_faces", "face_strength", "selected_faces"}


def _text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def _check_size(vertices, faces, corners):
    if (not 3 <= vertices <= weighting._MAX_VERTICES
            or not 1 <= faces <= weighting._MAX_FACES or corners > weighting._MAX_CORNERS):
        raise ValueError(_text("Mesh is empty or exceeds the normal calculation limits",
                               "メッシュが空か、法線計算の上限を超えています"))


def _geometry(mesh, selected_only):
    _check_size(len(mesh.vertices), len(mesh.polygons), len(mesh.loops))
    positions = [tuple(vertex.co) for vertex in mesh.vertices]
    faces, loops, starts = [], [], [0]
    flat, selected = [], []
    seen = bytearray(len(mesh.loops))
    used_edges = set()
    for index, polygon in enumerate(mesh.polygons):
        row = tuple(polygon.loop_indices)
        if len(row) > weighting._MAX_FACE:
            raise ValueError(_text("A face has too many corners", "角の数が上限を超えた面があります"))
        face = []
        for loop_index in row:
            if not 0 <= loop_index < len(seen) or seen[loop_index]:
                raise ValueError(_text("Invalid mesh corner order", "メッシュの面と角の対応が不正です"))
            seen[loop_index] = 1
            loop = mesh.loops[loop_index]
            if not 0 <= loop.edge_index < len(mesh.edges):
                raise ValueError(_text("A mesh corner has no valid edge", "メッシュの角に対応する辺が不正です"))
            face.append(loop.vertex_index)
            used_edges.add(loop.edge_index)
        faces.append(tuple(face))
        loops.extend(row)
        starts.append(len(loops))
        flat.append(not polygon.use_smooth)
        if selected_only and polygon.select and not polygon.hide:
            selected.append(index)
    if len(loops) != len(seen):
        raise ValueError(_text("Incomplete mesh corner order", "メッシュの面と角の対応が不足しています"))
    sharp = [tuple(mesh.edges[i].vertices) for i in sorted(used_edges)
             if mesh.edges[i].use_edge_sharp]
    settings = dict(sharp_edges=sharp, flat_faces=flat,
                    selected_faces=selected if selected_only else None)
    return positions, faces, loops, starts, settings


def _strength(mesh):
    attribute = mesh.attributes.get(_FACE_STRENGTH)
    if attribute is None:
        return ()
    if (attribute.domain != 'FACE' or attribute.data_type != 'INT'
            or len(attribute.data) != len(mesh.polygons)):
        raise ValueError(_text("Face strength must be a face integer attribute",
                               "面の強さには面領域の整数属性が必要です"))
    values = tuple(item.value for item in attribute.data)
    if any(value not in (-1, 0, 1) for value in values):
        raise ValueError(_text("Invalid face strength", "面の強さの値が不正です"))
    return tuple(value + 1 for value in values)


def _apply(mesh, result, loops, starts):
    if result["face_starts"] != starts or len(result["normals"]) != len(loops):
        raise RuntimeError(_text("Calculated normals do not match the mesh corners",
                                 "計算した法線とメッシュの角が一致しません"))
    apply = result["apply_corners"]
    if not apply:
        return
    if len(mesh.corner_normals) != len(loops):
        raise RuntimeError(_text("Existing corner normals are unavailable", "既存の角法線を取得できません"))
    vectors = array('f', [0.0]) * (3 * len(loops))
    mesh.corner_normals.foreach_get("vector", vectors)
    for corner in apply:
        offset = 3 * loops[corner]
        vectors[offset:offset + 3] = array('f', result["normals"][corner])
    store_corner_normals(mesh, vectors)


def store_corner_normals(mesh, vectors):
    """Write one floating point XYZ triple per loop without changing sharp edges."""
    if len(vectors) != 3 * len(mesh.loops):
        raise ValueError(_text("Incomplete corner normals", "角法線の数が合いません"))
    if not all(map(math.isfinite, vectors)):
        raise ValueError(_text("A corner normal is not finite", "有限でない角法線があります"))

    # The floating-point corner form is read directly by Blender and keeps
    # sharp-edge flags and normals outside the apply set intact.
    normals = mesh.attributes.get(_CUSTOM_NORMAL)
    if normals is not None and (normals.domain, normals.data_type) != ('CORNER', 'FLOAT_VECTOR'):
        mesh.attributes.remove(normals)
        normals = None
    if normals is None:
        normals = mesh.attributes.new(name=_CUSTOM_NORMAL, type='FLOAT_VECTOR', domain='CORNER')
    if normals.name != _CUSTOM_NORMAL or len(normals.data) != len(mesh.loops):
        raise RuntimeError(_text("Could not create the custom normal layer",
                                 "カスタム法線の属性を作成できません"))
    normals.data.foreach_set("vector", vectors)
    mesh.update()
    if not mesh.has_custom_normals:
        raise RuntimeError(_text("Could not store custom normals", "カスタム法線を格納できません"))


def weighted_object(obj, *, context=None, beside=False, selected_only=False, **options):
    """Return an editable copy and the array report.

    Calculate in mesh-local coordinates. In Edit Mode read a detached copy
    of the live mesh. With selected_only, only visible, selected faces receive
    new normals. Mesh-owned inputs are taken from the source.
    """
    context = bpy.context if context is None else context
    if (not isinstance(obj, bpy.types.Object) or obj.type != 'MESH'
            or (obj.mode, context.mode, obj.data.is_editmode) not in
            {('OBJECT', 'OBJECT', False), ('EDIT', 'EDIT_MESH', True)}):
        raise ValueError(_text("Choose a mesh in Object or Edit Mode",
                               "オブジェクトモードまたは編集モードでメッシュを選んでください"))
    if context.scene is None or context.view_layer.objects.get(obj.name) != obj:
        raise ValueError(_text("Choose a mesh in the current view layer",
                               "現在のビューレイヤーにあるメッシュを選んでください"))
    collection = context.scene.collection
    if not collection.is_editable:
        raise ValueError(_text("Cannot add a mesh to the current scene", "現在のシーンにはメッシュを追加できません"))
    if _MESH_OPTIONS.intersection(options):
        raise ValueError(_text("Sharp edges, flat faces, face strength and selection come from the mesh",
                               "シャープ辺、フラット面、面の強さ、選択はメッシュから取得します"))

    source = obj.data
    mesh = new_obj = None
    try:
        if source.is_editmode:
            if source.shape_keys is not None:
                raise ValueError(_text("Finish editing the shape keys before applying normals",
                                       "法線を適用する前にシェイプキーの編集を終えてください"))
            live = bmesh.from_edit_mesh(source)
            _check_size(len(live.verts), len(live.faces), sum(len(face.verts) for face in live.faces))
            snapshot = live.copy()
            try:
                mesh = source.copy()
                snapshot.to_mesh(mesh)
            finally:
                snapshot.free()
        readable = source if mesh is None else mesh
        positions, faces, loops, starts, settings = _geometry(readable, selected_only)
        if options.get("use_face_strength", True):
            settings["face_strength"] = _strength(readable)
        report = weighting.weighted_normals(positions, faces, **settings, **options)
        if mesh is None:
            mesh = source.copy()
        _apply(mesh, report, loops, starts)
        new_obj = obj.copy()
        new_obj.data = mesh
        new_obj.name = obj.name + _text(" · Weighted Normals", " · 重み付き法線")
        if beside:
            matrix = obj.matrix_world.copy()
            x = matrix[0]
            extents = [sum(x[axis] * position[axis] for axis in range(3)) for position in positions]
            width = max(extents) - min(extents)
            matrix.translation.x += width + max(width * 0.1, 0.01)
            new_obj.matrix_world = matrix
        collection.objects.link(new_obj)
        context.view_layer.update()
    except Exception:
        try:
            if new_obj is not None:
                bpy.data.objects.remove(new_obj, do_unlink=True)
        finally:
            if mesh is not None and mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        raise
    return new_obj, report
