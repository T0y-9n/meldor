# SPDX-License-Identifier: GPL-3.0-or-later
"""Read a displacement source and build a separate editable result in Object Mode."""

from array import array
from itertools import chain, islice
import json
from struct import iter_unpack

import bpy
from mathutils import Vector

from . import generating_objects as _base
from .displacement import _EDGE_SAMPLES, displace_material, displace_modifier
from .generating_objects import _text
from .material_nodes import _Graph, _default, _texture_settings

__all__ = ["inspect_displacement", "displace_object"]


def _require(valid, en, ja):
    if not valid:
        raise ValueError(_text(en, ja))


def _static(data):
    anim = data.animation_data
    return not (anim and (anim.action or anim.drivers or anim.nla_tracks))


class _DisplacementGraph(_Graph):
    # Preserve socket types at a constant link, including implicit conversion
    # from a color to luminance. Value and RGB store constants on the output.
    def output_index(self, node, output):
        if node.bl_idname in {"ShaderNodeValue", "ShaderNodeRGB"} and output == node.outputs[0]:
            return 0
        return super().output_index(node, output)

    def describe(self, node):
        if node.bl_idname == "ShaderNodeValue":
            value = _default(node, node.outputs[0])
            return {"kind": "math_full", "inputs": {0: value, 1: 0.0}, "params": [0, 0]}, {}
        if node.bl_idname == "ShaderNodeRGB":
            rgb = _default(node, node.outputs[0])[:3]
            return {"kind": "combine_color", "inputs": dict(enumerate(rgb)), "params": [0]}, {}
        return super().describe(node)


def _image_input(graph, node, output, images):
    from . import material_textures as tex

    channel = "color"
    if node.bl_idname == "ShaderNodeSeparateColor" and node.mode == 'RGB':
        upstream = graph.source(node, node.inputs["Color"])
        if not upstream or upstream[0].bl_idname != "ShaderNodeTexImage":
            return None
        channel = output.identifier.lower()
        node, output = upstream
    if node.bl_idname != "ShaderNodeTexImage":
        return None
    _texture_settings(node)
    _require(output.identifier == "Color" and node.projection == "FLAT"
             and node.interpolation in tex._INTERPOLATION and node.extension in tex._EXTENSION,
             "Use the Color output of a flat image with Linear or Closest interpolation.",
             "平面投影の画像のカラー出力を使い、補間をリニアか最近傍にしてください。")
    name = tex._image_uv(node, graph.source, graph.render_uv)
    _require(name and name == graph.uv_map, "Choose the UV map used by the displacement image.",
             "変位画像が参照するUVマップを指定してください。")
    image = tex._image_id(node)
    if image not in images:
        _require(len(images) < tex._MAX_IMAGES, "Use at most 128 images.", "画像は128枚までです。")
        left = tex._MAX_PIXELS - sum(v["width"] * v["height"] for _, v in images.values())
        size = tex._dimensions(image, node, left)
        values, _ = tex._linear_pixels(image, node, size)
        images[image] = (len(images), values)
    return dict(image=images[image][0], interpolation=tex._INTERPOLATION[node.interpolation],
                extension=tex._EXTENSION[node.extension], channel=channel)


def _material(mat, uv, render_uv, images):
    tree = mat.node_tree if mat and mat.use_nodes else None
    if tree is None:
        return None
    output = tree.get_output_node("CYCLES")
    if output is None:
        return None
    graph = _DisplacementGraph(tree, uv, render_uv, extended=True)
    link = graph.source(output, output.inputs["Displacement"])
    if not link:
        return None
    _require(output.is_active_output and not output.mute and _static(tree),
             "Use an active, unmuted material output with static nodes.",
             "アニメーションのないノードとミュートされていない有効な材質出力を使ってください。")
    node, socket = link
    vector = node.bl_idname == "ShaderNodeVectorDisplacement"
    _require((vector or node.bl_idname == "ShaderNodeDisplacement") and socket.identifier == "Displacement",
             "Connect a Displacement or Vector Displacement node to the active output.",
             "有効な出力にディスプレイスメントかベクトルディスプレイスメントを接続してください。")
    spec = {"space": node.space.lower()}
    for name in (("Vector", "Midlevel", "Scale") if vector else ("Height", "Midlevel", "Scale", "Normal")):
        entry = node.inputs[name]
        upstream = graph.source(node, entry)
        if upstream is None:
            if name != "Normal":
                spec[name.lower()] = _default(node, entry)
            continue
        parent, out = upstream
        if name in ("Height", "Vector"):
            image = _image_input(graph, parent, out, images)
            if image is not None:
                spec[name.lower()] = image
                continue
        number = graph.output_index(parent, out)
        graph.build(parent)
        spec[name.lower()] = {"link": (graph.indices[parent.as_pointer()], number)}
    spec["nodes"] = graph.nodes
    return spec


