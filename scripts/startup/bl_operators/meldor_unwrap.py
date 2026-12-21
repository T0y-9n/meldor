# SPDX-License-Identifier: GPL-3.0-or-later
"""Expose UV unwrap and packing in the sidebar and Object Mode search.

Register classes in order, after the assembly menu if one is present.
"""

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
import meldor as m

from .meldor_mesh_ui import _localized_error


_CONTEXT = "Meldor UV Unwrap"
_TITLE = ("Meldor UV Unwrap and Pack", "Meldor UV展開・配置")
_PANEL = ("UV Unwrap and Pack", "UV展開・配置")
_DESCRIPTION = (
    "Unwrap or pack the selected mesh and create a new object with the result",
    "選択メッシュのUVを展開または配置し、結果を新規オブジェクトに作成します",
)
_SELECT = ("Select a mesh in Object Mode.", "オブジェクトモードでメッシュを選択してください。")
_WARNINGS = {
    "margin_below_recommended": ("Margin below recommendation", "余白が推奨値未満"),
    "not_converged": ("Unwrap did not converge", "展開計算が収束しませんでした"),
    "edges_cut": ("Seams were added", "シームを追加しました"),
    "locked_outside": ("A pinned island is outside the tile", "固定された島がタイルの外にあります"),
    "locked_border": ("A pinned island is too close to the tile border", "固定された島がタイルの境界に近すぎます"),
    "low_coverage": ("Low tile coverage", "タイルの使用率が低い"),
}
_OBJECT_ERRORS = {
    "Use a free UV name for a new layout, not Pack mode": "既存のマップと異なる名前を指定し、展開を選んでください。UVマップは8枚までです。",
    "The requested UV map could not be created": "指定した名前でUVマップを作成できませんでした。",
    "A mesh object is required": "メッシュオブジェクトを選択してください。",
    "UV processing requires Object Mode": "オブジェクトモードに切り替えてください。",
    "The source must be in the current view layer": "現在のビューレイヤーにあるメッシュを選択してください。",
    "The current scene cannot receive a new object": "現在のシーンに新しいオブジェクトを追加できません。",
    "UVs, seams and pins come from the source mesh": "UV、シーム、ピンは元のメッシュで設定してください。",
    "The source mesh has no faces": "元のメッシュに面がありません。",
    "The source mesh exceeds the UV input limits": "メッシュがUV処理の上限を超えています。",
    "Pack mode requires an active UV layer": "配置だけを行うにはアクティブなUVマップが必要です。",
    "The object transform must be finite": "オブジェクトの変換に有限でない値があります。",
    "The object transform must have a finite, nonzero scale": "オブジェクトの尺度に0か有限でない値があります。",
    "The scene unit scale must be finite and positive": "シーンの単位の倍率は有限の正の値にしてください。",
    "The source contains an unsupported face size": "処理できない頂点数の面が元のメッシュにあります。",
    "The mesh has an invalid face-corner layout": "メッシュの面と角の対応が壊れています。",
    "A face corner references a missing edge": "面の角が存在しない辺を参照しています。",
    "The mesh has ambiguous face edges": "面に属する辺を一意に特定できません。",
    "The active UV layer has an invalid corner layout": "アクティブなUVマップの角の配置がメッシュと一致しません。",
    "The UV computation returned an invalid result": "UVの計算から有効な結果を取得できませんでした。",
    "The UV computation did not return a finite result": "計算後のUVに有限でない値があります。",
    "The UV result changed the face count": "UV処理の前後で面数が一致しません。",
    "The UV result changed a corner count": "UV処理の前後で面の角数が一致しません。",
    "The UV computation moved a pinned corner": "計算結果で固定したUVの角が移動しました。",
    "The UV result has an invalid seam list": "計算結果のシーム情報が無効です。",
    "The UV result contains an invalid seam": "計算結果に無効なシームがあります。",
    "The UV result contains a missing or duplicate seam edge": "計算結果のシームに存在しない辺か重複した辺があります。",
    "The copied UV layer has an invalid corner layout": "コピーしたUVマップの角の配置がメッシュと一致しません。",
    "The UV result is unavailable in the active view layer": "現在のビューレイヤーにUVの結果がありません。",
}
_UV_ERRORS = {
    "settings": "UV処理の設定を確認してください。",
    "integer": "整数で指定する設定を確認してください。",
    "number": "数値で指定する設定を確認してください。",
    "flag": "オン・オフで指定する設定を確認してください。",
    "counts": "メッシュの要素数がUV処理の範囲外です。",
    "request_size": "UV処理に渡すデータ量が上限を超えています。",
    "coordinate": "頂点座標に有限でない値か範囲外の値があります。",
    "layout": "メッシュかUVの配列の構成が無効です。",
    "face": "処理できない面があります。",
    "invalid_faces": "処理できない面があります。",
    "face_layout": "面の角数か並びを確認してください。",
    "face_index": "面から参照する頂点の番号が無効です。",
    "uv": "UV座標に有限でない値か範囲外の値があります。",
    "missing_uv": "配置に必要なUVがありません。",
    "seam": "シームに指定できない辺があります。",
    "seam_index": "シームから参照する辺の番号が無効です。",
    "seam_duplicate": "同じシームが重複しています。",
    "pin": "固定できないUVの角があります。",
    "pin_index": "ピンから参照するUVの角の番号が無効です。",
    "check": "計算結果がUVの検査条件を満たしません。",
    "response_layout": "UVの計算結果を読み取れませんでした。",
}
_JA = {}
_menu_owner = None


