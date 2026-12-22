# SPDX-License-Identifier: GPL-3.0-or-later
"""Build an independent Blender object from a Wireframe array result."""

from collections import Counter, defaultdict
from itertools import chain
from math import isfinite
from array import array

import bpy

from . import generating_objects as _base
from .wireframe import wireframe as _wireframe
from .wireframe_safety import choose_width


def _group_members(obj, source):
    groups = tuple(obj.vertex_groups)
    members = {group.index: {} for group in groups}
    for vertex in source.vertices:
        for item in vertex.groups:
            if item.group in members:
                weight = float(item.weight)
                if not isfinite(weight) or not 0.0 <= weight <= 1.0:
                    raise ValueError(_base._text(
                        "A vertex-group weight is outside 0..1.",
                        "頂点グループのウェイトが0から1の範囲外です。"))
                members[item.group][vertex.index] = weight
    return groups, members


def _corner_indices(source, faces, face_sources, vertex_sources):
    """Map every output loop to its source loop from face and vertex lineage."""
    lookup = []
    for polygon in source.polygons:
        corners = {}
        for vertex_index, loop_index in zip(polygon.vertices, polygon.loop_indices, strict=True):
            if vertex_index in corners:
                corners[vertex_index] = None
            else:
                corners[vertex_index] = loop_index
        lookup.append(corners)

    result = []
    for output_face_index, face in enumerate(faces):
        source_face = face_sources[output_face_index]
        if type(source_face) is not int or not 0 <= source_face < len(lookup):
            raise ValueError(_base._text(
                "Wireframe returned an invalid source face.",
                "ワイヤーフレームが不正な元面番号を返しました。"))
        for output_vertex in face:
            if type(output_vertex) is not int or not 0 <= output_vertex < len(vertex_sources):
                raise ValueError(_base._text(
                    "Wireframe returned an invalid output vertex.",
                    "ワイヤーフレームが不正な出力頂点番号を返しました。"))
            source_vertex = vertex_sources[output_vertex]
            if type(source_vertex) is not int or not 0 <= source_vertex < len(source.vertices):
                raise ValueError(_base._text(
                    "Wireframe returned an invalid source vertex.",
                    "ワイヤーフレームが不正な元頂点番号を返しました。"))
            loop_index = lookup[source_face].get(source_vertex, "missing")
            if loop_index == "missing" or loop_index is None:
                raise ValueError(_base._text(
                    "UV or corner-color provenance is ambiguous.",
                    "UVまたは面コーナー色の由来を特定できません。"))
            result.append(loop_index)
    return tuple(result)


def _map_uvs(input_uvs, corner_indices):
    return tuple(tuple(values[index] for index in corner_indices) for values in input_uvs)


def _edge_pairs(faces):
    return {
        _base._edge(first, face[(index + 1) % len(face)])
        for face in faces for index, first in enumerate(face)
        if first != face[(index + 1) % len(face)]
    }


def _color_attributes(source):
    result = []
    for attribute in source.attributes:
        if attribute.data_type not in ("FLOAT_COLOR", "BYTE_COLOR"):
            continue
        if attribute.domain not in ("POINT", "CORNER"):
            raise ValueError(_base._text(
                "Only POINT and CORNER color attributes are supported.",
                "POINTとCORNER領域の色属性だけを保持できます。"))
        values = tuple(tuple(item.color) for item in attribute.data)
        expected = len(source.vertices) if attribute.domain == "POINT" else len(source.loops)
        if len(values) != expected or any(len(color) != 4 for color in values):
            raise ValueError(_base._text(
                "A source color attribute has invalid data.",
                "元の色属性データが不正です。"))
        result.append((attribute.name, attribute.domain, attribute.data_type, values))
    return tuple(result)


def _write_colors(mesh, color_attributes, vertex_sources, corner_indices):
    for name, domain, data_type, source_values in color_attributes:
        indices = vertex_sources if domain == "POINT" else corner_indices
        values = tuple(source_values[index] for index in indices)
        target = mesh.attributes.get(name)
        if target is None:
            target = mesh.attributes.new(name=name, type=data_type, domain=domain)
        if target.domain != domain or target.data_type != data_type or len(target.data) != len(values):
            raise ValueError(_base._text(
                "An output color attribute has an incompatible layout.",
                "出力色属性の領域または形式が一致しません。"))
        if values:
            target.data.foreach_set("color", array('f', chain.from_iterable(values)))


