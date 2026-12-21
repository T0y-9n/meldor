# SPDX-License-Identifier: GPL-3.0-or-later
"""Bake evaluated meshes and return a packed preview with its measurements."""

import json
import math

import bpy

from . import baking


def _text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def _read(obj, graph, origin, unit, *, target=False, uv_map=None, color=False,
          color_attribute=None, as_cage=False):
    evaluated = obj.evaluated_get(graph)
    mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=graph)
    try:
        if not mesh or not mesh.polygons:
            raise ValueError(_text("A selected mesh has no surface.", "面のないメッシュが選ばれています。"))
        if (len(mesh.vertices) > baking._MAX_ITEMS or len(mesh.loops) > baking._MAX_ITEMS
                or any(p.loop_total > 32 for p in mesh.polygons)):
            raise ValueError(_text("Use at most 65,536 vertices and corners, with up to 32 corners per face.",
                                   "頂点と角はそれぞれ65,536個まで、1面の角は32個までにしてください。"))
        matrix = evaluated.matrix_world
        linear = matrix.to_3x3()
        det = linear.determinant()
        if not math.isfinite(det) or det == 0.0:
            raise ValueError(_text("Check the object scale. Its transform is singular.",
                                   "変換を逆算できません。オブジェクトの拡縮を確認してください。"))
        normal_matrix = linear.inverted().transposed()
        rows = [tuple(row) for row in matrix]
        # Subtract origins in double precision before adding local detail.
        offset = tuple(row[3] - v for row, v in zip(rows, origin))
        vertices = [tuple(unit * (offset[j] + sum(rows[j][k] * vertex.co[k] for k in range(3)))
                          for j in range(3)) for vertex in mesh.vertices]
        order = [tuple(poly.loop_indices) for poly in mesh.polygons]
        if det < 0:
            order = [row[::-1] for row in order]
        faces = [tuple(mesh.loops[i].vertex_index for i in row) for row in order]
        data = dict(positions=vertices, faces=faces)
        if as_cage:
            return data, None
        loops = [i for row in order for i in row]
        data["flat"] = [not poly.use_smooth for poly in mesh.polygons]
        source = mesh.corner_normals
        if len(source) != len(loops):
            raise ValueError(_text("The corner normals could not be read.", "面の角の法線を読み取れません。"))
        data["normals"] = [tuple((normal_matrix @ source[i].vector).normalized()) for i in loops]
        layer_name = None
        if target:
            layer = mesh.uv_layers.get(uv_map) if uv_map else mesh.uv_layers.active
            if layer is None:
                raise ValueError(_text("Choose a UV map on the target mesh.",
                                       "転写先のUVマップを指定してください。"))
            layer_name = layer.name
            data["uvs"] = [[tuple(layer.uv[i].vector) for i in loops]]
        if color:
            colors = mesh.color_attributes
            layer = colors.get(color_attribute) if color_attribute else colors.active_color
            if layer is None or layer.domain not in {'POINT', 'CORNER'}:
                raise ValueError(_text("Choose a point or corner color attribute on the source.",
                                       "転写元の頂点または面コーナーのカラー属性を指定してください。"))
            layer_name = layer.name
            indices = loops if layer.domain == 'CORNER' else [mesh.loops[i].vertex_index for i in loops]
            data["colors"] = [tuple(layer.data[i].color) for i in indices]
        return data, layer_name
    finally:
        evaluated.to_mesh_clear()


