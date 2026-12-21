# SPDX-License-Identifier: GPL-3.0-or-later
"""Compute weighted corner normals on a copy of the active mesh."""

from math import pi, radians

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty

import meldor as m

from . import meldor_mesh_ui
from .meldor_mesh_ui import (
    MeshAction, VIEW3D_MT_meldor_mesh_tools, _select_result, available,
    draw_fields, enum_items, mesh_object, text,
)


_MODE = (
    ('area', "Face Area", "面積"),
    ('angle', "Corner Angle", "角の内角"),
    ('area_angle', "Area and Corner Angle", "面積 × 内角"),
)
_CONTEXT = "Meldor Weighted Normals"
_FIELDS = {
    "mode": (
        ("Weight By", "重み付けの基準"),
        ("Use face area, the angle at each corner, or their product",
         "面積、各角の内角、または両者の積で面の寄与を決めます。"),
    ),
    "blender_weight": (
        ("Weight (50 is neutral)", "重み（50が中立）"),
        ("Raise the weight to favor faces with larger values under the chosen criterion",
         "値を上げると、選んだ基準で値の大きい面が法線に強く影響します。"),
    ),
    "relative_threshold": (
        ("Relative Threshold", "相対しきい値"),
        ("Interpret the threshold as a fraction of the current weight criterion",
         "しきい値を、その段における面積や角度などの基準値に対する割合として扱います。"),
    ),
    "threshold": (
        ("Threshold", "しきい値"),
        ("Treat nearby criterion values as a single weight step",
         "面積や角度などの基準値が近い面を、同じ重みの段として扱う範囲です。"),
    ),
    "keep_sharp": (
        ("Keep Sharp Boundaries", "シャープな境界を保持"),
        ("Keep distinct corner normals across sharp boundaries",
         "シャープな境界を挟んだ面の角には、別々の法線を使います。"),
    ),
    "sharp_angle": (
        ("Sharp Angle", "鋭い辺の角度"),
        ("Split at bends above this angle. At 180°, the angle rule is off",
         "この角度を超える折れ目で法線を分けます。180°では角度による分割を止めます。"),
    ),
    "use_face_strength": (
        ("Use Face Strength", "面の強さを使用"),
        ("Within each smooth group, use the faces with the highest assigned face strength",
         "滑らかにつながる範囲ごとに、設定された強さが最も高い面を計算に使います。"),
    ),
    "selected_only": (
        ("Selected Faces Only", "選択面だけに適用"),
        ("Apply normals to visible selected faces in Edit Mode. Neighboring faces still contribute",
         "編集モードで表示中の選択面だけに適用します。選択外の面も計算には使います。"),
    ),
    "beside": (
        ("Place Copy Beside Source", "コピーを元の隣に置く"),
        ("Offset the result along the world X axis so the two meshes can be compared",
         "比較しやすいように、結果をワールドX軸方向へずらします。"),
    ),
}
_WEIGHT_ERRORS = {
    "Choose a mesh in Object or Edit Mode": "オブジェクトモードか編集モードでメッシュを選んでください。",
    "Choose a mesh in the current view layer": "現在のビューレイヤーにあるメッシュを選んでください。",
    "Cannot add a mesh to the current scene": "現在のシーンにはメッシュを追加できません。",
    "Finish editing the shape keys before applying normals": "法線を適用する前にシェイプキーの編集を終えてください。",
    "Mesh is empty or exceeds the normal calculation limits": "メッシュが空か、法線計算の上限を超えています。",
    "A face has too many corners": "角の数が上限を超えた面があります。",
    "Face strength must be a face integer attribute": "面の強さには面領域の整数属性が必要です。",
    "Invalid face strength": "面の強さの値が不正です。面の強さの設定を確認してください。",
    "weight gain exceeds the numerical limit": "重みの倍率が計算上限を超えています。重みを50に近づけてください。",
    "The normal calculation did not complete": "法線の計算が完了しませんでした。形状と設定を確認してください。",
    "Could not store custom normals": "コピーにカスタム法線を格納できませんでした。",
}
_INVALID = {
    1: ("Check the weighting settings.", "重み付き法線の設定を確認してください。"),
    2: ("The mesh counts or attributes do not match.", "メッシュの要素数か属性に矛盾があります。"),
    3: ("A vertex has invalid coordinates.", "座標が無効な頂点があります。"),
    4: ("A face has invalid vertex indices.", "頂点番号が無効な面があります。"),
    5: ("Calculated normals failed validation.", "計算した法線が検査に通りませんでした。"),
}
_FAILED = (
    "Could not create weighted normals. Check the mesh and weighting settings.",
    "重み付き法線を作成できませんでした。メッシュと重み付けの設定を確認してください。",
)