def _source_creases(source):
    attribute = source.attributes.get("crease_edge")
    if attribute is None:
        return None, {}
    if attribute.domain != "EDGE" or attribute.data_type != "FLOAT":
        raise ValueError(_base._text(
            "The source crease attribute must be EDGE/FLOAT.",
            "元の折り目属性はEDGE/FLOAT型である必要があります。"))
    creases = {}
    for edge in source.edges:
        weight = float(attribute.data[edge.index].value)
        if not isfinite(weight) or not 0.0 <= weight <= 1.0:
            raise ValueError(_base._text(
                "A source crease weight is outside 0..1.",
                "元の折り目ウェイトが0から1の範囲外です。"))
        if weight:
            creases[_base._edge(*edge.vertices)] = weight
    return attribute, creases


def _write_creases(mesh, crease_by_pair, *, create=False):
    if not create and not crease_by_pair:
        return
    layer = mesh.attributes.get("crease_edge")
    if layer is None:
        layer = mesh.attributes.new(name="crease_edge", type="FLOAT", domain="EDGE")
    if layer.domain != "EDGE" or layer.data_type != "FLOAT":
        raise ValueError(_base._text(
            "The output crease attribute has an incompatible type.",
            "出力の折り目属性の型が一致しません。"))
    for edge in mesh.edges:
        layer.data[edge.index].value = crease_by_pair.get(_base._edge(*edge.vertices), 0.0)


def _write_groups(created, groups, members, vertex_sources):
    for source_group in groups:
        target = created.vertex_groups.new(name=source_group.name)
        target.lock_weight = source_group.lock_weight
        buckets = defaultdict(list)
        weights = members[source_group.index]
        for output_index, source_index in enumerate(vertex_sources):
            if source_index in weights:
                buckets[weights[source_index]].append(output_index)
        for weight, indices in buckets.items():
            target.add(indices, weight, 'REPLACE')


def _write_seams(mesh, seam_by_pair, vertex_sources):
    for edge in mesh.edges:
        a, b = edge.vertices
        edge.use_seam = _base._edge(vertex_sources[a], vertex_sources[b]) in seam_by_pair


def _collapsed_uv(mesh, layer):
    """Count zero-area triangles after Blender has stored the UVs as floats."""
    uv = layer.uv
    count = 0
    for tri in mesh.loop_triangles:
        (ax, ay), (bx, by), (cx, cy) = (uv[i].vector for i in tri.loops)
        if (bx - ax) * (cy - ay) == (by - ay) * (cx - ax):
            count += 1
    return count


def _frame_uv(obj, context):
    # Expand onto a separate map on the new frame only. Keep any source
    # coordinates, including those explicitly referenced by material nodes.
    from .uv_object import _apply_uv, _layout, _prepare_source
    mesh, _, _ = _prepare_source(obj, context, {})
    name = "FrameUV"
    suffix = 0
    while name in mesh.attributes:
        suffix += 1
        name = f"FrameUV.{suffix:03d}"
    result, flat, seams = _layout(obj, mesh, None, context.scene, {})
    report = result["report"]
    if result["status"] != "done" or any(report[k] for k in
                                         ("flips", "overlaps", "outside", "degenerate_3d")):
        raise ValueError(_base._text(
            "Could not fully unwrap the frame. Turn off Frame UV and inspect the mesh.",
            "枠のUVを展開しきれません。「枠用のUVを作る」を外して形を確認してください。"))
    _apply_uv(mesh, None, flat, seams, new_uv=name)
    layer = mesh.uv_layers[name]
    if _collapsed_uv(mesh, layer):
        raise ValueError(_base._text(
            "The new UV map contains collapsed triangles.",
            "枠用のUVにつぶれた三角形があります。"))
    mesh.uv_layers.active = layer
    layer.active_render = True
    return {"name": name, "added_seams": len(seams), **report}


def _discard_created(created):
    mesh = created.data
    bpy.data.objects.remove(created, do_unlink=True)
    bpy.data.meshes.remove(mesh)


