# SPDX-License-Identifier: GPL-3.0-or-later
"""Bake the evaluated surface of an object into packed linear maps."""

from array import array
from itertools import islice
from math import isfinite

import bpy

from . import baking, material_nodes, material_textures, mesh_material


_MAX_MESH_ITEMS = 65_536
_MAX_IMAGE_SIDE = mesh_material._MAX_SIDE
_MAX_IMAGE_PIXELS = baking._MAX_PIXELS
_MAX_GRAPH_NODES = mesh_material._MAX_TOTAL_NODES
_MAPS = {
    "base_color": ("Base Color", "ベースカラー", "Linear Rec.709"),
    "metal_rough": ("Metallic and Roughness", "メタリックと粗さ", "Non-Color"),
    "normal": ("Normal", "法線", "Non-Color"),
    "emission_map": ("Emission", "発光", "Linear Rec.709"),
}
_EXTRA_MAPS = {
    "clearcoat": ("Coat Weight and Roughness", "コートの強さと粗さ", "Non-Color"),
    "clearcoat_normal": ("Coat Normal", "コートの法線", "Non-Color"),
    "sheen": ("Sheen", "光沢", "Linear Rec.709"),
    "specular": ("Specular", "鏡面反射", "Linear Rec.709"),
    "transmission": ("Transmission", "透過", "Non-Color"),
}
_UNMAPPED = (
    (1, "Coat Tint", "コートの色"),
    (2, "Subsurface", "サブサーフェス"),
    (4, "Diffuse Roughness", "拡散反射の粗さ"),
    (8, "Anisotropy", "異方性"),
    (16, "Thin Film", "薄膜"),
    (32, "Dispersion", "分散"),
)


def _maps(result):
    return {**_MAPS, **{key: _EXTRA_MAPS[key] for bit, key in mesh_material._EXTENSION_MAPS
                        if result.get("extensions", 0) & bit}}


def _text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def _error(en, ja, stage, **details):
    error = ValueError(_text(en, ja))
    error.report = {"stage": stage, **details}
    return error


def _reason(cause):
    if not hasattr(cause, "reason_en"):
        return str(cause)
    detail = [str(getattr(cause, key)) for key in ("node", "socket", "setting")
              if getattr(cause, key, None) is not None]
    return " · ".join((_text(cause.reason_en, cause.reason_ja), *detail))


def _settings(uv_map, width, height, margin, edges):
    if uv_map is not None and (not isinstance(uv_map, str) or not uv_map):
        raise _error("Specify a UV map by name.", "UVマップを名前で指定してください。", "input")
    if (any(type(side) is not int or not 1 <= side <= _MAX_IMAGE_SIDE for side in (width, height))
            or width * height > _MAX_IMAGE_PIXELS):
        raise _error("Use image sides of 1 to 1,024 and at most 1,048,576 pixels per image.",
                     "画像の各辺は1〜1,024、1枚あたり1,048,576画素以下にしてください。", "input")
    if type(margin) is not int or not 0 <= margin <= 64:
        raise _error("Use a margin of 0 to 64 pixels.",
                     "余白には0〜64画素を指定してください。", "input")
    if not isinstance(edges, str) or edges not in ("nearest", "blender"):
        raise _error("Choose nearest or blender for edge sampling.",
                     "縁のサンプリングには nearest または blender を指定してください。", "input")


