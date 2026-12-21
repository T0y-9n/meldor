# SPDX-License-Identifier: GPL-3.0-or-later
"""Remesh a base mesh in metres and link an independent editable result."""

from math import isfinite
from types import SimpleNamespace

import bmesh
import bpy

from . import remeshing


_FLOAT_MAX = 3.4028234663852886e38
_SOURCE_FACE = "source_face"


def _text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def _coordinates(row):
    if len(row) != 3 or any(type(v) not in (int, float) or not -_FLOAT_MAX <= v <= _FLOAT_MAX
                            for v in row):
        raise ValueError(_text("Invalid vertex coordinates", "頂点座標が不正か、格納できる範囲を超えています"))
    return tuple(row)


def _frame(matrix, unit_scale):
    if (not isfinite(unit_scale) or unit_scale <= 0
            or not all(isfinite(v) for row in matrix for v in row)):
        raise ValueError(_text("The object transform and scene length scale must be finite",
                               "物体の変換とシーンの長さ倍率には有限の値が必要です"))
    linear = matrix.to_3x3()
    determinant = linear.determinant()
    if not isfinite(determinant) or determinant == 0:
        raise ValueError(_text("The object transform must have a nonzero scale on every axis",
                               "物体の変換にはつぶれていない軸が必要です"))
    rows = tuple(tuple(v * unit_scale for v in row) for row in linear)
    return rows, matrix.translation.copy(), determinant < 0


def _check_surface(mesh):
    """Use the mesh API to check closure, winding and volume without changing faces."""
    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        if len(bm.faces) != len(mesh.polygons) or len(bm.verts) != len(mesh.vertices):
            raise ValueError(_text("The mesh does not have a valid surface",
                                   "有効な表面を持つメッシュが必要です"))
        for edge in bm.edges:
            if not edge.is_manifold:
                raise ValueError(_text("Remeshing requires a closed surface without loose edges",
                                       "リメッシュには孤立辺のない閉じた表面が必要です"))
            if not edge.is_contiguous:
                raise ValueError(_text("Adjacent faces have inconsistent winding",
                                       "隣り合う面の向きがそろっていません"))
        if any(not vert.is_manifold for vert in bm.verts):
            raise ValueError(_text("The surface has isolated or non-manifold vertices",
                                   "表面に孤立頂点または非多様体の頂点があります"))
        for face in bm.faces:
            area = face.calc_area()
            if not isfinite(area) or area <= 0:
                raise ValueError(_text("The surface contains a face with invalid area",
                                       "表面に面積が不正な面があります"))
        volume = bm.calc_volume(signed=True)
        if not isfinite(volume) or volume <= 0:
            raise ValueError(_text("The surface must enclose positive volume with outward-facing faces",
                                   "面が外向きで、正の体積を持つ表面が必要です"))
    finally:
        bm.free()


def _source(obj, context):
    if (obj is None or obj.type != 'MESH' or obj.data is None
            or obj.mode != 'OBJECT' or context.mode != 'OBJECT' or obj.data.is_editmode):
        raise ValueError(_text("Choose a mesh in Object Mode",
                               "オブジェクトモードでメッシュを選んでください"))
    if context.scene is None or context.view_layer.objects.get(obj.name) != obj:
        raise ValueError(_text("The source must be in the current view layer",
                               "現在のビューレイヤーにあるメッシュを選んでください"))
    collection = context.scene.collection
    if not collection.is_editable:
        raise ValueError(_text("The current scene cannot accept new objects",
                               "現在のシーンにはオブジェクトを追加できません"))
    context.view_layer.update()
    mesh = obj.data
    if not mesh.polygons:
        raise ValueError(_text("The source mesh has no faces", "元のメッシュに面がありません"))

    unit_scale = context.scene.unit_settings.scale_length
    rows, origin, mirrored = _frame(obj.matrix_world, unit_scale)
    positions = []
    for vertex in mesh.vertices:
        co = _coordinates(tuple(vertex.co))
        positions.append(_coordinates(tuple(sum(a * b for a, b in zip(row, co)) for row in rows)))
    faces = tuple(tuple(face.vertices) for face in mesh.polygons)
    _check_surface(mesh)
    if mirrored:
        # The kernel expects outward winding. The result has a right-handed
        # frame, so its returned winding is already correct for the new object.
        faces = tuple(face[::-1] for face in faces)

    slots = tuple(slot.material for slot in obj.material_slots)
    if any(material is None for material in slots):
        raise ValueError(_text("Fill or remove empty source material slots",
                               "元の空の材質枠に材質を割り当てるか、枠を削除してください"))
    materials = tuple(face.material_index for face in mesh.polygons)
    if any(not 0 <= i < max(1, len(slots)) for i in materials):
        raise ValueError(_text("A source face refers to an invalid material slot",
                               "元の面が存在しない材質枠を参照しています"))
    warnings = []
    if obj.modifiers or mesh.shape_keys or obj.vertex_groups or mesh.color_attributes or mesh.has_custom_normals:
        warnings.append(_text("The result uses the base mesh. Modifiers, shape keys, vertex groups, "
                              "color attributes and custom normals are not transferred.",
                              "結果は基礎メッシュから作成します。モディファイア、シェイプキー、"
                              "頂点グループ、カラー属性、カスタム法線は引き継ぎません。"))
    return SimpleNamespace(
        name=obj.name, collection=collection, layer=context.view_layer, origin=origin, unit_scale=unit_scale,
        positions=tuple(positions), faces=faces, slots=slots, materials=materials,
        smooth=tuple(face.use_smooth for face in mesh.polygons),
        has_uv=bool(mesh.uv_layers), warnings=warnings,
    )


