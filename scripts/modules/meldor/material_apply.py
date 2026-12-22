# SPDX-License-Identifier: GPL-3.0-or-later
"""Connect a checked material bake on an independent static mesh."""

import math

import bpy

from .material_object import bake_material_object, _text


def _texture(tree, uv, image, x, y):
    node = tree.nodes.new('ShaderNodeTexImage')
    node.image = image
    node.location = x, y
    tree.links.new(uv.outputs["UV"], node.inputs["Vector"])
    return node.outputs["Color"]


def _extensions(tree, uv, bsdf, images):
    link = tree.links.new
    if "clearcoat" in images:
        coat = _texture(tree, uv, images["clearcoat"], -840, -790)
        split = tree.nodes.new("ShaderNodeSeparateColor")
        split.location = -400, -730
        split.mode = "RGB"
        link(coat, split.inputs[0])
        link(split.outputs[0], bsdf.inputs["Coat Weight"])
        link(split.outputs[1], bsdf.inputs["Coat Roughness"])
        normal = tree.nodes.new("ShaderNodeNormalMap")
        normal.space = "TANGENT"
        normal.uv_map = uv.uv_map
        normal.location = -400, -980
        link(_texture(tree, uv, images["clearcoat_normal"], -840, -1150), normal.inputs["Color"])
        link(normal.outputs["Normal"], bsdf.inputs["Coat Normal"])
    if "sheen" in images:
        sheen = _texture(tree, uv, images["sheen"], -840, -1530)
        bsdf.inputs["Sheen Weight"].default_value = 1.0
        link(sheen, bsdf.inputs["Sheen Tint"])
        link(sheen.node.outputs["Alpha"], bsdf.inputs["Sheen Roughness"])
    if "specular" in images:
        specular = _texture(tree, uv, images["specular"], -840, -1900)
        link(specular, bsdf.inputs["Specular Tint"])
        # The glTF specular channel holds twice the Principled level.
        level = tree.nodes.new("ShaderNodeMath")
        level.operation = "MULTIPLY"
        level.inputs[1].default_value = 0.5
        level.location = -400, -1880
        link(specular.node.outputs["Alpha"], level.inputs[0])
        link(level.outputs[0], bsdf.inputs["Specular IOR Level"])
    if "transmission" in images:
        transmission = _texture(tree, uv, images["transmission"], -840, -2270)
        split = tree.nodes.new("ShaderNodeSeparateColor")
        split.mode = "RGB"
        split.location = -400, -2200
        link(transmission, split.inputs[0])
        link(split.outputs[0], bsdf.inputs["Transmission Weight"])


def _shader(material, layer, images, strength, coat, has_alpha=False):
    material.use_nodes = True
    tree = material.node_tree
    nodes = tree.nodes
    nodes.clear()
    link = tree.links.new
    uv = nodes.new('ShaderNodeUVMap')
    uv.uv_map = layer
    uv.location = -1150, 0
    output = nodes.new('ShaderNodeOutputMaterial')
    output.location = 350, 200
    bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    bsdf.location = 0, 200
    for name, value in coat.items():
        bsdf.inputs[name].default_value = value
        if name in {"IOR", "Coat IOR"} and not math.isclose(
                bsdf.inputs[name].default_value, value, rel_tol=1e-6):
            raise ValueError(_text("The material IOR is outside the shader range.",
                                   "材質の屈折率がシェーダーの範囲を超えています。"))
    link(bsdf.outputs["BSDF"], output.inputs["Surface"])
    color = _texture(tree, uv, images["base_color"], -840, 670)
    packed = _texture(tree, uv, images["metal_rough"], -840, 320)
    normal = _texture(tree, uv, images["normal"], -840, -40)
    emission = _texture(tree, uv, images["emission_map"], -840, -410)
    link(color, bsdf.inputs["Base Color"])
    if has_alpha:
        link(color.node.outputs["Alpha"], bsdf.inputs["Alpha"])
    _extensions(tree, uv, bsdf, images)
    split = nodes.new('ShaderNodeSeparateColor')
    split.mode = 'RGB'
    split.location = -400, 290
    link(packed, split.inputs[0])
    link(split.outputs[1], bsdf.inputs["Roughness"])
    link(split.outputs[2], bsdf.inputs["Metallic"])
    convert = nodes.new('ShaderNodeNormalMap')
    convert.location = -400, -30
    convert.space = 'TANGENT'
    convert.uv_map = layer
    link(normal, convert.inputs["Color"])
    link(convert.outputs["Normal"], bsdf.inputs["Normal"])
    link(emission, bsdf.inputs["Emission Color"])
    bsdf.inputs["Emission Strength"].default_value = strength
    if not math.isclose(bsdf.inputs["Emission Strength"].default_value, strength, rel_tol=1e-6):
        raise ValueError(_text("The emission multiplier is too large.", "発光倍率が大きすぎます。"))