def _field(key, prop, **kwargs):
    label, help_text = _FIELDS[key]
    return prop(name=label[0], description=help_text[0], translation_context=_CONTEXT, **kwargs)


def _draw_fields(layout, operator, *keys):
    draw_fields(layout, operator, ((key, *_FIELDS[key][0]) for key in keys))


def _failure(exc):
    code = getattr(exc, "invalid", None)
    if code in _INVALID:
        reason = text(*_INVALID[code])
        bad = getattr(exc, "bad", None)
        if isinstance(bad, int) and bad >= 0:
            index_label = {
                3: ("Vertex index {index}", "頂点番号 {index}"),
                4: ("Face index {index}", "面番号 {index}"),
                5: ("Corner index {index}", "角番号 {index}"),
            }.get(code)
            if index_label is not None:
                reason += " " + text(*index_label).format(index=bad)
        return reason
    if isinstance(exc, ReferenceError):
        return text("Select the source mesh again.", "元のメッシュを選び直してください。")
    localize = getattr(meldor_mesh_ui, "_localized_error", None)
    if localize is not None:
        return localize(exc, _FAILED, _WEIGHT_ERRORS)
    detail = str(exc)
    return text(detail or _FAILED[0], _WEIGHT_ERRORS.get(detail, _FAILED[1]))


def _report_result(operator, result, report):
    partial = report.get("status") == "partial"
    title = text("Created {name} with weighted normals.", "「{name}」に重み付き法線を作成しました。")
    notes = [title.format(name=result.name)]
    if "apply_corners" in report:
        notes.append(text("Applied to {count:,} corners", "適用 {count:,}角").format(count=len(report["apply_corners"])))
    if partial:
        notes.append(text("Partial result", "部分結果"))
    issues = False
    for key, label in (
        ("undefined_corners", ("Undefined normals {count:,}", "法線未定義 {count:,}角")),
        ("fallback_corners", ("Fallback normals {count:,}", "代替法線 {count:,}角")),
        ("degenerate_faces", ("Degenerate faces {count:,}", "退化面 {count:,}枚")),
    ):
        if report.get(key):
            issues = True
            notes.append(text(*label).format(count=len(report[key])))
    facing = (report.get("report") or {}).get("facing_away", 0)
    if facing:
        notes.append(text("Normals pointing away from their faces {count:,}",
                          "面と反対向きの法線 {count:,}角").format(count=facing))
    operator.report({'WARNING'} if partial or issues or facing else {'INFO'}, " · ".join(notes))


