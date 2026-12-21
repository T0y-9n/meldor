# SPDX-License-Identifier: GPL-3.0-or-later
"""Apply a mesh edit to independent objects, in source-local coordinates."""

from contextlib import contextmanager
import math
from types import SimpleNamespace

import bmesh
import bpy

from . import batch_editing, editing


_MESH_ATTRIBUTES = {
    "position": ("POINT", "FLOAT_VECTOR"),
    ".edge_verts": ("EDGE", "INT32_2D"),
    ".corner_vert": ("CORNER", "INT"),
    ".corner_edge": ("CORNER", "INT"),
    ".select_vert": ("POINT", "BOOLEAN"),
    ".select_edge": ("EDGE", "BOOLEAN"),
    ".select_poly": ("FACE", "BOOLEAN"),
    # The edit snapshot creates UV selection masks even on an untouched mesh.
    # The source keeps those masks. The new mesh uses the returned selection.
    ".uv_select_vert": ("CORNER", "BOOLEAN"),
    ".uv_select_edge": ("CORNER", "BOOLEAN"),
    ".uv_select_face": ("FACE", "BOOLEAN"),
    "material_index": ("FACE", "INT"),
    "sharp_face": ("FACE", "BOOLEAN"),
}
_FLAG_ATTRIBUTES = {
    ".hide_vert": "POINT",
    ".hide_edge": "EDGE",
    ".hide_poly": "FACE",
    "uv_seam": "EDGE",
    "sharp_edge": "EDGE",
}
_FLOAT_MAX = 3.4028234663852886e38
_NO_SELECTION = {"vertices": (), "edges": (), "faces": ()}


def _text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def _pair(edge):
    a, b = edge
    return (min(a, b), max(a, b))


def _point(row, size):
    if len(row) != size or any(
        type(v) not in (int, float) or not -_FLOAT_MAX <= v <= _FLOAT_MAX for v in row
    ):
        raise ValueError(_text("Invalid vertex or UV coordinate", "頂点またはUVの座標が不正です"))
    return tuple(row)


def _check_attributes(mesh):
    if len(mesh.uv_layers) > 1:
        raise ValueError(_text("Only one UV map can be preserved", "保持できるUVマップは1枚です"))
    if mesh.shape_keys or mesh.has_custom_normals:
        raise ValueError(_text("Shape keys and custom normals cannot be preserved",
                               "シェイプキーとカスタム法線は保持できません"))
    layer = mesh.uv_layers.active
    flags = dict(_FLAG_ATTRIBUTES)
    if layer is not None:
        for prefix in (".vs.", ".es.", ".pn."):
            flags[prefix + layer.name] = "CORNER"
    for attr in mesh.attributes:
        kind = (attr.domain, attr.data_type)
        if _MESH_ATTRIBUTES.get(attr.name) == kind:
            continue
        if layer is not None and attr.name == layer.name and kind == ("CORNER", "FLOAT2"):
            continue
        if (flags.get(attr.name), "BOOLEAN") == kind:
            continue
        raise ValueError(_text(f"Cannot preserve mesh attribute: {attr.name}",
                               f"保持できないメッシュ属性です（{attr.name}）"))
    for name, domain in flags.items():
        attr = mesh.attributes.get(name)
        if (attr is not None and ((attr.domain, attr.data_type) != (domain, "BOOLEAN")
                                  or any(item.value for item in attr.data))):
            raise ValueError(_text(f"Cannot preserve mesh attribute: {name}",
                                   f"保持できないメッシュ属性です（{name}）"))
    if (any(v.hide for v in mesh.vertices)
            or any(e.hide or e.use_seam or e.use_edge_sharp for e in mesh.edges)
            or any(f.hide for f in mesh.polygons)):
        raise ValueError(_text("Hidden elements, seams and sharp edges cannot be preserved",
                               "非表示の要素、シーム、シャープ辺は保持できません"))


