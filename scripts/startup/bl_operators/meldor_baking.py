# SPDX-License-Identifier: GPL-3.0-or-later
"""Mesh Tools interface for the packed-image texture bake."""

import json
import math

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty

import meldor as m

from .meldor_mesh_ui import (
    VIEW3D_MT_meldor_mesh_tools, available, draw_fields, enum_items, mesh_object, text,
)


_CONTEXT = "Meldor Texture Bake"
_FUNCTION = "bake_texture_object"
_KIND = (
    ('normal', "Tangent-Space Normal", "接空間法線"),
    ('ao', "Ambient Occlusion", "環境遮蔽"),
    ('color', "Emission Color", "発光色"),
)
_MARGIN = (
    ('extend', "Extend", "延長"),
    ('adjacent', "Adjacent Faces", "隣接面"),
)
_FIELDS = {
    "kind": (("Bake Type", "焼き付けの種類"),
             ("Choose the texture to generate", "生成するテクスチャの種類を選びます。")),
    "width": (("Width", "幅"), ("Image width in pixels", "画像の幅を画素数で指定します。")),
    "height": (("Height", "高さ"), ("Image height in pixels", "画像の高さを画素数で指定します。")),
    "cage_name": (("Cage", "ケージ"),
                  ("Optional third mesh with the same topology and vertex order as the low mesh",
                   "任意の投射用メッシュです。低精細側と同じ頂点順、面順、面構成が必要です。")),
    "uv_map": (("Low Mesh UV Map", "低精細側のUVマップ"),
               ("Leave empty to use the active UV map on the low mesh",
                "空欄の場合は低精細側のアクティブUVマップを使います。")),
    "color_attribute": (("High Mesh Color Attribute", "高精細側のカラー属性"),
                        ("Choose the source color attribute on the high mesh",
                         "高精細側にある焼き付け元のカラー属性を選びます。")),
    "extrusion": (("Ray Start Offset", "投射開始位置の押し出し"),
                  ("Move the ray start outward along the low mesh normal when no cage is used",
                   "ケージを使わない場合に、低精細側の法線方向へ投射の開始位置をずらします。")),
    "max_distance": (("Ray Distance Limit", "投射距離の上限"),
                     ("Use zero for unlimited ray distance", "0では投射距離を制限しません。")),
    "margin": (("Margin", "余白"),
               ("Extend the bake around UV islands by this many pixels", "UV島の周囲を埋める幅を画素数で指定します。")),
    "margin_kind": (("Margin Method", "余白の処理方法"),
                    ("Extend edge pixels or sample across adjacent faces", "端の画素を延長するか、隣接面から色を読み取ります。")),
    "ao_samples": (("AO Samples", "環境遮蔽のサンプル数"),
                   ("Number of rays sampled per baked pixel", "焼き付ける画素ごとに調べる光線の本数です。")),
    "ao_distance": (("AO Distance", "環境遮蔽の距離"),
                    ("Maximum distance at which geometry can occlude the surface", "形状が面を遮ると判定する最大距離です。")),
    "seed": (("Random Seed", "乱数の種"),
             ("Enter a decimal integer from 0 to 18446744073709551615",
              "0から18446744073709551615までの10進整数を入力します。")),
    "normalize_color": (("Normalize HDR Color", "HDR色を正規化"),
                        ("Scale RGB to fit a maximum of one and report the original gain",
                         "RGBの最大値が1を超えるときは縮小し、元に戻すための倍率を表示します。")),
    "repeat_offsets": (("High Mesh Repeat Offsets", "高精細側の反復オフセット"),
                       ("Enter up to 64 XYZ offsets as a JSON array, such as [[2, 0, 0], [-2, 0, 0]]",
                        "高精細側を複製して投射に使うXYZ移動量です。[[2, 0, 0], [-2, 0, 0]] の形で64組まで入力します。")),
    "wrap_u": (("Wrap Margins in U", "余白をU方向に循環"),
               ("Join the left and right edges for margin sampling and filling",
                "余白の読み取りと塗り足しで、画像の左右の端をつなぎます。")),
    "flip_green": (("Flip Normal Green", "法線画像の緑を反転"),
                   ("Invert the green channel of the tangent-space normal map", "接空間法線画像の緑チャネルを反転します。")),
    "overlap_work": (("UV Overlap Check Budget", "UV重複検査の作業上限"),
                     ("An unfinished overlap check leaves the image unaccepted", "重複検査を完了できなかった画像は合格になりません。")),
}
_SELECT = (
    "In Object Mode, select the high mesh and make the low mesh active. A third selection must be the named cage.",
    "オブジェクトモードで高精細側も選択し、低精細側をアクティブにしてください。3つ目を選ぶ場合はケージに指定してください。",
)
_UNAVAILABLE = ("Texture baking is unavailable in this build.", "このビルドではテクスチャの焼き付けを利用できません。")
_FAILED = ("Texture baking failed. Check the meshes and settings.",
           "テクスチャを焼き付けられませんでした。メッシュと設定を確認してください。")