class OBJECT_OT_meldor_weighted(MeshAction, bpy.types.Operator):
    bl_idname = "object.meldor_weighted"
    caption = ("Meldor Weighted Normals", "Meldor 重み付き法線")
    bl_label = caption[0]
    hint = (
        "Compute weighted shading normals on a copy of the active mesh.",
        "選択中のメッシュのコピーに重み付き法線を計算します。",
    )
    bl_options = {'REGISTER', 'UNDO'}
    function = "weighted_object"
    choices = (_MODE,)

    mode: _field("mode", EnumProperty, items=enum_items(_MODE), default='area')
    blender_weight: _field("blender_weight", IntProperty, default=50, min=1, max=100)
    threshold: _field("threshold", FloatProperty, default=0.01, min=0.0, max=1_000_000.0,
                      soft_max=1.0, precision=6)
    relative_threshold: _field("relative_threshold", BoolProperty, default=True)
    keep_sharp: _field("keep_sharp", BoolProperty, default=True)
    sharp_angle: _field("sharp_angle", FloatProperty, default=radians(30), min=0.0, max=pi,
                        subtype='ANGLE')
    use_face_strength: _field("use_face_strength", BoolProperty, default=True)
    selected_only: _field("selected_only", BoolProperty, default=False, options={'SKIP_SAVE'})
    beside: _field("beside", BoolProperty, default=True)

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        _draw_fields(layout, self, "mode", "blender_weight", "relative_threshold")
        threshold = ("Threshold (0.01 = 1%)", "しきい値（0.01 = 1%）") if self.relative_threshold else (
            "Absolute Threshold", "絶対しきい値",
        )
        draw_fields(layout, self, (("threshold", *threshold),))
        _draw_fields(layout, self, "keep_sharp")
        if self.keep_sharp:
            _draw_fields(layout, self, "sharp_angle")
        _draw_fields(layout, self, "use_face_strength", "beside")
        if context.mode == 'EDIT_MESH':
            _draw_fields(layout, self, "selected_only")
            if self.selected_only:
                layout.label(text=text("Unselected faces still contribute to the calculation.",
                                       "選択外の面も法線の計算には使います。"), translate=False)

    def execute(self, context):
        if not available(self.function):
            self.report({'ERROR'}, text("Weighted normals are unavailable in this build.",
                                         "このビルドでは重み付き法線を利用できません。"))
            return {'CANCELLED'}
        source = mesh_object(context)
        if source is None:
            self.report({'ERROR'}, text("Select a mesh in Object or Mesh Edit Mode.",
                                         "オブジェクトモードかメッシュの編集モードでメッシュを選択してください。"))
            return {'CANCELLED'}
        if source != getattr(self, "_source", source) or context.mode != getattr(self, "_source_mode", context.mode):
            self.report({'ERROR'}, text("The source or mode changed. Reopen Weighted Normals.",
                                         "元のメッシュかモードが変わりました。重み付き法線を開き直してください。"))
            return {'CANCELLED'}
        if self.selected_only and context.mode != 'EDIT_MESH':
            self.report({'ERROR'}, text("Use Mesh Edit Mode to apply only to selected faces.",
                                         "選択面だけに適用するにはメッシュの編集モードを使ってください。"))
            return {'CANCELLED'}
        try:
            result, report = m.weighted_object(
                source, context=context, beside=self.beside, selected_only=self.selected_only,
                mode=self.mode, blender_weight=self.blender_weight, threshold=self.threshold,
                relative_threshold=self.relative_threshold, keep_sharp=self.keep_sharp,
                sharp_angle=self.sharp_angle, use_face_strength=self.use_face_strength,
            )
        except (ValueError, RuntimeError, ReferenceError, TypeError, ArithmeticError, OSError) as exc:
            self.report({'ERROR'}, _failure(exc))
            return {'CANCELLED'}
        if result is None or result == source or result.type != 'MESH':
            self.report({'ERROR'}, text("No new mesh was returned.", "新しいメッシュが返りませんでした。"))
            return {'CANCELLED'}

        _report_result(self, result, report)
        if context.mode == 'OBJECT':
            try:
                _select_result(context, result)
            except (ValueError, RuntimeError, ReferenceError):
                self.report({'WARNING'}, text("The copy was created but could not be selected.",
                                               "コピーを作成しましたが、現在のビューでは選択できませんでした。"))
        return {'FINISHED'}

    @classmethod
    def register(cls):
        strings = {("*", en): ja for _key, en, ja in _MODE}
        strings[("Operator", cls.bl_label)] = cls.caption[1]
        for label, help_text in _FIELDS.values():
            strings[(_CONTEXT, label[0])] = label[1]
            strings[(_CONTEXT, help_text[0])] = help_text[1]
        bpy.app.translations.register(__name__, {"ja_JP": strings})
        VIEW3D_MT_meldor_mesh_tools.append(draw_menu)

    @classmethod
    def unregister(cls):
        VIEW3D_MT_meldor_mesh_tools.remove(draw_menu)
        bpy.app.translations.unregister(__name__)


def draw_menu(menu, context):
    if available("weighted_object") and mesh_object(context) is not None:
        row = menu.layout.row()
        row.operator_context = 'INVOKE_REGION_WIN'
        row.operator(OBJECT_OT_meldor_weighted.bl_idname, text=text(*OBJECT_OT_meldor_weighted.caption),
                     translate=False)


classes = (OBJECT_OT_meldor_weighted,)