def _mesh_data(mesh, slots, uv_map):
    nv, nc, nf = len(mesh.vertices), len(mesh.loops), len(mesh.polygons)
    if not (3 <= nv <= _MAX_MESH_ITEMS and 3 <= nc <= _MAX_MESH_ITEMS and 1 <= nf <= nc // 3):
        raise _error("Choose a mesh with faces and at most 65,536 vertices and corners each.",
                     "面があり、頂点と面の角がそれぞれ65,536個以下のメッシュを選んでください。", "mesh")
    layer = mesh.uv_layers.active if uv_map is None else mesh.uv_layers.get(uv_map)
    if layer is None:
        raise _error("The requested UV map is missing.", "指定されたUVマップがありません。",
                     "uv", uv_map=uv_map)
    uv_source, normal_source = layer.uv, mesh.corner_normals
    if len(uv_source) != nc or len(normal_source) != nc:
        raise _error("The UV map or corner normals do not match the face corners.",
                     "UVマップまたは角の法線の数が、面の角の数と一致しません。", "mesh", uv_map=layer.name)

    positions = [tuple(vertex.co) for vertex in mesh.vertices]
    if any(not -1e6 <= value <= 1e6 for pos in positions for value in pos):
        raise _error("Local mesh coordinates are non-finite or out of range.",
                     "メッシュのローカル座標に有限でない値か範囲外の値があります。", "mesh")

    faces, uvs, normals, flat, face_slots = [], [], [], [], []
    slot_faces = {}
    slot_count = len(slots)
    start = 0
    for face, poly in enumerate(mesh.polygons):
        count = poly.loop_total
        if poly.loop_start != start or not 3 <= count <= 32 or start + count > nc:
            raise _error(f"Face {face} has an invalid corner range or more than 32 corners.",
                         f"面 {face} の角の範囲が不正か、角が32個を超えています。", "mesh", face=face)
        order = range(start, start + count)
        indices = tuple(mesh.loops[i].vertex_index for i in order)
        if len(set(indices)) != count or any(not 0 <= index < nv for index in indices):
            raise _error(f"Face {face} has invalid vertex references.",
                         f"面 {face} に不正な頂点参照があります。", "mesh", face=face)

        slot = poly.material_index
        if not 0 <= slot < min(slot_count, _MAX_MESH_ITEMS):
            raise _error(f"Face {face} refers to an invalid material slot {slot}.",
                         f"面 {face} は範囲外の材質スロット {slot} を参照しています。",
                         "material", face=face, slot=slot)
        face_slots.append(slot)
        slot_faces.setdefault(slot, face)

        corners_uv = [tuple(uv_source[i].vector) for i in order]
        corners_normal = [tuple(normal_source[i].vector) for i in order]
        if (any(not -1e6 <= v <= 1e6 for uv in corners_uv for v in uv)
                or any(not isfinite(v) for normal in corners_normal for v in normal)):
            raise _error(f"Face {face} has an invalid UV coordinate or corner normal.",
                         f"面 {face} に不正なUV座標または角の法線があります。", "mesh", face=face)
        faces.append(indices)
        uvs.extend(corners_uv)
        normals.extend(corners_normal)
        flat.append(not poly.use_smooth)
        start += count
    if start != nc:
        raise _error("Some mesh corners are outside the face ranges.",
                     "どの面にも属さない角があります。", "mesh")

    # RNA can walk the collection for each indexed access. Read used slots in one pass.
    used = {slot: entry.material for slot, entry in enumerate(islice(slots, max(slot_faces) + 1))
            if slot in slot_faces}
    materials, material_indices, slot_indices = [], {}, {}
    for slot, face in slot_faces.items():
        material = used.get(slot)
        if material is None:
            raise _error(f"Face {face} has no material in slot {slot}.",
                         f"面 {face} の材質スロット {slot} に材質がありません。",
                         "material", face=face, slot=slot)
        if material not in material_indices:
            material_indices[material] = len(materials)
            materials.append((slot, material))
        slot_indices[slot] = material_indices[material]
    data = dict(positions=positions, faces=faces, uvs=[uvs], normals=normals, flat=flat)
    render_uv = next((uv.name for uv in mesh.uv_layers if uv.active_render), None)
    return data, layer.name, render_uv, materials, [slot_indices[slot] for slot in face_slots]


def _read(obj, context, uv_map, extended):
    if (not isinstance(obj, bpy.types.Object) or obj.type != 'MESH' or obj.mode != 'OBJECT'
            or context.mode != 'OBJECT' or context.view_layer is None
            or context.view_layer.objects.get(obj.name) != obj):
        raise _error("Choose a mesh in the current view layer in Object Mode.",
                     "オブジェクトモードで現在のビューレイヤーにあるメッシュを指定してください。", "input")
    graph = context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(graph)
    try:
        mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=graph)
        if mesh is None:
            raise _error("The evaluated object has no mesh surface.",
                         "評価後のオブジェクトにメッシュの面がありません。", "mesh")
        data, layer, render_uv, materials, assignment = _mesh_data(mesh, evaluated.material_slots, uv_map)
        uv_check = _check_uv(data)
        names = [layer] + [uv.name for uv in mesh.uv_layers if uv.name != layer]
        textures = material_textures.TextureSet(names, render_uv)
        if extended is not True:
            try:
                graphs = _graphs(materials, layer, render_uv, textures)
            except ValueError as exc:
                if extended is False or getattr(exc.__cause__, "code", "") not in {
                        "node", "socket", "surface", "setting", "image"}:
                    raise
                extended = True
            else:
                # The image path keeps its UV bindings. A procedural material
                # with optical inputs needs a map or one IOR per material.
                extended = extended is None and not textures.images and any(
                    _uses_optics(graph) for graph in graphs)
        if extended:
            textures = material_textures.TextureSet(names, render_uv)
            graphs = _graphs(materials, layer, render_uv, None)
        # Read only referenced layers while the evaluated mesh is alive.
        for name in textures.layers[1:]:
            source = mesh.uv_layers[name].uv
            coords = [tuple(item.vector) for item in source]
            if (len(coords) != len(mesh.loops)
                    or any(not -1e6 <= value <= 1e6 for pair in coords for value in pair)):
                raise _error(f"Invalid source coordinates on UV map {name}.",
                             f"元のUVマップ {name} に不正な座標があります。", "uv", uv_map=name)
            data["uvs"].append(coords)
        slots = [slot for slot, _ in materials]
        return data, layer, slots, assignment, uv_check, graphs, textures, extended
    finally:
        evaluated.to_mesh_clear()


