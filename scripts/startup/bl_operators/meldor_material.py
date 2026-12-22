# SPDX-License-Identifier: GPL-3.0-or-later
"""Bake material maps from the active mesh without changing its materials."""

from math import isfinite

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty

import meldor as m

from . import meldor_mesh_ui
from .meldor_mesh_ui import available, draw_fields, enum_items, mesh_object, text


_FUNCTION = "bake_material_object"
_CONTEXT = "Meldor Material Bake"
_SELECT = ("Select a mesh in Object Mode.", "オブジェクトモードでメッシュを選んでください。")
_UNAVAILABLE = ("Material baking is unavailable in this build.", "このビルドでは材質の焼き付けを利用できません。")
_FAILED = ("Could not bake the material. Check the UV map, material nodes and image settings.",
           "材質を焼き付けられませんでした。UVマップ、材質ノード、画像の設定を確認してください。")
_EDGES = (
    ('nearest', "Nearest Edge", "最も近い辺"),
    ('blender', "Compatible Edge Sampling", "互換方式の縁サンプリング"),
)
_FIELDS = {
    "create_copy": ("Connect Maps on a Copy", "複製に画像を接続",
                    "Create a hidden static copy with its own material. The original stays visible",
                    "専用の材質で静止メッシュを複製し、非表示にします。原物はそのまま表示します。"),
    "width": ("Width (px)", "幅（画素）", "Width of each map", "各画像の幅です。"),
    "height": ("Height (px)", "高さ（画素）", "Height of each map", "各画像の高さです。"),
    "margin": ("Margin (px)", "余白（画素）", "Extend baked values into the UV padding",
               "UV島の外側へ画像の値を広げる幅です。"),
    "ray_passes": ("AO and Bevel Passes", "AOとベベルの計算回数",
                   "Multiply ray samples for ambient occlusion and bevel on this mesh",
                   "このメッシュの陰影と角の丸みを計算する光線の数を増やします。"),
    "uv_map": ("UV Map", "UVマップ", "Leave blank to use the active UV map",
               "空欄ではアクティブなUVマップを使います。"),
    "edges": ("Edge Sampling", "縁のサンプリング",
              "Evaluate at the nearest edge or use the compatible sampling pattern inside the triangle",
              "最も近い辺で評価するか、互換方式で三角形の内側をサンプリングします。"),
}
_MAPS = (
    ("base_color", "Base Color", "基本色"),
    ("metal_rough", "Metallic and Roughness", "メタリックと粗さ"),
    ("normal", "Normal", "法線"),
    ("emission_map", "Emission", "発光"),
)
_OPTIONAL_MAPS = (
    (1, "clearcoat", "Coat", "コート"),
    (1, "clearcoat_normal", "Coat Normal", "コートの法線"),
    (2, "sheen", "Sheen", "光沢"),
    (4, "specular", "Specular", "鏡面反射"),
    (8, "transmission", "Transmission", "透過"),
)


def _maps(result):
    flags = result.get("extensions", 0)
    if type(flags) is not int or not 0 <= flags <= 15:
        raise _InputError(text("The material map list is invalid.", "材質の画像一覧が不正です。"))
    return _MAPS + tuple((key, en, ja) for bit, key, en, ja in _OPTIONAL_MAPS if flags & bit)


_COUNTS = (
    ("out_of_range", "Out-of-range colors or values {n:,} px", "範囲外の色または値 {n:,}画素"),
    ("implausible_base", "Implausible base color {n:,} px", "基本色が物理的な目安の範囲外 {n:,}画素"),
    ("turned_normals", "Reversed normals {n:,} px", "反転した法線 {n:,}画素"),
    ("seam_jumps", "UV seams with discontinuities {n:,}", "値が不連続なUV継ぎ目 {n:,}本"),
)


class _InputError(ValueError):
    pass


def _field(key, prop, **options):
    en, _ja, hint, _hint_ja = _FIELDS[key]
    return prop(name=en, description=hint, translation_context=_CONTEXT, **options)