def _materials(obj, settings, layers, uv_map):
    render = next((layer.name for layer in layers if layer.active_render), None)
    chosen = render if uv_map is None else uv_map
    names = [layer.name for layer in layers]
    _require(chosen is None or chosen in names, "Choose an existing UV map.", "既存のUVマップを選んでください。")
    slots, specs, indices, assignment, images = set(), [], {}, [], {}
    for slot, _ in settings:
        if slot not in indices:
            mat = obj.material_slots[slot].material if obj.material_slots else None
            spec = _material(mat, chosen, render, images)
            indices[slot] = len(specs)
            if spec is not None:
                slots.add(slot)
            specs.append(spec if spec is not None else {"height": 0.5})
        assignment.append(indices[slot])
    _require(slots, "No used material has a connected Displacement input.",
             "使用中の材質の変位入力に接続がありません。")
    return slots, dict(materials=specs, face_material=assignment, images=[v for _, v in images.values()],
                       uv_set=names.index(chosen) if chosen else 0)


def _coordinates(data, mode, matrix, reference, uv, detail):
    positions = data["positions"]
    faces = data["faces"]
    if mode == "uv":
        # Like the modifier, choose the first corner in face order. A loose
        # vertex has a zero texture coordinate, not the UV origin.
        def mapped(pair):
            return 2.0 * pair[0] - 1.0, 2.0 * pair[1] - 1.0, 0.0
        corners = list(map(mapped, data["uvs"][uv]))
        first = [None] * len(positions)
        for i, v in enumerate(chain.from_iterable(faces)):
            if first[v] is None:
                first[v] = corners[i]
        yield from (point or (0.0, 0.0, 0.0) for point in first)
        yield from corners
    else:
        inv = reference.inverted() if reference is not None else None
        def mapped(p):
            if mode == "global":
                return tuple(matrix @ Vector(p))
            if inv is not None:
                return tuple(inv @ (matrix @ Vector(p)))
            return p
        points = list(map(mapped, positions))
        yield from points
        if not detail:
            return
        corners = [points[i] for i in chain.from_iterable(faces)]
    if detail:
        start = 0
        for face in faces:
            end = start + len(face)
            for i in range(start, end):
                a, b = corners[i], corners[i + 1 if i + 1 < end else start]
                for t in _EDGE_SAMPLES:
                    yield tuple(x + t * (y - x) for x, y in zip(a, b))
            start = end