def _result_data(report, source):
    try:
        status = report["status"]
        local = tuple(_coordinates(tuple(value / source.unit_scale for value in _coordinates(row)))
                      for row in report["vertices"])
        faces = tuple(tuple(face) for face in report["faces"])
        ancestry = tuple(report["face_source"])
    except (KeyError, TypeError, OverflowError) as exc:
        raise RuntimeError(_text("Remeshing returned an invalid mesh",
                                 "リメッシュから不正な形式のメッシュが返りました")) from exc
    if status not in ("done", "partial"):
        raise RuntimeError(_text("Remeshing returned an invalid status",
                                 "リメッシュから不正な完了状態が返りました"))
    if bool(local) != bool(faces) or (status == "done" and not faces):
        raise RuntimeError(_text("Remeshing returned an unexpected empty surface",
                                 "リメッシュから予期しない空の表面が返りました"))
    for face in faces:
        if (len(face) != 4 or any(type(i) is not int or not 0 <= i < len(local) for i in face)
                or len(set(face)) != 4):
            raise RuntimeError(_text("Remeshing returned an invalid quad",
                                     "リメッシュから不正な四角面が返りました"))
    if (len(ancestry) != len(faces)
            or any(type(i) is not int or not 0 <= i < len(source.faces) for i in ancestry)):
        raise RuntimeError(_text("Remeshing returned invalid face source indices",
                                 "リメッシュから不正な元の面番号が返りました"))
    return local, faces, ancestry


def _publish(source, vertices, faces, ancestry):
    title = source.name + _text(" · Remesh", "・リメッシュ")
    mesh = bpy.data.meshes.new(title)
    result = None
    try:
        mesh.from_pydata(vertices, [], faces)
        for material in source.slots:
            mesh.materials.append(material)
        if mesh.validate(clean_customdata=False):
            raise ValueError(_text("The converted mesh would need corrections",
                                   "リメッシュ結果の変換に補正が必要です"))
        if (len(mesh.vertices) != len(vertices) or len(mesh.polygons) != len(faces)
                or any(tuple(face.vertices) != row for face, row in zip(mesh.polygons, faces))):
            raise ValueError(_text("Conversion changed the face order or winding",
                                   "変換によって面の順序または向きが変わりました"))

        if faces:
            _check_surface(mesh)
            face_source = mesh.attributes.new(name=_SOURCE_FACE, type='INT', domain='FACE')
            face_source.data.foreach_set("value", ancestry)
            for face, index in zip(mesh.polygons, ancestry, strict=True):
                if source.slots:
                    face.material_index = source.materials[index]
                face.use_smooth = source.smooth[index]
        mesh.update()
        result = bpy.data.objects.new(title, mesh)
        result.location = source.origin
        source.collection.objects.link(result)
        source.layer.update()
        return result
    except Exception:
        if result is not None:
            bpy.data.objects.remove(result, do_unlink=True)
        bpy.data.meshes.remove(mesh)
        raise


def remesh_object(obj, *, voxel, context=None, **options):
    """Return (new object, remesh report) without changing the source.

    Voxel and all kernel measurements are in metres. The kernel coordinates
    use world axes at the source origin. Bake the linear world transform into
    the result so non-uniform, mirrored and sheared transforms remain exact.
    The new object has the source's world origin and unit object scale.
    """
    context = bpy.context if context is None else context
    source = _source(obj, context)
    response = remeshing.remesh(source.positions, source.faces, voxel=voxel, **options)
    vertices, faces, ancestry = _result_data(response, source)
    report = dict(response)
    report["uv_requires_unwrap"] = source.has_uv and bool(faces)
    warnings = list(source.warnings)
    if report["uv_requires_unwrap"]:
        warnings.append(_text("UV maps remain on the source. Unwrap the remeshed object again.",
                              "UVは元のメッシュに残っています。リメッシュ結果は再展開してください。"))
    elif source.has_uv:
        warnings.append(_text("UV maps remain on the source.", "UVは元のメッシュに残っています。"))
    if not faces:
        warnings.append(_text("The partial result has no faces. All surfaces were lost.",
                              "部分結果に面がありません。すべての表面が失われました。"))
    report["object_warnings"] = warnings
    return _publish(source, vertices, faces, ancestry), report