def _review(result):
    checks = result.get("checks") or {}
    issues = []
    covered = checks.get("covered")
    if covered == 0:
        issues.append(text("No pixels were baked.", "焼き付けられた画素がありません。"))
    if checks.get("uv_overlap") == "found":
        issues.append(text("UV triangles overlap.", "UVの三角形が重なっています。"))
    elif checks.get("uv_overlap") == "unknown":
        issues.append(text("UV overlap check incomplete.", "UVの重なり検査が未完了です。"))
    if checks.get("missing_materials"):
        indices = result.get("missing_slots", checks.get("missing_indices", []))
        issues.append(text("No pixels for material slots ", "焼き付けが0画素の材質スロット ")
                      + ", ".join(map(str, indices)))
    if checks.get("varying_ior"):
        issues.append(text("The IOR varies within one material. Split it into separate materials.",
                           "同じ材質の中で屈折率が変わります。屈折率ごとに材質を分けてください。"))
    for key, en, ja in _COUNTS:
        count = checks.get(key, 0)
        if count:
            issues.append(text(en, ja).format(n=count))
    fine, sampled = checks.get("too_fine", 0), checks.get("fine_sampled", 0)
    if fine * 100 > sampled:
        issues.append(text("Undersampled detail {n:,} of {samples:,} sampled pixels",
                           "細かすぎる模様 {samples:,}画素中{n:,}画素").format(n=fine, samples=sampled))
    confirmed = type(covered) is int and covered > 0 and type(checks.get("passed")) is bool
    accepted = confirmed and checks["passed"] and result.get("accepted") is True and not issues
    if accepted:
        verdict = text("Inspection passed", "検査合格")
    elif not confirmed and covered != 0:
        verdict = text("Inspection unconfirmed", "検査は未確認")
        issues.append(text("Coverage or the inspection result was not reported.",
                           "焼き付けた画素数または検査結果が報告されていません。"))
    else:
        verdict = text("Inspection did not pass", "検査不合格")
        if not issues:
            issues.append(text("The inspection did not accept the maps.", "検査で画像が合格と判定されませんでした。"))
    return accepted, verdict, issues


def _show_result(operator, context, images, result):
    accepted, verdict, issues = _review(result)
    title = text("Packed {n} maps", "画像を{n}枚パックしました").format(n=len(images))
    size = f"{result['width']} × {result['height']}"
    status = [title, size, verdict]
    covered = (result.get("checks") or {}).get("covered")
    if type(covered) is int:
        status.append(text("Baked {n:,} px", "焼き付け {n:,}画素").format(n=covered))
    if result.get("copy_name"):
        status.append(text("Hidden copy · ", "非表示の複製 · ") + result["copy_name"])
    if result.get("optical_slots"):
        issues.append(text("Transmission and custom IOR are not stored in the maps.",
                           "画像に透過と独自の屈折率は含まれません。"))
    if result.get("unmapped"):
        issues.append(text("Kept only on the original · ", "元の材質にだけ残る設定 · ")
                      + ", ".join(result["unmapped"]))
    names = [f"{text(en, ja)} · {images[key].name}" for key, en, ja in _maps(result)]
    gain = result.get("emission_scale")
    scale = []
    if type(gain) in (int, float) and isfinite(gain):
        scale.append(text("Emission multiplier ×{gain:.6g}", "発光の復元倍率 ×{gain:.6g}").format(gain=gain))
    operator.report({'INFO'} if accepted and not issues else {'WARNING'}, " · ".join((*status, *issues, *scale)))
    if getattr(operator, "_show_maps", False) and context.window is not None:
        def draw(menu, _context):
            for line in (*status[1:], *names, *scale, *issues):
                menu.layout.label(text=line, translate=False)

        try:
            context.window_manager.popup_menu(draw, title=title, icon='IMAGE_DATA' if accepted else 'ERROR')
        except (RuntimeError, ReferenceError):
            pass


def _error(exc):
    report = getattr(exc, "report", {}) or {}
    if (report.get("stage") == "bake" and report.get("status") == "done"
            and report.get("accepted") is False and isinstance(report.get("checks"), dict)):
        _, verdict, issues = _review(report)
        return " · ".join((text("Bake finished. No maps were kept.", "計算完了。画像は保存していません。"),
                            verdict, *issues))
    if report or isinstance(exc, _InputError):
        return str(exc)
    return meldor_mesh_ui._localized_error(exc, _FAILED)