def _check_uv(mesh):
    # The transfer baker checks the same UV triangles before trying any
    # pixels. At 1x1 only its UV diagnostics are relevant.
    source = {"positions": mesh["positions"], "faces": mesh["faces"]}
    try:
        report = baking.bake_texture(mesh, source, kind="normal", width=1, height=1, margin=0)["report"]
        if not isinstance(report, dict):
            raise ValueError(_text("No UV diagnostics were returned.", "UVの診断結果が返りませんでした。"))
    except (ValueError, RuntimeError, KeyError, TypeError) as cause:
        raise _error(f"Could not check UVs. {cause}", f"UVを検査できませんでした。{cause}",
                     "uv", detail=str(cause), upstream=getattr(cause, "report", getattr(cause, "diagnostic", None))) from cause

    overlap, collapsed, outside = (report.get(key) for key in ("overlap", "uv_collapsed", "outside"))
    issues = []
    if overlap == "found":
        issues.append(_text("UV triangles overlap.", "UVの三角形が重なっています。"))
    elif overlap != "none":
        issues.append(_text("The UV overlap check did not finish.", "UVの重なり検査が完了していません。"))
    if type(collapsed) is not int or type(outside) is not int or collapsed < 0 or outside < 0:
        issues.append(_text("The UV diagnostics are incomplete.", "UVの診断結果がそろっていません。"))
    else:
        if collapsed:
            face = report.get("first_collapsed_face")
            issues.append(_text(f"{collapsed} UV triangles have collapsed. First face {face}.",
                                f"面積のないUV三角形が{collapsed}個あります。最初に該当する面は {face} です。"))
        if outside:
            issues.append(_text(f"{outside} UV triangles extend outside the 0–1 tile.",
                                f"0〜1の範囲から出ているUV三角形が{outside}個あります。"))
    if issues:
        message = " ".join(issues)
        raise _error(message, message, "uv", uv_check=report)
    return report


def _uses_optics(graph):
    inputs = graph[-1]["inputs"]
    return inputs.get(3, 1.5) != 1.5 or inputs.get(5, 0.0) != 0.0