@contextmanager
def _read_mesh(obj, slots, ordered_selection):
    if obj.mode == 'OBJECT':
        yield obj.data, ()
        return

    live = bmesh.from_edit_mesh(obj.data)
    history = ()
    if ordered_selection:
        # Iteration order is exported by to_mesh. Live element indices may be dirty.
        indices = {vertex: i for i, vertex in enumerate(live.verts)}
        history = tuple(indices[item] for item in live.select_history
                        if item in indices and item.select and not item.hide)
    copy = live.copy()
    snapshot = None
    try:
        snapshot = bpy.data.meshes.new("Edit snapshot")
        for material in slots:
            snapshot.materials.append(material)
        copy.to_mesh(snapshot)
        yield snapshot, history
    finally:
        copy.free()
        if snapshot is not None:
            bpy.data.meshes.remove(snapshot)


def _source(obj, context, explicit):
    if (obj is None or obj.type != 'MESH' or obj.data is None
            or (obj.mode, context.mode) not in {('OBJECT', 'OBJECT'), ('EDIT', 'EDIT_MESH')}):
        raise ValueError(_text("Choose a mesh in Object or Edit Mode",
                               "オブジェクトモードまたは編集モードでメッシュを選んでください"))
    if context.scene is None or context.view_layer.objects.get(obj.name) != obj:
        raise ValueError(_text("The source must be in the current view layer",
                               "現在のビューレイヤーにあるメッシュを選んでください"))
    collection = context.scene.collection
    if not collection.is_editable:
        raise ValueError(_text("The current scene cannot accept new objects",
                               "現在のシーンにはオブジェクトを追加できません"))
    if obj.vertex_groups:
        raise ValueError(_text("Vertex groups cannot be preserved", "頂点グループは保持できません"))
    matrix = obj.matrix_world.copy()
    if not all(math.isfinite(value) for row in matrix for value in row):
        raise ValueError(_text("The object transform is not finite", "オブジェクトの変換が有限ではありません"))

    slots = tuple(slot.material for slot in obj.material_slots)
    _check_attributes(obj.data)
    modes = context.tool_settings.mesh_select_mode if obj.mode == 'EDIT' else (True, True, True)
    with _read_mesh(obj, slots, explicit is None and modes[0]) as (mesh, history):
        if mesh is not obj.data:
            _check_attributes(mesh)
        positions = tuple(_point(tuple(v.co), 3) for v in mesh.vertices)
        faces = tuple(tuple(face.vertices) for face in mesh.polygons)
        layer = mesh.uv_layers.active
        uvs = () if layer is None else tuple(
            _point(tuple(layer.uv[i].vector), 2)
            for face in mesh.polygons for i in face.loop_indices
        )
        indices = tuple(face.material_index for face in mesh.polygons)
        if any(not 0 <= i < max(1, len(slots)) for i in indices):
            raise ValueError(_text("A face refers to an invalid material slot",
                                   "面が存在しない材質枠を参照しています"))
        loose = tuple(_pair(edge.vertices) for edge in mesh.edges if edge.is_loose)
        smooth = tuple(face.use_smooth for face in mesh.polygons)
        selection = explicit
        if selection is None:
            chosen = tuple(v.index for v in mesh.vertices if modes[0] and v.select)
            recorded = set(history)
            selection = (
                tuple(i for i in chosen if i not in recorded) + history,
                tuple(_pair(e.vertices) for e in mesh.edges if modes[1] and e.select),
                tuple(f.index for f in mesh.polygons if modes[2] and f.select),
            )
        return SimpleNamespace(
            name=obj.name, matrix=matrix, collection=collection, slots=slots,
            uv_name=None if layer is None else layer.name, smooth=smooth,
            positions=positions, faces=faces, uvs=uvs, materials=indices if slots else (),
            loose=loose, selection=selection,
        )


def _index(value, length):
    if type(value) is not int or not 0 <= value < length:
        raise ValueError(_text("An element index is out of range", "要素番号が範囲外です"))
    return value


def _indices(values, length):
    return tuple(_index(value, length) for value in values)


def _edge(row, vertex_count):
    edge = _indices(row, vertex_count)
    if len(edge) != 2 or edge[0] == edge[1]:
        raise ValueError(_text("An edge needs two different vertices", "辺には異なる2頂点が必要です"))
    return _pair(edge)