class OBJECT_OT_meldor_bake_material(bpy.types.Operator):
    bl_idname = "object.meldor_bake_material"
    caption = ("Meldor Bake Material", "Meldor 材質を焼き付ける")
    bl_label = caption[0]
    hint = ("Bake the surface and any supported optical layers into packed images.",
            "選択中の材質を焼き付け、透過やコートなどに必要な画像を自動で加えます。")
    bl_options = {'REGISTER', 'UNDO'}

    create_copy: _field("create_copy", BoolProperty, default=False, options={'SKIP_SAVE'})
    width: _field("width", IntProperty, default=512, min=1, max=1024)
    height: _field("height", IntProperty, default=512, min=1, max=1024)
    margin: _field("margin", IntProperty, default=8, min=0, max=64)
    ray_passes: _field("ray_passes", IntProperty, default=1, min=1, max=64, options={'SKIP_SAVE'})
    uv_map: _field("uv_map", StringProperty, options={'SKIP_SAVE'})
    edges: _field("edges", EnumProperty, items=enum_items(_EDGES), default='nearest')

    @classmethod
    def description(cls, _context, _properties):
        return text(*cls.hint)

    @classmethod
    def poll(cls, context):
        if not available(_FUNCTION):
            cls.poll_message_set(text(*_UNAVAILABLE))
            return False
        if context.mode != 'OBJECT' or mesh_object(context) is None:
            cls.poll_message_set(text(*_SELECT))
            return False
        return True

    def invoke(self, context, _event):
        self._source = mesh_object(context)
        self._show_maps = True
        return context.window_manager.invoke_props_dialog(
            self, width=490, title=text(*self.caption),
            confirm_text=text("Bake Material", "材質を焼き付ける"), translate=False,
        )

    def check(self, _context):
        return True

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        draw_fields(layout, self, ((key, *_FIELDS[key][:2]) for key in ("width", "height", "margin")))
        source = mesh_object(context)
        if source is not None:
            layout.prop_search(self, "uv_map", source.data, "uv_layers", text=text(*_FIELDS["uv_map"][:2]), translate=False)
            active = source.data.uv_layers.active
            if not self.uv_map and active is not None:
                layout.label(text=text("Active UV map · {name}", "アクティブなUVマップ · {name}").format(name=active.name),
                             translate=False)
        if source is not None and any(
                node.bl_idname in {"ShaderNodeAmbientOcclusion", "ShaderNodeBevel"}
                for slot in source.material_slots if slot.material and slot.material.node_tree
                for node in slot.material.node_tree.nodes):
            draw_fields(layout, self, (("ray_passes", *_FIELDS["ray_passes"][:2]),))
        draw_fields(layout, self, (("edges", *_FIELDS["edges"][:2]), ("create_copy", *_FIELDS["create_copy"][:2])))

    def execute(self, context):
        if not available(_FUNCTION):
            self.report({'ERROR'}, text(*_UNAVAILABLE))
            return {'CANCELLED'}
        try:
            source = mesh_object(context) if context.mode == 'OBJECT' else None
            if source is None:
                raise _InputError(text(*_SELECT))
            if getattr(self, "_source", source) != source:
                raise _InputError(text("The source mesh changed. Reopen Bake Material.",
                                       "元のメッシュが変わりました。材質の焼き付けを開き直してください。"))
            layers = source.data.uv_layers
            if self.uv_map and layers.get(self.uv_map) is None:
                raise _InputError(text("The source mesh has no UV map with that name.",
                                       "元のメッシュにその名前のUVマップがありません。"))
            if not self.uv_map and layers.active is None:
                raise _InputError(text("The source mesh needs an active UV map.",
                                       "元のメッシュにアクティブなUVマップが必要です。"))
            options = dict(uv_map=self.uv_map or None, width=self.width, height=self.height,
                           margin=self.margin, edges=self.edges, context=context, ray_passes=self.ray_passes)
            if self.create_copy:
                copy, images, result = m.bake_material_copy(source, **options)
                result["copy_name"] = copy.name
            else:
                images, result = m.bake_material_object(source, **options)
            size = (self.width, self.height)
            if result.get("status") != "done" or (result.get("width"), result.get("height")) != size:
                raise _InputError(text("The material bake did not finish at the requested size.",
                                       "指定の寸法で材質の焼き付けを完了できませんでした。"))
            maps = tuple(images.get(key) for key, _en, _ja in _maps(result))
            if (any(not isinstance(image, bpy.types.Image) or not image.packed_file or tuple(image.size) != size
                    for image in maps) or len({image.as_pointer() for image in maps}) != len(maps)
                    or len(maps) != len(images)):
                raise _InputError(text("The packed material maps are incomplete or have the wrong dimensions.",
                                       "材質の画像が不足しているか、指定した寸法と異なります。"))
        except (ValueError, RuntimeError, ReferenceError, TypeError, KeyError, AttributeError, ArithmeticError, OSError) as exc:
            self.report({'ERROR'}, _error(exc))
            return {'CANCELLED'}

        _show_result(self, context, images, result)
        return {'FINISHED'}

    @classmethod
    def register(cls):
        strings = {(context, en): ja for _key, en, ja in _EDGES for context in ("*", _CONTEXT)}
        strings["Operator", cls.bl_label] = cls.caption[1]
        for en, ja, hint, hint_ja in _FIELDS.values():
            strings[_CONTEXT, en] = ja
            strings[_CONTEXT, hint] = hint_ja
        bpy.app.translations.register(__name__, {"ja_JP": strings})

    @classmethod
    def unregister(cls):
        bpy.app.translations.unregister(__name__)


classes = (OBJECT_OT_meldor_bake_material,)
