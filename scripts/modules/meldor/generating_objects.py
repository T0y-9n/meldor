# SPDX-License-Identifier: GPL-3.0-or-later
"""Create editable meshes from base geometry in Object Mode.

Options use source-local coordinates. The output has the current world pose
and its own mesh. Only geometry, UV maps, sharp edges, and face settings are
transferred. Object animation and edit selection are outside this API.
"""

from array import array
from itertools import chain
from math import isclose, isfinite

import bpy

from . import generating


_BUILTIN = {
    "position": ("POINT", "FLOAT_VECTOR"),
    ".edge_verts": ("EDGE", "INT32_2D"),
    ".corner_vert": ("CORNER", "INT"),
    ".corner_edge": ("CORNER", "INT"),
    ".select_vert": ("POINT", "BOOLEAN"),
    ".select_edge": ("EDGE", "BOOLEAN"),
    ".select_poly": ("FACE", "BOOLEAN"),
    # Blender can add UV selections when the viewport opens. Selection stays on the source.
    ".uv_select_vert": ("CORNER", "BOOLEAN"),
    ".uv_select_edge": ("CORNER", "BOOLEAN"),
    ".uv_select_face": ("FACE", "BOOLEAN"),
    "material_index": ("FACE", "INT"),
    "sharp_face": ("FACE", "BOOLEAN"),
    "sharp_edge": ("EDGE", "BOOLEAN"),
}
_INACTIVE_ONLY = {
    ".hide_vert": "POINT", ".hide_edge": "EDGE", ".hide_poly": "FACE", "uv_seam": "EDGE",
}
_FLOAT_MAX = 3.4028234663852886e38


def _text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def _edge(a, b):
    return (min(a, b), max(a, b))


def _check_attributes(obj, mesh, layers, *, wireframe=False, skin=False):
    if wireframe and (mesh.shape_keys or mesh.has_custom_normals):
        raise ValueError(_text("Wireframe cannot preserve shape keys or custom normals.",
                               "ワイヤーフレームではシェイプキーとカスタム法線を引き継げません。"))
    if not wireframe and (obj.vertex_groups or mesh.shape_keys or mesh.has_custom_normals):
        raise ValueError(_text("Vertex groups, shape keys and custom normals cannot be preserved.",
                               "頂点グループ、シェイプキー、カスタム法線は保持できません。"))
    uv_names = {layer.name for layer in layers}
    inactive_only = {**_INACTIVE_ONLY, **{
        prefix + name: "CORNER" for name in uv_names for prefix in (".pn.", ".vs.", ".es.")
    }}
    for attr in mesh.attributes:
        kind = (attr.domain, attr.data_type)
        if skin and ((attr.name == "skin_modifier_radius" and kind == ("POINT", "FLOAT2"))
                     or (attr.name in {"skin_modifier_root", "skin_modifier_loose"}
                         and kind == ("POINT", "BOOLEAN"))):
            continue
        if wireframe and (
                (attr.name == "crease_edge" and kind == ("EDGE", "FLOAT"))
                or (attr.name == "uv_seam" and kind == ("EDGE", "BOOLEAN"))
                or (attr.domain in {"POINT", "CORNER"} and attr.data_type in {"FLOAT_COLOR", "BYTE_COLOR"})):
            continue
        if (_BUILTIN.get(attr.name) == kind
                or (attr.name in uv_names and kind == ("CORNER", "FLOAT2"))):
            continue
        if (kind == (inactive_only.get(attr.name), "BOOLEAN")
                and not any(item.value for item in attr.data)):
            continue
        raise ValueError(_text(f"Cannot preserve mesh attribute: {attr.name}",
                               f"保持できないメッシュ属性です（{attr.name}）"))


def _input(obj, context, *, require_writable=True, wireframe=False):
    if (not isinstance(obj, bpy.types.Object) or obj.type != 'MESH' or obj.data is None
            or obj.mode != 'OBJECT' or context.mode != 'OBJECT' or obj.data.is_editmode):
        raise ValueError(_text("Choose a mesh in Object Mode.", "オブジェクトモードでメッシュを選んでください。"))
    if context.scene is None or context.view_layer.objects.get(obj.name) != obj:
        raise ValueError(_text("Choose a mesh in the current view layer.",
                               "現在のビューレイヤーにあるメッシュを選んでください。"))
    if require_writable and not context.scene.collection.is_editable:
        raise ValueError(_text("The scene cannot receive a new mesh object.",
                               "現在のシーンには新しいメッシュを追加できません。"))
    if obj.modifiers:
        raise ValueError(_text("Apply or remove modifiers on a working copy first.",
                               "作業用のコピーでモディファイアーを適用するか取り除いてください。"))
    mesh = obj.data
    if (len(mesh.vertices) > generating._MAX_VERTICES_IN or len(mesh.polygons) > generating._MAX_FACES_IN
            or len(mesh.loops) > generating._MAX_CORNERS_IN or len(mesh.uv_layers) > generating._MAX_UVS):
        raise ValueError(_text("The mesh exceeds the input limits.",
                               "メッシュが入力上限を超えています。"))
    if any(edge.is_loose for edge in mesh.edges):
        raise ValueError(_text("Loose edges cannot be preserved by this operation.",
                               "この操作では孤立辺を保持できません。"))
    layers = tuple(mesh.uv_layers)
    _check_attributes(obj, mesh, layers, wireframe=wireframe)
    return mesh, layers