def _samples(texture, coordinates):
    from _bpy import meldor_texture_samples
    result = []
    while True:
        batch = array("f", chain.from_iterable(islice(coordinates, 65536)))
        if not batch:
            return result
        packed = meldor_texture_samples(texture, batch.tobytes())
        if len(packed) != 16 * (len(batch) // 3):
            raise RuntimeError("Incomplete texture sample block")
        result.extend(iter_unpack("=4f", packed))


def _texture(texture, data, mode, matrix, reference, uv, detail):
    if texture is None:
        return None
    _require(_static(texture) and not texture.use_nodes and texture.type != 'NONE',
             "Use a static texture without legacy texture nodes.",
             "旧式のテクスチャノードやアニメーションのないテクスチャを使ってください。")
    if texture.type == 'IMAGE':
        _require(texture.image and texture.image.source in {'FILE', 'GENERATED'} and texture.image.size[0],
                 "Use a loaded still image.", "読み込んだ静止画像を使ってください。")
    # Blender initializes UV texture coordinates of loose vertices to zero.
    simple = not texture.use_color_ramp and not (
        mode == "uv" and len(set(chain.from_iterable(data["faces"]))) < len(data["positions"]))
    if simple and texture.type in {'BLEND', 'WOOD'}:
        opts = dict(brightness=texture.intensity, contrast=texture.contrast, clamp=texture.use_clamp)
        if texture.type == 'BLEND':
            return dict(kind="blend", progression=texture.progression.lower(),
                        flip_axis=texture.use_flip_axis == 'VERTICAL', **opts)
        if texture.wood_type in {'BANDS', 'RINGS'}:
            return dict(kind="wood", wood=texture.wood_type.lower(), wave=texture.noise_basis_2.lower(), **opts)
    points = _coordinates(data, mode, matrix, reference, uv, detail)
    return {"kind": "samples", "values": _samples(texture, points)}


def _modifier(obj, data, layers, matrix, detail):
    mod = obj.modifiers[0]
    # Apply, like the native command, also works with viewport display off.
    # MOD_displace disables the operation itself in these two cases.
    _require(mod.strength != 0.0, "Set a nonzero Displace strength.",
             "ディスプレイスの強さを0以外に設定してください。")
    _require(mod.direction != 'RGB_TO_XYZ' or mod.texture is not None,
             "Choose a texture for RGB to XYZ.", "RGBをXYZに使うにはテクスチャを指定してください。")
    mode = mod.texture_coords.lower()
    uv, reference = 0, None
    if mode == "uv":
        if not layers:
            mode = "local"
        else:
            i = obj.data.uv_layers.find(mod.uv_layer)
            uv = i if i >= 0 else obj.data.uv_layers.active_index
    if mode == "object" and mod.texture_coords_object:
        target = mod.texture_coords_object
        reference = target.matrix_world.copy()
        if mod.texture_coords_bone and target.pose:
            bone = target.pose.bones.get(mod.texture_coords_bone)
            if bone:
                reference = reference @ bone.matrix
        _require(reference.determinant() != 0, "The texture reference transform is singular.",
                 "テクスチャの参照先の変換を逆算できません。")
    settings = dict(direction=mod.direction.lower(), space=mod.space.lower(), coords=mode, uv_set=uv,
                    strength=mod.strength, midlevel=mod.mid_level)
    if reference is not None:
        settings["texture_matrix"] = [tuple(row) for row in reference]
    if mod.direction == 'CUSTOM_NORMAL':
        settings["custom_normals"] = [tuple(n.vector) for n in obj.data.vertex_normals]
    group = obj.vertex_groups.get(mod.vertex_group) if mod.vertex_group else None
    if group:
        members = [0.0] * len(data["positions"])
        has_data = False
        for v in obj.data.vertices:
            for entry in v.groups:
                has_data = True
                if entry.group == group.index:
                    members[v.index] = entry.weight
        settings.update(weights=members, invert=has_data and mod.invert_vertex_group)
    settings["texture"] = _texture(mod.texture, data, mode, matrix, reference, uv, detail)
    return settings


def _refinable(obj, layers):
    mesh = obj.data
    _base._check_attributes(obj, mesh, layers)
    _require(len(layers) <= 1 and not any(e.use_edge_sharp or e.is_loose for e in mesh.edges),
             "Use one UV map at most and remove loose or sharp edges before subdivision.",
             "細分割ではUVマップを一つ以下にし、孤立辺とシャープ指定を取り除いてください。")
    _require(not (obj.keys() or mesh.keys()),
             "Subdivision cannot carry custom properties to a new mesh.",
             "細分割で新しいメッシュにカスタムプロパティを引き継げません。")


def _inspect(obj, context, source, uv_map, options):
    _require(isinstance(obj, bpy.types.Object) and obj.type == 'MESH' and obj.data
             and obj.mode == context.mode == 'OBJECT' and not obj.data.is_editmode and context.scene
             and context.view_layer.objects.get(obj.name) == obj,
             "Select a mesh in Object Mode in the current view layer.",
             "現在のビューレイヤーでオブジェクトモードのメッシュを選んでください。")
    mesh = obj.data
    _require(not (mesh.shape_keys or obj.parent or obj.constraints or not _static(obj) or not _static(mesh)),
             "Use a static mesh without shape keys, parenting or constraints.",
             "シェイプキー、親、拘束のない静止メッシュを使ってください。")
    _require(3 <= len(mesh.vertices) <= 65536 and 3 <= len(mesh.loops) <= 65536
             and all(len(f.vertices) <= 32 for f in mesh.polygons) and len(mesh.uv_layers) <= 4,
             "Use up to 65,536 vertices and corners, 32 corners per face and four UV maps.",
             "上限は頂点と面の角が各65,536、1面32角、UVマップ4枚です。")
    _require(source in ("auto", "material", "modifier"), "Unknown displacement source.", "変位元を選んでください。")
    if source == "auto":
        source = "modifier" if obj.modifiers else "material"
    modifier = source == "modifier"
    _require((len(obj.modifiers) == 1 and obj.modifiers[0].type == 'DISPLACE') if modifier else not obj.modifiers,
             "Use a single Displace modifier or a material on an unmodified mesh.",
             "ディスプレイスを一つ使うか、モディファイアーのないメッシュで材質の変位を使ってください。")
    _require(not modifier or uv_map is None, "Select the UV map in the modifier.",
             "UVマップはモディファイアーで選んでください。")
    matrix = _base._world_pose(obj, context)
    layers = tuple(mesh.uv_layers)
    materials, slots, settings = _base._material_settings(obj, mesh)
    if options.get("levels") or options.get("max_levels"):
        _refinable(obj, layers)
    positions, faces, uvs, _ = _base._geometry(mesh, layers)
    data = dict(positions=positions, faces=faces, uvs=uvs, flat=[not smooth for _, smooth in settings])
    affected = set()
    if modifier:
        args = _modifier(obj, data, layers, matrix, options.get("check_detail", True))
        operation = displace_modifier
    else:
        affected, args = _materials(obj, settings, layers, uv_map)
        if not mesh.use_auto_texspace:
            args["texture_space"] = (tuple(mesh.texspace_location), tuple(mesh.texspace_size))
        operation = displace_material
    if args.keys() & options.keys() or options.keys() - {
        "levels", "max_levels", "max_faces", "max_work", "limit", "boundary", "uv_smooth",
        "adjust", "check_detail", "seam_tolerance", "detail_tolerance"
    }:
        raise ValueError(_text("Use the object's own displacement settings.", "物体の変位設定を使ってください。"))
    raw = operation(data, object_matrix=[tuple(r) for r in matrix], **args, **options)
    raw["source"] = source
    return raw, (matrix, positions, layers, materials, slots, settings, affected)


def inspect_displacement(obj, *, context=None, source="auto", uv_map=None, **options):
    """Read the source and measure the displacement. No object or material is created."""
    return _inspect(obj, context or bpy.context, source, uv_map, options)[0]


def _diagnosis(report):
    check = report["displacement_check"]
    c = check["checks"]
    messages = []
    for key, en, ja in (
        ("flipped_faces", "Flipped faces", "反転した面"),
        ("collapsed_faces", "Collapsed faces", "つぶれた面"),
        ("reversed_shells", "Inverted shells", "裏返った部品"),
        ("flat_shells", "Zero-volume shells", "体積がゼロの部品"),
        ("winding_conflicts", "Inconsistent edge directions", "面の向きが合わない辺"),
        ("nonmanifold_edges", "Edges shared by more than two faces", "3面以上が共有する辺"),
        ("seam_jumps", "Seam gaps", "継ぎ目のずれ"),
        ("coarse_edges", "Edges needing more detail", "細分割が必要な辺"),
    ):
        if c[key]:
            messages.append(f"{_text(en, ja)} {c[key]:,}")
    if check["collapsed"]:
        messages.append(_text("Collapsed triangles", "つぶれた三角形") + f' {check["collapsed"]:,}')
    if check["intersection"]["pairs"]:
        messages.append(_text("Triangle intersections", "交差した三角形の組") + f' {check["intersection"]["pairs"]:,}')
    if check["intersection"]["status"] != "checked":
        messages.append(_text("Triangle intersections unchecked", "三角形の交差は未確認です"))
    if report["stop"] in {"work_limit", "face_limit"}:
        messages.append(_text("Reached the work or face limit", "計算量または面数が上限に達しました"))
    return _text(". ", "。").join(messages)


def _independent_copy(obj, context, name, matrix, positions):
    mesh = obj.data.copy()
    created = None
    try:
        mesh.name = name
        mesh.vertices.foreach_set("co", array("f", chain.from_iterable(positions)))
        mesh.update()
        created = obj.copy()
        created.name = name
        created.data = mesh
        created.modifiers.clear()
        context.scene.collection.objects.link(created)
        created.matrix_world = matrix
        _base._check_pose(created, matrix, context)
        # Object.copy() can inherit selection. Only the UI operator changes it.
        created.select_set(False, view_layer=context.view_layer)
        return created
    except Exception:
        if created is not None:
            bpy.data.objects.remove(created, do_unlink=True)
        bpy.data.meshes.remove(mesh)
        raise


def _detach(created, affected, copies):
    # Copy each used material once. Preserve the surface and volume networks,
    # and disconnect only the active displacement on the copy.
    for i in sorted(affected):
        slot = created.material_slots[i]
        original = slot.material
        if original not in copies:
            duplicate = original.copy()
            copies[original] = duplicate
            tree = duplicate.node_tree
            _require(tree and tree != original.node_tree, "Could not isolate the material.",
                     "材質を独立して複製できませんでした。")
            link, = tree.get_output_node("CYCLES").inputs["Displacement"].links
            tree.links.remove(link)
        slot.material = copies[original]


def displace_object(obj, *, context=None, source="auto", uv_map=None, beside=False,
                    dry_run=False, allow_issues=False, **options):
    """Return (editable copy, result). dry_run returns (None, result) after triangle checks.

    Use inspect_displacement for numerical checks alone. A material result
    disconnects displacement on its own copies of the affected materials.
    """
    from .skin_object import _offset_x

    context = context or bpy.context
    _require(all(type(v) is bool for v in (beside, dry_run, allow_issues)),
             "Use boolean copy options.", "複製の設定は真偽値で指定してください。")
    raw, inputs = _inspect(obj, context, source, uv_map, options)
    matrix, positions, layers, materials, slots, settings, affected = inputs
    collapsed, intersection = _base._tessellation_check(raw["positions"], raw["faces"])
    c = raw["checks"]
    failed = not c["passed"] or collapsed or intersection["pairs"]
    status = "issues" if failed else ("checked" if intersection["status"] == "checked" else "not_checked")
    offset = _offset_x(matrix, positions, raw["positions"]) if beside else 0.0
    matrix.translation.x += offset
    check = dict(status=status, checks=c, collapsed=collapsed, intersection=intersection)
    report = {key: raw[key] for key in ("source", "changed", "factor", "attempts", "levels", "steps",
                                        "stop", "before", "evaluations", "work")}
    report.update(vertices=len(raw["positions"]), faces=len(raw["faces"]), offset_x=offset,
                  displacement_check=check)
    raw.update(report=report, status="done")
    if dry_run:
        return None, raw
    if status != "checked" and not allow_issues:
        raise ValueError(_diagnosis(report))
    _require(context.scene.collection.is_editable and not (obj.library or obj.override_library or
             obj.data.library or obj.data.override_library),
             "Use a local mesh in an editable scene.", "編集可能なシーンでローカルメッシュを使ってください。")
    label = _text("Displacement", "変位")
    if raw["levels"]:
        result = (raw["positions"], raw["faces"], raw["uvs"], ())
        faces = [settings[i] for i in raw["face_source"]]
        created = _base._build_object(obj, context, label, matrix, layers, result, faces, materials, slots)
    else:
        created = _independent_copy(obj, context, f"{obj.name} · {label}", matrix, raw["positions"])
    copies = {}
    try:
        _detach(created, affected, copies)
        created["meldor_report"] = json.dumps(
            dict(operation="displacement", source=obj.name, report=report),
            allow_nan=False, ensure_ascii=False, separators=(",", ":"))
        created.data.update()
    except Exception:
        _base._discard_created(created)
        for material in copies.values():
            if not material.users:
                bpy.data.materials.remove(material)
        raise
    return created, raw