def _text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def _uv_error(exc):
    if bpy.app.translations.locale.startswith("ja"):
        detail = str(exc).removeprefix("UV object processing failed: ")
        if detail in _OBJECT_ERRORS:
            return _OBJECT_ERRORS[detail]
        if detail.startswith("uvpack: "):
            code, _, index = detail.removeprefix("uvpack: ").removeprefix("kernel rejected ").partition(" at index ")
            if code in _UV_ERRORS:
                reason = _UV_ERRORS[code]
                if index.isascii() and index.isdecimal():
                    return f"{reason} 対象番号 {index}"
                return reason
    return _localized_error(exc, ("Check the source and settings.", "元のメッシュとUV処理の設定を確認してください。"))


def _field(en, ja, description, hint):
    _JA[en] = ja
    _JA[description] = hint
    return dict(name=en, description=description, translation_context=_CONTEXT)


def _items(*entries):
    _JA.update({en: ja for _key, en, ja in entries})
    return tuple((key, en, "") for key, en, _ja in entries)


def _selected_mesh(context):
    obj = context.active_object
    if (context.mode == 'OBJECT' and context.scene is not None
            and obj is not None and obj.type == 'MESH'
            and obj.select_get(view_layer=context.view_layer)):
        return obj
    return None


def _select_result(context, result):
    layer = context.view_layer
    if layer.objects.get(result.name) != result:
        raise ValueError(_text("The result is outside the active view layer.",
                               "結果が現在のビューレイヤーにありません。"))
    previous = tuple(context.selected_objects)
    result.select_set(True, view_layer=layer)
    if not result.select_get(view_layer=layer):
        raise ValueError(_text("The result cannot be selected in the current view.",
                               "現在のビューで結果を選択できません。"))
    layer.objects.active = result
    for obj in previous:
        if obj != result:
            obj.select_set(False, view_layer=layer)