def _world_pose(obj, context):
    context.view_layer.update()
    matrix = obj.matrix_world.copy()
    determinant = matrix.determinant()
    if (not all(isfinite(value) for row in matrix for value in row)
            or not isfinite(determinant) or determinant == 0):
        raise ValueError(_text("The world transform must be finite and invertible.",
                               "ワールド変換は有限で逆変換できる必要があります。"))
    return matrix


def _valid_output(condition, field):
    if not condition:
        raise RuntimeError(_text(f"Invalid generated mesh result ({field}).",
                                 f"生成メッシュの結果が不正です（{field}）。"))


def _index(i, size):
    return type(i) is int and 0 <= i < size


def _rows(value, maximum, field):
    _valid_output(type(value) in (tuple, list) and len(value) <= maximum, field)
    return value


def _vector(row, size):
    return (type(row) in (tuple, list) and len(row) == size
            and all(type(v) in (int, float) and -_FLOAT_MAX <= v <= _FLOAT_MAX for v in row))


def _generated(result, source_faces, uv_count, *, allow_new_faces=False):
    _valid_output(isinstance(result, dict) and result.get("status") == "done"
                  and isinstance(result.get("mesh"), dict), "status")
    mesh = result["mesh"]
    vertices = _rows(mesh.get("positions"), generating._MAX_VERTICES, "positions")
    _valid_output(all(_vector(row, 3) for row in vertices), "positions")
    faces = _rows(mesh.get("faces"), generating._MAX_CORNERS // 3, "faces")
    corner_count = 0
    for face in faces:
        _rows(face, generating._MAX_CORNERS - corner_count, "face")
        _valid_output(len(face) >= 3 and all(_index(i, len(vertices)) for i in face)
                      and len(set(face)) == len(face), "face")
        corner_count += len(face)

    # Generation reports may carry face ancestry on the mesh or at result level.
    legacy = result.get("face_source")
    sources = _rows(mesh.get("face_sources", legacy), len(faces), "face_sources")
    def valid_source(index):
        return _index(index, source_faces) or (allow_new_faces and index is None)

    _valid_output(len(sources) == len(faces) and all(valid_source(i) for i in sources),
                  "face_sources")
    if "face_sources" in mesh and "face_source" in result:
        _rows(legacy, len(faces), "face_source")
        _valid_output(len(legacy) == len(sources)
                      and all(valid_source(i) for i in legacy)
                      and all(a == b for a, b in zip(legacy, sources)), "face_sources")
    uv_sets = _rows(mesh.get("uvs"), uv_count, "uvs")
    _valid_output(len(uv_sets) == uv_count, "uvs")
    for layer in uv_sets:
        _rows(layer, corner_count, "uvs")
        _valid_output(len(layer) == corner_count and all(_vector(row, 2) for row in layer), "uvs")
    sharp = set()
    for pair in _rows(mesh.get("sharp"), generating._MAX_CORNERS, "sharp"):
        _valid_output(type(pair) in (tuple, list) and len(pair) == 2
                      and all(_index(i, len(vertices)) for i in pair) and pair[0] != pair[1], "sharp")
        sharp.add(_edge(*pair))
    return vertices, faces, uv_sets, sharp, sources


def _apply_uvs(mesh, source_mesh, layers, values):
    for source, rows in zip(layers, values, strict=True):
        layer = mesh.uv_layers.new(name=source.name, do_init=False)
        _valid_output(layer is not None and layer.name == source.name
                      and len(layer.uv) == len(rows), "UV map")
        if rows:
            layer.uv.foreach_set("vector", array('f', chain.from_iterable(rows)))
    for source, layer in zip(layers, mesh.uv_layers, strict=True):
        if source.active_render:
            layer.active_render = True
        if source.active_clone:
            layer.active_clone = True
    if layers:
        mesh.uv_layers.active_index = source_mesh.uv_layers.active_index


def _check_pose(obj, matrix, context):
    context.view_layer.update()
    if not all(isclose(a, b, rel_tol=2e-6, abs_tol=1e-6)
               for row_a, row_b in zip(obj.matrix_world, matrix) for a, b in zip(row_a, row_b)):
        raise ValueError(_text("The world transform cannot be preserved on an independent object.",
                               "元のワールド変換を独立したオブジェクトに保持できません。"))


def _geometry(source, layers):
    positions = tuple(tuple(vertex.co) for vertex in source.vertices)
    faces = tuple(tuple(face.vertices) for face in source.polygons)
    loop_indices = tuple(i for face in source.polygons for i in face.loop_indices)
    uvs = tuple(tuple(tuple(layer.uv[i].vector) for i in loop_indices) for layer in layers)
    sharp = tuple(_edge(*edge.vertices) for edge in source.edges if edge.use_edge_sharp)
    return positions, faces, uvs, sharp


def _material_settings(obj, source):
    slots = tuple((slot.link, slot.material) for slot in obj.material_slots)
    materials = tuple(source.materials)
    settings = tuple((face.material_index, face.use_smooth) for face in source.polygons)
    if len(materials) != len(slots) or any(not 0 <= i < max(1, len(slots)) for i, _ in settings):
        raise ValueError(_text("The mesh has invalid material slots.",
                               "メッシュの材質枠の参照が不正です。"))
    return materials, slots, settings


def _generate(obj, context, operation, label, options):
    context = bpy.context if context is None else context
    source, layers = _input(obj, context)
    matrix = _world_pose(obj, context)
    positions, faces, uvs, sharp = _geometry(source, layers)
    materials, slots, settings = _material_settings(obj, source)
    if "uvs" in options or "sharp" in options:
        raise ValueError(_text("UV maps and sharp edges come from the source mesh.",
                               "UVマップとシャープ辺は元のメッシュから取得します。"))

    result = operation(positions, faces, uvs=uvs, sharp=sharp, **options)
    vertices, faces, uvs, sharp, sources = _generated(result, len(settings), len(layers))
    created = _build_object(obj, context, label, matrix, layers, (vertices, faces, uvs, sharp),
                            [settings[i] for i in sources], materials, slots)
    return created, result


def _tessellation_check(points, faces):
    from .audit_mesh import _intersection

    # Use the same triangulation and float storage as the editable result.
    # A fan gives incorrect answers at concave corners.
    probe = bpy.data.meshes.new("Surface check")
    try:
        probe.from_pydata(points, (), faces, shade_flat=False)
        probe.calc_loop_triangles()
        coords = [tuple(v.co) for v in probe.vertices]
        triangles = [tuple(t.vertices) for t in probe.loop_triangles]
        collapsed = sum(t.area == 0.0 for t in probe.loop_triangles)
        if len(triangles) != sum(len(f) - 2 for f in faces):
            raise ValueError(_text("The surface could not be triangulated.",
                                   "表面を三角形に分割できませんでした。"))
    finally:
        bpy.data.meshes.remove(probe)

    return collapsed, _intersection(coords, triangles)


def _discard_created(created):
    mesh = created.data
    bpy.data.objects.remove(created, do_unlink=True)
    bpy.data.meshes.remove(mesh)


def _build_object(obj, context, label, matrix, layers, geometry, face_settings, materials, slots):
    vertices, faces, uvs, sharp = geometry
    name = f"{obj.name} · {label}"
    mesh = bpy.data.meshes.new(name)
    created = None
    try:
        mesh.from_pydata(vertices, (), faces, shade_flat=False)
        _valid_output(not mesh.validate(clean_customdata=False), "topology")
        _valid_output(len(mesh.polygons) == len(faces)
                      and all(tuple(poly.vertices) == tuple(face) for poly, face in zip(mesh.polygons, faces)),
                      "face order")
        for material in materials:
            mesh.materials.append(material)
        for poly, settings in zip(mesh.polygons, face_settings, strict=True):
            poly.material_index, poly.use_smooth = settings
        if sharp:
            remaining = set(sharp)
            for edge in mesh.edges:
                pair = _edge(*edge.vertices)
                if pair in sharp:
                    edge.use_edge_sharp = True
                    remaining.discard(pair)
            _valid_output(not remaining, "sharp")
        _apply_uvs(mesh, obj.data, layers, uvs)
        mesh.update()
        created = bpy.data.objects.new(name, mesh)
        _valid_output(len(created.material_slots) == len(slots), "material slots")
        for slot, (link, material) in zip(created.material_slots, slots):
            if link == 'OBJECT':
                slot.link = 'OBJECT'
                slot.material = material
        if slots:
            created.active_material_index = obj.active_material_index
        context.scene.collection.objects.link(created)
        created.matrix_world = matrix
        _check_pose(created, matrix, context)
        return created
    except Exception:
        if created is not None:
            bpy.data.objects.remove(created, do_unlink=True)
        bpy.data.meshes.remove(mesh)
        raise


def mirror_object(obj, *, context=None, **options):
    """Reflect a base mesh and return the new object and the generation result."""
    return _generate(obj, context, generating.mirror_mesh, _text("Mirror", "鏡映"), options)


def array_object(obj, *, context=None, **options):
    """Build a mesh array and return the new object and the generation result."""
    return _generate(obj, context, generating.array_mesh, _text("Array", "配列"), options)


def solidify_object(obj, *, context=None, **options):
    """Build a shell and return the new object and the generation result."""
    return _generate(obj, context, generating.solidify_mesh, _text("Solidify", "厚み付け"), options)


def split_edges_object(obj, *, context=None, **options):
    """Split edges and return the new object and the generation result."""
    return _generate(obj, context, generating.split_edges, _text("Split Edges", "辺の分離"), options)