def _graphs(materials, uv_map, render_uv, textures):
    if len(materials) > mesh_material._MAX_GRAPHS:
        raise _error("Use at most 128 materials per mesh.", "1メッシュの材質は128個までです。", "material")
    graphs = []
    nodes = 0
    for slot, material in materials:
        try:
            graph = material_nodes.graph_for_material(material, uv_map=uv_map, render_uv=render_uv,
                                                      textures=textures, extended=textures is None)
        except (ValueError, RuntimeError) as cause:
            raise _error(f"Could not read material slot {slot}. {_reason(cause)}",
                         f"材質スロット {slot} を読み取れませんでした。{_reason(cause)}",
                         "material", slot=slot, detail=str(cause),
                         upstream=getattr(cause, "report", getattr(cause, "diagnostic", None))) from cause
        nodes += len(graph)
        if not graph or nodes > _MAX_GRAPH_NODES:
            raise _error("Use nonempty material graphs with at most 2,048 nodes in total.",
                         "空の材質グラフは使用できません。ノードは全材質で合計2,048個以下にしてください。",
                         "material", slot=slot, nodes=nodes)
        graphs.append(graph)
    return graphs


def _validate_result(result, width, height, diagnostics):
    diagnostics.update((key, result.get(key)) for key in ("status", "accepted", "checks", "emission_scale"))
    checks = diagnostics["checks"]
    if (diagnostics["status"] != "done" or diagnostics["accepted"] is not True
            or not isinstance(checks, dict) or checks.get("passed") is not True):
        raise _error("The material bake failed its checks.",
                     "材質の焼き付けが検査に合格しませんでした。", "bake", **diagnostics)
    n = width * height
    try:
        mask, scale = result["mask"], result["emission_scale"]
        if (result["width"] != width or result["height"] != height
                or not isfinite(scale) or scale < 1 or len(mask) != n
                or any(value not in (0, 1, 2) for value in mask) or 1 not in mask):
            raise ValueError("dimensions, emission scale, or mask")
        for key in _maps(result):
            pixels = result[key]
            if len(pixels) != n * 4 or any(not 0 <= value <= 1 for value in pixels):
                raise ValueError(key)
    except (TypeError, ValueError, KeyError, OverflowError) as cause:
        raise _error(f"The material bake returned invalid image data ({cause}).",
                     f"材質の焼き付けから不正な画像データが返りました（{cause}）。",
                     "bake", **diagnostics) from cause


def _fill_image(image, pixels, colorspace, *, packed_channels=False):
    image.colorspace_settings.name = colorspace
    image.alpha_mode = 'CHANNEL_PACKED' if packed_channels or colorspace == 'Non-Color' else 'STRAIGHT'
    image.file_format = 'OPEN_EXR'
    buffer = pixels if isinstance(pixels, array) and pixels.typecode == 'f' else array('f', pixels)
    image.pixels.foreach_set(buffer)
    image.update()
    image.pack()
    if image.packed_file is None:
        raise ValueError(_text("The image could not be packed.", "画像を同梱できませんでした。"))


def _pack_images(name, width, height, result, diagnostics):
    images = {}
    complete = False
    try:
        for key, (en, ja, colorspace) in _maps(result).items():
            image = bpy.data.images.new(f"{name} · {_text(en, ja)}", width=width, height=height,
                                        alpha=True, float_buffer=True, is_data=colorspace == 'Non-Color')
            images[key] = image
            # Straight RGB must not be premultiplied a second time when a
            # packed EXR with alpha is opened in a new session.
            if key in {"sheen", "specular"} or (key == "base_color" and result.get("has_alpha")):
                _fill_image(image, result[key], colorspace, packed_channels=True)
            else:
                _fill_image(image, result[key], colorspace)
        for key, image in images.items():
            image.use_fake_user = True
        complete = True
        return images
    except Exception as cause:
        raise _error(f"Could not pack image {key}. {cause}",
                     f"画像 {key} を同梱できませんでした。{cause}",
                     "pack", image=key, detail=str(cause), **diagnostics) from cause
    finally:
        if not complete:
            for image in images.values():
                bpy.data.images.remove(image, do_unlink=True)