_ERRORS = {
    "invalid settings": "焼き付けの設定が不正です。",
    "invalid counts, UV set, or cage topology": "メッシュの要素数、UVマップ、ケージの面構成を確認してください。",
    "invalid coordinate": "無効な座標があります。",
    "invalid face": "無効な面があります。",
    "pixel or calculation limit exceeded": "画素数か計算量の上限を超えました。",
    "high mesh needs corner colors": "高精細側のカラー属性が必要です。",
    "low mesh lacks the requested UV set": "低精細側の指定UVマップが見つかりません。",
}


def _field(key, prop, **kwargs):
    label, hint = _FIELDS[key]
    return prop(name=label[0], description=hint[0], translation_context=_CONTEXT, **kwargs)


def _draw(layout, operator, *keys):
    draw_fields(layout, operator, ((key, *_FIELDS[key][0]) for key in keys))


def _selected(context):
    low = mesh_object(context) if context.mode == 'OBJECT' else None
    if low is None:
        return None, ()
    others = tuple(obj for obj in context.selected_objects if obj != low)
    if len(others) not in (1, 2) or any(obj.type != 'MESH' for obj in others):
        return None, ()
    return low, others


def _sources(context, cage_name):
    low, others = _selected(context)
    if low is None:
        raise ValueError(text(*_SELECT))
    cage = None
    if cage_name:
        cage = context.view_layer.objects.get(cage_name)
        if cage is None or cage.type != 'MESH' or cage == low:
            raise ValueError(text("Choose a separate mesh as the cage in this view layer.",
                                  "現在のビューレイヤーで、低精細側とは別のメッシュをケージに指定してください。"))
    highs = [obj for obj in others if obj != cage]
    if len(highs) != 1:
        raise ValueError(text(*_SELECT))
    return highs[0], low, cage


def _read_seed(value):
    if not value.isascii() or not value.isdecimal() or len(value) > 20 or int(value) >= 1 << 64:
        raise ValueError(text("The random seed is out of range.", "乱数の種が指定範囲外です。"))
    return int(value)


def _read_offsets(value):
    message = text("Enter up to 64 valid XYZ offsets as a JSON array.",
                   "有効なXYZ移動量をJSON配列で64組まで入力してください。")
    try:
        rows = json.loads(value) if value.strip() else []
    except (ValueError, RecursionError) as exc:
        raise ValueError(message) from exc
    if type(rows) is not list or len(rows) > 64:
        raise ValueError(message)
    for row in rows:
        if (type(row) is not list or len(row) != 3
                or any(type(v) not in (int, float) or not -1_000_000 <= v <= 1_000_000 for v in row)):
            raise ValueError(message)
    return tuple(tuple(row) for row in rows)


def _review(result):
    diagnostic = result["report"]
    issues = list(result["issues"])
    overlap = diagnostic.get("overlap")
    checked = (result.get("status") == "done" and overlap == "none"
               and diagnostic.get("covered") == diagnostic.get("hit")
               and all(diagnostic.get(key) == 0 for key in ("outside", "missed", "backfaces", "cage_inside", "uv_collapsed")))
    accepted = result.get("accepted") is True and checked and not issues
    if not accepted and not issues:
        issues.append(text("Acceptance could not be confirmed.", "合格を確認できませんでした。"))
    result["accepted"] = accepted
    result["issues"] = issues