def _publish(obj, context, images, report):
    if not report["accepted"] or not report["checks"]["passed"]:
        raise ValueError(_text("The material did not pass its checks.", "材質が検査に合格しませんでした。"))
    mesh = copy = None
    materials = []
    try:
        mesh = obj.data.copy()
        layer = mesh.uv_layers[report["uv_map"]]
        layer.active_render = True
        mesh.uv_layers.active = layer
        label = obj.name + _text(" · Baked PBR", " · 焼付済みPBR")
        # Share the maps. Distinct coat settings and IOR need separate shaders.
        if len(mesh.polygons) != len(report["face_material"]):
            raise ValueError(_text("The evaluated face count changed.", "評価後に面数が変わりました。"))
        mesh.materials.clear()
        indices, groups = [], {}
        for coat in report["coats"]:
            key = tuple(sorted(coat.items()))
            if key not in groups:
                groups[key] = len(materials)
                material = bpy.data.materials.new(label)
                materials.append(material)
                _shader(material, layer.name, images, report["emission_scale"], coat,
                        report.get("has_alpha", False))
                mesh.materials.append(material)
            indices.append(groups[key])
        mesh.polygons.foreach_set("material_index", [indices[i] for i in report["face_material"]])
        mesh.update()
        copy = bpy.data.objects.new(label, mesh)
        context.scene.collection.objects.link(copy)
        copy.matrix_world = obj.matrix_world
        context.view_layer.update()
        if any(not math.isclose(a, b, abs_tol=1e-6, rel_tol=1e-6)
               for u, v in zip(copy.matrix_world, obj.matrix_world)
               for a, b in zip(u, v)):
            raise ValueError(_text("Apply shear on a copy first.", "作業用の複製でせん断変形を適用してください。"))
        if context.view_layer.objects.get(copy.name) != copy:
            raise ValueError(_text("The new copy is outside the view layer.", "作成した複製を表示できません。"))
        copy.hide_render = True
        for view in context.scene.view_layers:
            if view.objects.get(copy.name) == copy:
                copy.hide_set(True, view_layer=view)
        for image in images.values():
            image.use_fake_user = False
        return copy
    except BaseException:
        if copy is not None:
            bpy.data.objects.remove(copy, do_unlink=True)
        if mesh is not None and not mesh.users:
            bpy.data.meshes.remove(mesh)
        for material in materials:
            if not material.users:
                bpy.data.materials.remove(material)
        raise


def bake_material_copy(obj, *, uv_map=None, width=512, height=512, margin=8,
                       edges="nearest", context=None, extended=None, ray_passes=1):
    """Return (hidden copy, images, report) for a static mesh. Leave the source intact.

    Materials with identical scalar properties share a shader. The normal
    maps use tangent-space +Y. A copy requires all active inputs to be
    representable by the selected maps and constants.
    """
    context = context or bpy.context
    if (obj is None or obj.type != 'MESH' or obj.mode != 'OBJECT' or obj.modifiers
            or obj.data.shape_keys or obj.instance_type != 'NONE' or obj.find_armature()
            or not context.scene.collection.is_editable):
        raise ValueError(_text("Choose a static mesh without modifiers or shape keys.",
                               "モディファイアーとシェイプキーがない静止メッシュを選んでください。"))
    images, report = bake_material_object(obj, uv_map=uv_map, width=width, height=height,
                                          margin=margin, edges=edges, context=context, extended=extended,
                                          ray_passes=ray_passes)
    try:
        if report.get("unmapped"):
            names = ", ".join(report["unmapped"])
            raise ValueError(_text(f"Keep the source shader. These inputs have no map: {names}.",
                                   f"画像に残せない設定があるため、複製を中止しました（{names}）。"))
        if report["optical_slots"]:
            slots = ", ".join(map(str, report["optical_slots"]))
            raise ValueError(_text(f"Four maps cannot reproduce transmission or custom IOR in slots {slots}.",
                                   f"スロット {slots} の透過か屈折率は4枚の画像で再現できません。"))
        copy = _publish(obj, context, images, report)
    except BaseException:
        for image in images.values():
            bpy.data.images.remove(image, do_unlink=True)
        raise
    return copy, images, report