def _checked_mesh(fields, selection, source, vertex_source, face_source):
    positions = tuple(_point(row, 3) for row in fields["positions"])
    count = len(positions)
    faces = tuple(_indices(row, count) for row in fields["faces"])
    if any(len(face) < 3 or len(set(face)) != len(face) for face in faces):
        raise ValueError(_text("A result face has repeated or insufficient vertices",
                               "結果の面に重複頂点があるか、頂点が不足しています"))
    sides = {_pair((face[i - 1], v)) for face in faces for i, v in enumerate(face)}
    loose = tuple(_edge(row, count) for row in fields["loose_edges"])
    if len(set(loose)) != len(loose) or sides.intersection(loose):
        raise ValueError(_text("Loose edges overlap other edges in the result",
                               "結果の孤立辺が他の辺と重複しています"))
    uvs = tuple(_point(row, 2) for row in fields["uvs"])
    if len(uvs) != (sum(map(len, faces)) if source.uv_name is not None else 0):
        raise ValueError(_text("The result UV count does not match its face corners",
                               "結果のUV数が面の角数と一致しません"))
    materials = _indices(fields["materials"], max(1, len(source.slots)))
    if len(materials) != (len(faces) if source.slots else 0):
        raise ValueError(_text("The result material count does not match its faces",
                               "結果の材質数が面数と一致しません"))
    _indices(fields["locked"], count)
    if len(vertex_source) != count or len(face_source) != len(faces):
        raise ValueError(_text("The result has incomplete source mapping", "結果の出所情報が不足しています"))
    _indices((i for i in vertex_source if i is not None), len(source.positions))
    smooth = tuple(False if i is None else source.smooth[_index(i, len(source.faces))]
                   for i in face_source)
    selected = (
        set(_indices(selection["vertices"], count)),
        {_edge(row, count) for row in selection["edges"]},
        set(_indices(selection["faces"], len(faces))),
    )
    edges = sides.union(loose)
    if not selected[1] <= edges:
        raise ValueError(_text("A selected edge is missing from the result",
                               "選択された辺が結果にありません"))
    return SimpleNamespace(positions=positions, faces=faces, uvs=uvs, materials=materials,
                           loose=loose, edges=edges, smooth=smooth, selection=selected)


def _checked_report(report, source):
    if report["status"] not in ("done", "partial"):
        raise ValueError(_text("The mesh edit did not return a usable result",
                               "編集から使用可能なメッシュが返りませんでした"))
    main = _checked_mesh(report["mesh"], report["selection"], source,
                         report["vertex_source"], report["face_source"])
    for key, elements in (("vertex_new", main.positions), ("face_new", main.faces)):
        flags = report[key]
        if len(flags) != len(elements) or any(type(flag) is not bool for flag in flags):
            raise ValueError(_text("The result has invalid new-element flags",
                                   "新規要素を示す結果の情報が不正です"))
    other = report["separated"]
    if other is not None:
        other = _checked_mesh(other, _NO_SELECTION, source,
                              report["separated_vertex_source"], report["separated_face_source"])
    return main, other


def _stage(source, result, title, meshes, objects):
    mesh = bpy.data.meshes.new(title)
    meshes.append(mesh)
    mesh.from_pydata(result.positions, result.loose, result.faces)
    for material in source.slots:
        mesh.materials.append(material)
    if mesh.validate(clean_customdata=False):
        raise ValueError(_text("The result would need corrections after conversion",
                               "変換したメッシュには補正が必要です"))
    if (len(mesh.vertices) != len(result.positions)
            or tuple(tuple(face.vertices) for face in mesh.polygons) != result.faces
            or len(mesh.edges) != len(result.edges)
            or {_pair(edge.vertices) for edge in mesh.edges} != result.edges):
        raise ValueError(_text("The converted mesh changed topology or corner order",
                               "変換によって接続または面の角順が変わりました"))

    layer = (mesh.uv_layers.new(name=source.uv_name, do_init=False)
             if source.uv_name is not None else None)
    if source.uv_name is not None and layer is None:
        raise RuntimeError(_text("The result UV map could not be created", "結果のUVマップを作成できません"))
    points, edges, faces = result.selection
    for face, smooth in zip(mesh.polygons, result.smooth, strict=True):
        face.use_smooth = smooth
        if source.slots:
            face.material_index = result.materials[face.index]
        face.select = face.index in faces
    if layer is not None:
        corners = (i for face in mesh.polygons for i in face.loop_indices)
        for i, uv in zip(corners, result.uvs, strict=True):
            layer.uv[i].vector = uv
    for edge in mesh.edges:
        edge.select = _pair(edge.vertices) in edges
    for vertex in mesh.vertices:
        vertex.select = vertex.index in points
    mesh.update()

    obj = bpy.data.objects.new(title, mesh)
    objects.append(obj)
    obj.matrix_world = source.matrix
    return obj