def _issues(result):
    report = result["report"]
    issues = []
    if report["hit"] == 0:
        issues.append(_text("No pixels received a sample.", "転写できた画素がありません。"))
    if report["missed"]:
        issues.append(_text("Missed rays {n}", "届かなかった光線 {n}本").format(n=report["missed"]))
    if report["overlap"] == "found":
        issues.append(_text("UV islands overlap.", "UVの島が重なっています。"))
    if report["overlap"] == "unknown":
        issues.append(_text("UV overlap check incomplete.", "UV重複検査が未完了です。"))
    if report["uv_collapsed"]:
        issues.append(_text("{n} collapsed UV triangles, starting at face {f}.",
                            "UVがつぶれた三角形が{n}枚あります。最初の面番号は{f}です。").format(
            n=report["uv_collapsed"], f=report["first_collapsed_face"]))
    if report["outside"]:
        issues.append(_text("Some UVs extend outside the tile.", "タイルの範囲を超えるUVがあります。"))
    if report["cage_inside"]:
        issues.append(_text("The cage does not enclose the target.", "ケージが転写先を包んでいません。"))
    if report["backfaces"]:
        issues.append(_text("Some rays hit back faces.", "裏面に当たった光線があります。"))
    if result["status"] != "done" and not issues:
        issues.append(_text("The bake is incomplete.", "焼き付けが完了していません。"))
    return issues


def bake_texture_object(high, low, *, kind="normal", width=512, height=512, cage=None,
                        uv_map=None, color_attribute=None, context=None, **options):
    """Return (packed float image, report). Keep both objects and their materials untouched.

    Distances and repetition offsets are in meters. A preview with accepted=False
    is available for diagnosis. Recheck it before using it as a texture.
    """
    context = context or bpy.context
    objects = (high, low) if cage is None else (high, low, cage)
    if (context.mode != 'OBJECT' or any(not isinstance(o, bpy.types.Object) or o.type != 'MESH'
            or o.mode != 'OBJECT' or context.view_layer.objects.get(o.name) != o for o in objects)
            or len(set(objects)) != len(objects)):
        raise ValueError(_text("Choose distinct meshes in the current view layer in Object Mode.",
                               "オブジェクトモードで現在のビューレイヤーの別々のメッシュを選んでください。"))
    if "uv_set" in options or (color_attribute and kind != "color"):
        raise ValueError(_text("Use uv_map by name and choose a color attribute only for a color bake.",
                               "UVは名前で指定し、カラー属性は色の焼き付けでだけ選んでください。"))
    unit = context.scene.unit_settings.scale_length
    graph = context.evaluated_depsgraph_get()
    origin = tuple(low.evaluated_get(graph).matrix_world.translation)
    target, uv = _read(low, graph, origin, unit, target=True, uv_map=uv_map)
    source, color = _read(high, graph, origin, unit, color=kind == 'color', color_attribute=color_attribute)
    shell = None if cage is None else _read(cage, graph, origin, unit, as_cage=True)[0]
    result = baking.bake_texture(target, source, width=width, height=height,
                                 kind=kind, cage=shell, **options)
    result["issues"] = _issues(result)
    result["accepted"] = not result["issues"] and result["status"] == "done"
    result["uv_map"], result["color_attribute"] = uv, color
    label = {"normal": ("Normal", "法線"), "ao": ("AO", "環境遮蔽"), "color": ("Color", "色")}[kind]
    name = low.name + " · " + _text(*label)
    if not result["accepted"]:
        name = _text("Review · ", "要確認・") + name
    image = bpy.data.images.new(name, width=width, height=height, alpha=True, float_buffer=True, is_data=True)
    try:
        image.colorspace_settings.name = 'Non-Color'
        image.alpha_mode = 'CHANNEL_PACKED'
        image.file_format = 'OPEN_EXR'
        image.pixels.foreach_set(result["pixels"])
        image.update()
        metadata = {key: result[key] for key in ("kind", "status", "accepted", "report", "uv_map",
                                                 "color_attribute", "width", "height")}
        metadata.update(source=high.name, target=low.name, flip_green=options.get("flip_green", False))
        image["meldor_texture"] = json.dumps(metadata, allow_nan=False, ensure_ascii=False)
        image.use_fake_user = True
        image.pack()
        if image.packed_file is None:
            raise RuntimeError(_text("The baked image could not be packed.", "焼き付けた画像を同梱できません。"))
        return image, result
    except Exception:
        bpy.data.images.remove(image, do_unlink=True)
        raise