class OBJECT_OT_meldor_uv_unwrap(bpy.types.Operator):
    bl_idname = "object.meldor_uv_unwrap"
    bl_label = _TITLE[0]
    bl_description = _DESCRIPTION[0]
    bl_translation_context = "Operator"
    bl_options = {'UNDO'}

    mode: EnumProperty(
        **_field("Operation", "処理", "Choose which UV operations to run",
                 "実行するUV処理を選びます"),
        items=_items(("both", "Unwrap and Pack", "展開と配置"),
                     ("unwrap", "Unwrap Only", "展開のみ"), ("pack", "Pack Only", "配置のみ")),
        default="both",
    )
    method: EnumProperty(
        **_field("Method", "展開方式", "Method used to unwrap UV islands", "UVの島を展開する方式です"),
        items=_items(("min_stretch", "Minimum Stretch", "伸びを最小化"),
                     ("conformal", "Conformal", "角度を保持")), default="min_stretch",
    )
    iterations: IntProperty(
        **_field("Iterations", "反復回数", "Iterations for minimum stretch", "伸びを最小化する計算の反復回数です"),
        default=20, min=0, max=64,
    )
    straighten: EnumProperty(
        **_field("Straighten", "形を整える", "Choose when to straighten island shapes", "島の形を整える条件を選びます"),
        items=_items(("off", "Off", "無効"), ("when_free", "When Unpinned", "ピンなしの場合"),
                     ("always", "Always", "常に")), default="when_free",
    )
    seam_mode: EnumProperty(
        **_field("Seams", "シーム", "Choose how to use or add seams", "既存シームの利用と追加の方法を選びます"),
        items=_items(("given", "Existing Only", "既存のみ"), ("complete", "Complete", "不足を補う"),
                     ("auto", "Automatic", "自動")), default="complete",
    )
    hard_angle: FloatProperty(
        **_field("Hard Angle (°)", "折れ角 (°)", "Angle threshold for automatic seams",
                 "シームを自動追加する辺の折れ角のしきい値です"),
        default=66.0, min=0, max=180,
    )
    stretch_limit: FloatProperty(
        **_field("Stretch Limit", "伸びの上限", "Use zero to disable seam cuts based on stretch, otherwise at least one",
                 "伸びによるシームの追加を無効にするには0、有効にするには1以上を指定します"),
        default=1.25, min=0, max=1_000_000, soft_max=4,
    )
    free_stretch_limit: FloatProperty(
        **_field("Stretch Without Seams", "シーム未指定時の伸び", "Stretch limit when no seam is marked",
                 "元のメッシュにシームがないときに使います。0で無効、1以上で有効です"),
        default=1.05, min=0, max=1_000_000, soft_max=4,
    )
    orient: EnumProperty(
        **_field("Orientation", "向き", "Choose the initial orientation of each island", "各島の初期方向を選びます"),
        items=_items(("keep", "Keep", "維持"), ("upright", "Upright", "縦向き"),
                     ("box", "Bounding Box", "外接枠に合わせる")), default="upright",
    )
    rotate: EnumProperty(
        **_field("Packing Rotation", "配置時の回転", "Allow quarter turns when packing", "配置時に90度単位の回転を許可します"),
        items=_items(("none", "No Rotation", "回転なし"), ("quarters", "Quarter Turns", "90度単位")), default="quarters",
    )
    average_scale: BoolProperty(
        **_field("Average Island Scale", "島の密度をそろえる", "Normalize the density across UV islands",
                 "UVの島どうしの密度をそろえます"),
        default=True,
    )
    fit: EnumProperty(
        **_field("Fit", "収め方", "Scale to fit or keep a fixed density", "入るように拡縮するか密度を固定するか選びます"),
        items=_items(("scale", "Scale to Fit", "拡縮して収める"), ("fixed", "Fixed Density", "密度を固定")), default="scale",
    )
    density: FloatProperty(
        **_field("Density", "密度", "Fixed fit requires a positive density", "密度を固定する場合は正の値を指定します"),
        default=0, min=0, max=1_000_000_000, soft_max=4096,
    )
    texture_width: IntProperty(
        **_field("Texture Width (px)", "テクスチャの幅 (px)", "Texture width used to calculate spacing",
                 "余白の計算などに使うテクスチャの幅です"),
        default=1024, min=1, max=65_536,
    )
    texture_height: IntProperty(
        **_field("Texture Height (px)", "テクスチャの高さ (px)", "Texture height used to calculate spacing",
                 "余白の計算などに使うテクスチャの高さです"),
        default=1024, min=1, max=65_536,
    )
    margin_px: FloatProperty(
        **_field("Margin (px)", "余白 (px)", "Spacing between packed islands in pixels", "配置した島どうしの間隔です"),
        default=8.0, min=0, max=65_536, soft_max=128,
    )
    lock_pinned: BoolProperty(
        **_field("Lock Pinned Islands", "ピン付きの島を固定", "Keep islands with pins in place when packing",
                 "配置時にピン付きの島を固定します"),
        default=True,
    )
    new_uv: StringProperty(
        **_field("New UV Map", "新しいUVマップ", "Use a new map on the copy and keep the material UVs. Leave blank to update the active map on the copy.",
                 "名前を付けると複製の材質用UVを保ち、専用のマップを作ります。空欄では複製のアクティブなマップを更新します。"),
        default="", maxlen=63, options={'SKIP_SAVE'},
    )
    tolerance: StringProperty(
        **_field("Tolerance", "許容誤差", "Numeric tolerance between zero and one, for example 1e-10",
                 "0より大きく1未満の数値です。1e-10のように入力できます"),
        default="1e-10", maxlen=32,
    )

    @classmethod
    def poll(cls, context):
        if _selected_mesh(context) is not None:
            return True
        cls.poll_message_set(_text(*_SELECT))
        return False

    def invoke(self, context, _event):
        self._source = _selected_mesh(context)
        if self._source is None:
            self.report({'ERROR'}, _text(*_SELECT))
            return {'CANCELLED'}
        return context.window_manager.invoke_props_dialog(
            self, width=470, title=_text(*_TITLE),
            confirm_text=_text("Create UV Result", "UVの結果を作成"), translate=False,
        )

    def draw(self, _context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        for name in ("mode", "method", "iterations", "straighten", "seam_mode", "hard_angle", "stretch_limit", "free_stretch_limit"):
            layout.prop(self, name)
        if self.mode != "pack":
            layout.prop(self, "new_uv")
        layout.separator()
        for name in ("orient", "rotate", "average_scale", "fit", "density",
                     "texture_width", "texture_height", "margin_px", "lock_pinned", "tolerance"):
            layout.prop(self, name)

    def execute(self, context):
        source = _selected_mesh(context)
        if source is None:
            self.report({'ERROR'}, _text(*_SELECT))
            return {'CANCELLED'}
        if getattr(self, "_source", source) != source:
            self.report({'ERROR'}, _text("The selected mesh changed. Reopen UV Unwrap and Pack.",
                                         "選択中のメッシュが変わりました。UV展開・配置を開き直してください。"))
            return {'CANCELLED'}

        try:
            tolerance = float(self.tolerance)
        except ValueError:
            self.report({'ERROR'}, _text("Enter a numeric tolerance, such as 1e-10.",
                                         "許容誤差には1e-10のような数値を入力してください。"))
            return {'CANCELLED'}
        try:
            result, report = m.uv_object(
                source, new_uv=(self.new_uv or None) if self.mode != "pack" else None,
                mode=self.mode, method=self.method, iterations=self.iterations,
                straighten=self.straighten, seam_mode=self.seam_mode, hard_angle=self.hard_angle,
                stretch_limit=self.stretch_limit, free_stretch_limit=self.free_stretch_limit,
                orient=self.orient, rotate=self.rotate,
                average_scale=self.average_scale, fit=self.fit, density=self.density,
                texture=(self.texture_width, self.texture_height), margin_px=self.margin_px,
                lock_pinned=self.lock_pinned, tolerance=tolerance,
            )
        except ValueError as exc:
            self.report({'ERROR'}, _text("UV processing failed: {reason}",
                                         "UV処理に失敗しました。{reason}").format(reason=_uv_error(exc)))
            return {'CANCELLED'}

        try:
            _select_result(context, result)
        except (ValueError, RuntimeError, ReferenceError) as exc:
            reason = _localized_error(exc, ("Check the current view layer.", "現在のビューレイヤーを確認してください。"))
            self.report({'WARNING'}, _text("Created a UV result, but could not select it: {reason}",
                                           "UVの結果を作成しましたが、選択できませんでした。{reason}").format(reason=reason))
            return {'FINISHED'}

        partial = report["status"] == "partial"
        warnings = report["warnings"]
        message = _text(
            "Created a partial UV result. Inspect the UV islands.",
            "UVの部分結果を作成しました。UVの島を確認してください。",
        ) if partial else _text(
            "Created {name} with {count} UV islands.",
            "UVの島が{count}個ある「{name}」を作成しました。",
        ).format(name=result.name, count=len(report["islands"]))
        if warnings:
            separator = _text(", ", "、")
            message += " " + separator.join(_text(*_WARNINGS.get(code, (code, code))) for code in warnings)
        self.report({'WARNING'} if partial or warnings else {'INFO'}, message)
        return {'FINISHED'}


def _button(layout):
    layout.operator_context = 'INVOKE_REGION_WIN'
    layout.operator(OBJECT_OT_meldor_uv_unwrap.bl_idname, text=_text(*_TITLE),
                    translate=False, icon='UV')


def draw_menu(menu, context):
    """Expose the command to F3 from an Object Mode menu."""
    if _selected_mesh(context) is not None:
        _button(menu.layout)


class VIEW3D_PT_meldor_uv_unwrap(bpy.types.Panel):
    bl_label = _PANEL[0]
    bl_translation_context = _CONTEXT
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Meldor"

    def draw(self, context):
        if _selected_mesh(context) is None:
            self.layout.label(text=_text(*_SELECT), translate=False, icon='INFO')
        else:
            _button(self.layout)

    @classmethod
    def register(cls):
        global _menu_owner
        bpy.app.translations.register(__name__, {"ja_JP": {
            (_CONTEXT, _PANEL[0]): _PANEL[1],
            ("Operator", _TITLE[0]): _TITLE[1],
            ("Operator", _DESCRIPTION[0]): _DESCRIPTION[1],
            ("*", _DESCRIPTION[0]): _DESCRIPTION[1],
            **{(_CONTEXT, en): ja for en, ja in _JA.items()},
        }})
        menu = getattr(bpy.types, "VIEW3D_MT_meldor_assembly", None)
        if menu is None:
            menu = getattr(bpy.types, "VIEW3D_MT_object", None)
        if menu is not None:
            menu.append(draw_menu)
            _menu_owner = menu

    @classmethod
    def unregister(cls):
        global _menu_owner
        if _menu_owner is not None:
            _menu_owner.remove(draw_menu)
            _menu_owner = None
        bpy.app.translations.unregister(__name__)


classes = (OBJECT_OT_meldor_uv_unwrap, VIEW3D_PT_meldor_uv_unwrap)