def bake_material_object(obj, *, uv_map=None, width=512, height=512, margin=8,
                         edges='nearest', context=None, extended=None, ray_passes=1):
    """Return (images, result) for the evaluated local mesh, without assigning images.

    Use the active UV map when uv_map is None. The bake uses the evaluated
    mesh surface in local coordinates. Images may have up to 1,048,576 pixels
    each, with sides up to 1,024. By default the surface selects the required
    maps. Set extended=True for the full procedural shader or False for the
    four-map path with source image bindings. All images are packed after
    the UV and material checks pass. ValueError.report describes the failed stage.
    The result retains emission_scale for later use. Increase ray_passes
    for a smoother Ambient Occlusion or Bevel bake on the evaluated mesh.
    """
    if extended is not None and type(extended) is not bool:
        raise _error("Use True, False or None for extended.", "extended は True、False、None から指定してください。", "input")
    _settings(uv_map, width, height, margin, edges)
    if context is None:
        context = bpy.context
    try:
        mesh, layer, slots, face_material, uv_check, graphs, textures, extended = _read(
            obj, context, uv_map, extended)
    except (RuntimeError, ReferenceError) as cause:
        raise _error(f"Could not read the evaluated mesh. {cause}",
                     f"評価後のメッシュを読み取れませんでした。{_reason(cause)}",
                     "mesh", detail=str(cause)) from cause
    omitted = [] if extended else [slot for slot, graph in zip(slots, graphs) if _uses_optics(graph)]
    diagnostics = {"uv_map": layer, "uv_check": uv_check,
                   "texture_layers": textures.layers, "source_images": len(textures.images)}
    inputs = {"images": textures.images, "bindings": textures.bindings} if textures.images else {}
    if extended:
        inputs["extended"] = True
    inputs["ray_passes"] = ray_passes
    try:
        result = mesh_material.bake_materials(mesh, graphs, face_material, width=width, height=height,
                                              uv_set=0, margin=margin, edges=edges, **inputs)
    except (ValueError, RuntimeError) as cause:
        raise _error(f"Could not bake the object materials. {_reason(cause)}",
                     f"オブジェクトの材質を焼き付けられませんでした。{_reason(cause)}",
                     "bake", detail=str(cause), upstream=getattr(cause, "report", getattr(cause, "diagnostic", None)),
                     **diagnostics) from cause
    if not isinstance(result, dict):
        raise _error("The material baker did not return a result.",
                     "材質の焼き付け結果が返りませんでした。", "bake", **diagnostics)
    lost = (result.get("checks") or {}).get("missing_indices", ())
    diagnostics["missing_slots"] = [slots[i] for i in lost]
    _validate_result(result, width, height, diagnostics)
    result = {**result, "uv_map": layer, "uv_check": uv_check, "optical_slots": omitted,
              "material_slots": slots, "face_material": face_material, "coats": textures.coats,
              "texture_layers": textures.layers,
              "source_images": len(textures.images)}
    if extended:
        result["ray_passes"] = ray_passes
        checks = result["checks"]
        result["unmapped"] = [_text(en, ja) for bit, en, ja in _UNMAPPED if checks["not_in_maps"] & bit]
        result["coats"] = []
        for graph, bounds in zip(graphs, checks["ior_range"], strict=True):
            properties = {"IOR": (bounds[0] + bounds[1]) * 0.5}
            # Coat IOR is a scalar on a Blender material, not an image channel.
            layers = [node["inputs"] for node in graph if node["kind"] == "principled_full"
                      and node["inputs"].get(20, 0) != 0]
            iors = [layer.get(22, 1.5) for layer in layers]
            if iors:
                if all(type(v) in (int, float) and v == iors[0] for v in iors):
                    properties["Coat IOR"] = iors[0]
                else:
                    result["unmapped"].append(_text("Coat IOR", "コートの屈折率"))
            result["coats"].append(properties)
        result["has_alpha"] = any(a != 1.0 for a in result["base_color"][3::4])
    images = _pack_images(obj.name, width, height, result, diagnostics)
    return images, result