def _validate_provenance(raw, source):
    vertices = raw.get("vertices")
    faces = raw.get("faces")
    vertex_sources = raw.get("vertex_source")
    face_sources = raw.get("face_source")
    if (type(vertices) not in (tuple, list) or type(faces) not in (tuple, list)
            or type(vertex_sources) not in (tuple, list) or len(vertex_sources) != len(vertices)
            or any(type(index) is not int or not 0 <= index < len(source.vertices)
                   for index in vertex_sources)
            or type(face_sources) not in (tuple, list) or len(face_sources) != len(faces)
            or any(type(index) is not int or not 0 <= index < len(source.polygons)
                   for index in face_sources)):
        raise ValueError(_base._text(
            "Wireframe returned invalid geometry provenance.",
            "ワイヤーフレームが不正な形状の由来情報を返しました。"))
    return vertices, faces, face_sources, vertex_sources


def wireframe_object(obj, *, context=None, vertex_group="", fit_thickness=False,
                     frame_uv=False, **settings):
    """Create an independent copy. Optionally unwrap a new active render UV map."""
    context = bpy.context if context is None else context
    if type(frame_uv) is not bool:
        raise ValueError(_base._text("Frame UV requires a Boolean.", "枠用のUVには真偽値を指定してください。"))
    if type(vertex_group) is not str:
        raise ValueError(_base._text(
            "vertex_group must be a string.",
            "vertex_groupには文字列を指定してください。"))
    source, layers = _base._input(obj, context, wireframe=True)
    matrix = _base._world_pose(obj, context)
    positions, input_faces, input_uvs, input_sharp = _base._geometry(source, layers)
    materials, slots, face_settings = _base._material_settings(obj, source)
    groups, group_members = _group_members(obj, source)
    color_attributes = _color_attributes(source)
    source_crease, source_crease_weights = _source_creases(source)
    seam_by_pair = {_base._edge(*edge.vertices) for edge in source.edges if edge.use_seam}

    weights = ()
    if vertex_group:
        selected = next((group for group in groups if group.name == vertex_group), None)
        if selected is None:
            raise ValueError(_base._text(
                "The selected Wireframe vertex group does not exist.",
                "指定した頂点グループがありません。"))
        selected_weights = group_members[selected.index]
        weights = tuple(selected_weights.get(index, 0.0) for index in range(len(positions)))
    if "weights" in settings:
        raise ValueError(_base._text(
            "Use vertex_group to select Wireframe weights.",
            "ワイヤーフレームの重み指定にはvertex_groupを使ってください。"))
    expected_material_count = max(1, len(materials))
    if ("material_count" in settings and settings["material_count"] != expected_material_count):
        raise ValueError(_base._text(
            "material_count must match the source mesh material slots.",
            "material_countは元メッシュの材質スロット数と一致させてください。"))
    if "face_material" in settings:
        raise ValueError(_base._text(
            "face_material is read from the source mesh.",
            "face_materialは元メッシュから取得します。"))
    settings["material_count"] = expected_material_count

    if type(fit_thickness) is not bool:
        raise ValueError(_base._text("Fit Thickness requires a Boolean.", "太さの自動調整には真偽値を指定してください。"))
    thickness = settings.pop("thickness", 0.02)
    face_materials = tuple(item[0] for item in face_settings)

    def generate(width):
        try:
            return _wireframe(positions, input_faces, face_material=face_materials, weights=weights,
                              thickness=width, **settings)
        except ValueError as exc:
            raise ValueError(_base._text(str(exc), f"枠を作れません。面の重なり、面積、設定値を確認してください（{exc}）")) from exc

    raw, evaluation = choose_width(generate, thickness, fit_thickness)
    vertices, faces, face_sources, vertex_sources = _validate_provenance(raw, source)
    corner_indices = _corner_indices(source, faces, face_sources, vertex_sources)
    output_uvs = _map_uvs(input_uvs, corner_indices)

    normalized = {"status": "done", "mesh": {
        "positions": vertices, "faces": faces, "face_sources": face_sources,
        "uvs": output_uvs, "sharp": (),
    }}
    vertices, faces, uvs, _unused, sources = _base._generated(
        normalized, len(face_settings), len(layers))
    output_edges = _edge_pairs(faces)
    source_sharp = {_base._edge(*pair) for pair in input_sharp}
    output_sharp = {
        edge for edge in output_edges
        if _base._edge(vertex_sources[edge[0]], vertex_sources[edge[1]]) in source_sharp
    }

    crease_by_pair = {}
    for edge in output_edges:
        source_pair = _base._edge(vertex_sources[edge[0]], vertex_sources[edge[1]])
        if source_pair in source_crease_weights:
            crease_by_pair[edge] = source_crease_weights[source_pair]
    generated_weight = raw.get("crease_weight")
    if (type(generated_weight) not in (int, float) or not isfinite(generated_weight)
            or not 0.0 <= generated_weight <= 1.0):
        raise ValueError(_base._text(
            "Wireframe returned an invalid crease weight.",
            "ワイヤーフレームが不正な折り目ウェイトを返しました。"))
    for pair in raw.get("crease_edges", ()):
        if (type(pair) not in (tuple, list) or len(pair) != 2
                or any(type(index) is not int or not 0 <= index < len(vertices) for index in pair)):
            raise ValueError(_base._text(
                "Wireframe returned an invalid crease edge.",
                "ワイヤーフレームが不正な折り目辺を返しました。"))
        edge = _base._edge(*pair)
        if edge not in output_edges:
            raise ValueError(_base._text(
                "A generated crease does not refer to an output edge.",
                "生成された折り目が出力辺に対応していません。"))
        crease_by_pair[edge] = max(crease_by_pair.get(edge, 0.0), float(generated_weight))

    face_material = raw.get("face_material")
    if (type(face_material) not in (tuple, list) or len(face_material) != len(faces)
            or any(type(index) is not int or not 0 <= index < expected_material_count
                   for index in face_material)):
        raise ValueError(_base._text(
            "Wireframe returned an invalid material index.",
            "ワイヤーフレームが不正な材質番号を返しました。"))
    output_settings = [(face_material[i], face_settings[sources[i]][1])
                       for i in range(len(faces))]

    output_counts = Counter(vertex_sources)
    copy_work = sum(output_counts[index] for group in groups
                    for index in group_members[group.index])
    if copy_work > _base.generating._MAX_CORNERS_IN:
        raise ValueError(_base._text(
            "Copying vertex groups would exceed the attribute-work limit.",
            "頂点グループ属性の複製量が処理上限を超えます。"))

    created = _base._build_object(
        obj, context, _base._text("Wireframe", "ワイヤーフレーム"), matrix,
        layers, (vertices, faces, uvs, output_sharp), output_settings, materials, slots)
    try:
        _write_creases(created.data, crease_by_pair,
                       create=source_crease is not None or bool(crease_by_pair))
        _write_seams(created.data, seam_by_pair, vertex_sources)
        _write_colors(created.data, color_attributes, vertex_sources, corner_indices)
        if color_attributes:
            created.data.color_attributes.active_color_index = source.color_attributes.active_color_index
            created.data.color_attributes.render_color_index = source.color_attributes.render_color_index
        _write_groups(created, groups, group_members, vertex_sources)
        if groups:
            created.vertex_groups.active_index = obj.vertex_groups.active_index
        inherited = next((uv for uv in created.data.uv_layers if uv.active_render), None)
        collapsed = _collapsed_uv(created.data, inherited) if inherited is not None else None
        layout = _frame_uv(created, context) if frame_uv else None
    except Exception:
        _discard_created(created)
        raise

    raw["status"] = "done"
    output_crease = created.data.attributes.get("crease_edge")
    crease_count = (sum(1 for item in output_crease.data if item.value > 0.0)
                    if output_crease is not None else 0)
    raw["report"] = {
        **evaluation,
        "vertices": len(vertices),
        "faces": len(faces),
        "vertex_groups": len(groups),
        "uv_layers": len(created.data.uv_layers),
        "inherited_uv_collapsed": collapsed,
        "frame_uv": layout,
        "color_attributes": len(color_attributes),
        "seam_edges": sum(1 for edge in created.data.edges if edge.use_seam),
        "crease_edges": crease_count,
        "sharp_edges": sum(1 for edge in created.data.edges if edge.use_edge_sharp),
    }
    return created, raw