def edit_object(obj, operation, *, vertices=None, edges=None, selected_faces=None, locked=(), **settings):
    """Return (edited object, separated object or None, edit report).

    Work on base-mesh coordinates. Element numbers in Edit Mode follow live mesh
    order. An explicit selection disables all three screen selections.
    The source and the current object selection stay in place.
    """
    if {"positions", "faces", "uvs", "materials", "loose_edges"}.intersection(settings):
        raise ValueError(_text("Geometry and attributes come from the source mesh",
                               "形状と属性は元のメッシュから読み取ります"))
    explicit = None
    if not (vertices is None and edges is None and selected_faces is None):
        try:
            explicit = tuple(() if rows is None else tuple(rows)
                             for rows in (vertices, edges, selected_faces))
        except TypeError as exc:
            raise ValueError(_text("Selections must be iterable", "選択は要素の列で指定してください")) from exc
    source = _source(obj, bpy.context, explicit)
    points, edge_selection, faces = source.selection
    report = editing.edit_mesh(
        source.positions, source.faces, operation=operation, vertices=points,
        edges=edge_selection, selected_faces=faces, uvs=source.uvs,
        materials=source.materials, loose_edges=source.loose, locked=locked, **settings,
    )
    return _publish_edit(source, report)


def edit_object_batch(obj, *, steps, locked=()):
    """Apply a sequence to a snapshot and link only its final copy.

    Read the live selection for the first operation if it has no selection
    fields. Connectivity is private to one evaluation and never saved.
    """
    try:
        count = editing._size(steps, "steps", batch_editing._MAX_STEPS, 1)
    except ValueError as exc:
        raise batch_editing._step_error(0, exc) from exc
    actions = [steps[i] for i in range(count)]
    first = actions[0]
    use_current = type(first) is dict and not any(
        field in first for field in ("vertices", "edges", "selected_faces", "selection"))
    source = _source(obj, bpy.context, None if use_current else _NO_SELECTION)
    if use_current:
        vertices, edges, faces = source.selection
        actions[0] = dict(first, vertices=vertices, edges=edges, selected_faces=faces)
    report = batch_editing.edit_mesh_batch(
        source.positions, source.faces, steps=actions, uvs=source.uvs,
        materials=source.materials, loose_edges=source.loose, locked=locked,
    )
    if report.get("separated") is not None or report.get("status") != "done":
        raise RuntimeError(_text("The batch did not return a single complete mesh",
                                 "一括編集で単一の完成メッシュが得られませんでした"))
    result, _, report = _publish_edit(source, report)
    return result, report


def _publish_edit(source, report):
    try:
        main, separated = _checked_report(report, source)
    except (KeyError, TypeError) as exc:
        raise RuntimeError(_text("The edit returned an invalid result",
                                 "編集から不正な形式の結果が返りました")) from exc

    meshes = []
    objects = []
    try:
        first = _stage(source, main, source.name + _text(" · Edit", "・編集"), meshes, objects)
        second = None
        if separated is not None:
            second = _stage(source, separated, source.name + _text(" · Separate", "・分離"),
                            meshes, objects)
        for result in objects:
            source.collection.objects.link(result)
        bpy.context.view_layer.update()
        return first, second, report
    except Exception:
        for result in reversed(objects):
            bpy.data.objects.remove(result, do_unlink=True)
        for mesh in reversed(meshes):
            bpy.data.meshes.remove(mesh)
        raise