def _show_result(operator, context, image, result):
    accepted = result["accepted"]
    title = text("Bake Accepted", "焼き付け合格") if accepted else text("Inspection Image", "確認用の画像")
    message = text("{title} · {name}", "{title} · {name}").format(title=title, name=image.name)
    notes = list(result["issues"])
    scale = result["report"].get("color_scale", 1.0)
    if result["kind"] == "color" and math.isfinite(scale) and scale > 1.0:
        notes.append(text("RGB restoration gain ×{gain:.6g}", "RGBの復元倍率 ×{gain:.6g}").format(gain=scale))
    level = {'INFO'} if accepted else {'WARNING'}
    if notes and context.window is not None:
        def draw(menu, _context):
            menu.layout.label(text=message, translate=False)
            for note in notes:
                menu.layout.label(text=note, translate=False)

        try:
            context.window_manager.popup_menu(draw, title=title, icon='IMAGE_DATA' if accepted else 'ERROR')
        except (RuntimeError, ReferenceError):
            pass
    operator.report(level, " · ".join((message, *notes)))


class OBJECT_OT_meldor_bake_texture(bpy.types.Operator):
    bl_idname = "object.meldor_bake_texture"
    caption = ("Meldor Bake Texture", "Meldor テクスチャを焼く")
    bl_label = caption[0]
    hint = ("Bake the selected high mesh onto the active low mesh UV map.",
            "選択した高精細メッシュをアクティブな低精細メッシュのUVへ焼き付けます。")
    bl_options = {'REGISTER', 'UNDO'}

    kind: _field("kind", EnumProperty, items=enum_items(_KIND), default='normal')
    width: _field("width", IntProperty, default=512, min=1, max=2048)
    height: _field("height", IntProperty, default=512, min=1, max=2048)
    cage_name: _field("cage_name", StringProperty, options={'SKIP_SAVE'})
    uv_map: _field("uv_map", StringProperty, options={'SKIP_SAVE'})
    color_attribute: _field("color_attribute", StringProperty, options={'SKIP_SAVE'})
    extrusion: _field("extrusion", FloatProperty, default=0.0, min=0.0, max=1_000_000.0, precision=5)
    max_distance: _field("max_distance", FloatProperty, default=0.0, min=0.0, max=1_000_000.0, precision=5)
    margin: _field("margin", IntProperty, default=16, min=0, max=64)
    margin_kind: _field("margin_kind", EnumProperty, items=enum_items(_MARGIN), default='extend')
    ao_samples: _field("ao_samples", IntProperty, default=64, min=1, max=1024)
    ao_distance: _field("ao_distance", FloatProperty, default=10.0, min=0.0, max=1_000_000.0)
    seed: _field("seed", StringProperty, default="0", maxlen=20)
    normalize_color: _field("normalize_color", BoolProperty, default=False)
    repeat_offsets: _field("repeat_offsets", StringProperty, maxlen=8192)
    wrap_u: _field("wrap_u", BoolProperty, default=False)
    flip_green: _field("flip_green", BoolProperty, default=False)
    overlap_work: _field("overlap_work", IntProperty, default=2_000_000, min=0, max=2_000_000)

    @classmethod
    def description(cls, _context, _properties):
        return text(*cls.hint)

    @classmethod
    def poll(cls, context):
        if not available(_FUNCTION):
            cls.poll_message_set(text(*_UNAVAILABLE))
            return False
        if _selected(context)[0] is None:
            cls.poll_message_set(text(*_SELECT))
            return False
        return True

    def invoke(self, context, _event):
        self._low, others = _selected(context)
        self._others = frozenset(others)
        return context.window_manager.invoke_props_dialog(
            self, width=500, title=text(*self.caption),
            confirm_text=text("Bake Texture", "焼き付ける"), translate=False,
        )

    def check(self, _context):
        return True

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        _draw(layout, self, "kind", "width", "height")
        layout.prop_search(self, "cage_name", context.view_layer, "objects",
                           text=text(*_FIELDS["cage_name"][0]), translate=False)
        try:
            high, low, _cage = _sources(context, self.cage_name)
        except ValueError as exc:
            high = None
            low, _others = _selected(context)
            if low is not None:
                layout.label(text=str(exc), icon='INFO', translate=False)
        if high is not None:
            layout.label(text=text("High mesh · {high}   Low mesh · {low}",
                                   "高精細 · {high}   低精細 · {low}").format(high=high.name, low=low.name),
                         translate=False)
        if low is not None:
            layout.prop_search(self, "uv_map", low.data, "uv_layers",
                               text=text(*_FIELDS["uv_map"][0]), translate=False)
        if self.kind == 'color':
            if high is not None:
                layout.prop_search(self, "color_attribute", high.data, "color_attributes",
                                   text=text(*_FIELDS["color_attribute"][0]), translate=False)
            _draw(layout, self, "normalize_color")
        elif self.kind == 'ao':
            _draw(layout, self, "ao_samples", "ao_distance", "seed")
        else:
            _draw(layout, self, "flip_green")
        if not self.cage_name:
            _draw(layout, self, "extrusion")
        _draw(layout, self, "max_distance", "margin")
        if self.margin:
            _draw(layout, self, "margin_kind", "wrap_u")
        _draw(layout, self, "repeat_offsets", "overlap_work")

    def execute(self, context):
        if not available(_FUNCTION):
            self.report({'ERROR'}, text(*_UNAVAILABLE))
            return {'CANCELLED'}
        try:
            low, others = _selected(context)
            selected = frozenset(others)
            if low != getattr(self, "_low", low) or selected != getattr(self, "_others", selected):
                raise ValueError(text("The mesh selection changed. Reopen Bake Texture.",
                                      "選択中のメッシュが変わりました。焼き付けを開き直してください。"))
            high, low, cage = _sources(context, self.cage_name)
            if self.width * self.height > 1_048_576:
                raise ValueError(text("The image exceeds 1,048,576 pixels.", "画像が1,048,576画素を超えています。"))
            if self.uv_map and low.data.uv_layers.get(self.uv_map) is None:
                raise ValueError(text("The low mesh has no UV map with that name.",
                                      "低精細側にその名前のUVマップがありません。"))
            if not self.uv_map and low.data.uv_layers.active is None:
                raise ValueError(text("The low mesh needs an active UV map.",
                                      "低精細側にアクティブなUVマップが必要です。"))
            if self.kind == 'color' and high.data.color_attributes.get(self.color_attribute) is None:
                raise ValueError(text("Choose a color attribute on the high mesh.",
                                      "高精細側のカラー属性を選んでください。"))
            image, result = m.bake_texture_object(
                high, low, kind=self.kind, width=self.width, height=self.height, cage=cage,
                uv_map=self.uv_map or None,
                color_attribute=self.color_attribute if self.kind == 'color' else None,
                context=context, extrusion=self.extrusion if cage is None else 0.0,
                max_distance=self.max_distance, margin=self.margin, margin_kind=self.margin_kind,
                wrap_u=self.wrap_u, ao_samples=self.ao_samples, ao_distance=self.ao_distance,
                seed=_read_seed(self.seed) if self.kind == 'ao' else 0,
                flip_green=self.kind == 'normal' and self.flip_green,
                normalize_color=self.kind == 'color' and self.normalize_color,
                repeat_offsets=_read_offsets(self.repeat_offsets), overlap_work=self.overlap_work,
            )
            if not isinstance(image, bpy.types.Image) or not image.packed_file:
                raise RuntimeError(text("The bake did not return a packed image.",
                                        "焼き付け済みのパック画像が返りませんでした。"))
            _review(result)
        except (AttributeError, ValueError, RuntimeError, ReferenceError, TypeError,
                KeyError, ArithmeticError, OSError) as exc:
            message = str(exc)
            self.report({'ERROR'}, text(message or _FAILED[0], _ERRORS.get(message, message or _FAILED[1])))
            return {'CANCELLED'}

        _show_result(self, context, image, result)
        return {'FINISHED'}

    @classmethod
    def register(cls):
        strings = {(context, en): ja for _key, en, ja in _KIND + _MARGIN
                   for context in ("*", _CONTEXT)}
        strings[("Operator", cls.bl_label)] = cls.caption[1]
        for label, hint in _FIELDS.values():
            strings[(_CONTEXT, label[0])] = label[1]
            strings[(_CONTEXT, hint[0])] = hint[1]
        bpy.app.translations.register(__name__, {"ja_JP": strings})
        VIEW3D_MT_meldor_mesh_tools.append(draw_menu)

    @classmethod
    def unregister(cls):
        VIEW3D_MT_meldor_mesh_tools.remove(draw_menu)
        bpy.app.translations.unregister(__name__)


def draw_menu(menu, context):
    if available(_FUNCTION) and _selected(context)[0] is not None:
        row = menu.layout.row()
        row.operator_context = 'INVOKE_REGION_WIN'
        row.operator(OBJECT_OT_meldor_bake_texture.bl_idname,
                     text=text(*OBJECT_OT_meldor_bake_texture.caption), translate=False)


classes = (OBJECT_OT_meldor_bake_texture,)
