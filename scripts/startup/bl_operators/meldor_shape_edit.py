# SPDX-License-Identifier: GPL-3.0-or-later
"""Edit the selected mesh on an independent copy."""

import math

import bpy
import meldor as m
from bpy.props import (BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty,
                       IntProperty, StringProperty)

from .meldor_edit import _report_edit, _source
from .meldor_mesh_ui import _localized_error, _select_result


_TITLE = "Meldor Shape Edit"
_MENU = "VIEW3D_MT_meldor_shape_edit"
_MAX_COORD = 1_000_000.0

_OPERATIONS = (
    ("spin", "Spin", "回転押し出し"),
    ("screw", "Screw", "ねじ押し出し"),
    ("bisect", "Bisect", "平面で切断"),
    ("symmetrize", "Symmetrize", "対称化"),
    ("triangulate", "Triangulate", "三角形化"),
    ("poke", "Poke Faces", "面の中心を押し出し"),
    ("subdivide_edges", "Subdivide Edges", "辺を細分割"),
    ("tris_to_quads", "Triangles to Quads", "三角形を四角形化"),
    ("grid_fill", "Grid Fill", "グリッドで穴埋め"),
    ("circle", "Circle", "円形に整える"),
    ("relax", "Relax", "凹凸をならす"),
    ("space", "Space Evenly", "等間隔に並べる"),
    ("flatten", "Flatten", "平面にそろえる"),
    ("edge_rotate", "Rotate Edges", "辺を回転"),
    ("beautify_fill", "Beautify Faces", "面を整える"),
)
_OP_LABELS = {key: (en, ja) for key, en, ja in _OPERATIONS}

# UI field names map explicitly to the settings field passed to meldor.
# This keeps the vector and numeric variants of center/offset correctly typed.
_FIELDS = {
    "spin": (("steps", "steps"), ("angle", "angle"), ("center_point", "center"),
             ("axis", "axis"), ("offset_value", "offset"), ("duplicate", "duplicate"),
             ("merge_ends", "merge_ends"), ("merge_axis", "merge_axis"),
             ("axis_distance", "axis_distance"), ("keep_outward", "keep_outward")),
    "screw": (("steps", "steps"), ("angle", "angle"), ("center_point", "center"),
              ("axis", "axis"), ("screw_offset", "offset"), ("duplicate", "duplicate"),
              ("merge_ends", "merge_ends"), ("merge_axis", "merge_axis"),
              ("axis_distance", "axis_distance"), ("keep_outward", "keep_outward")),
    "bisect": (("point", "point"), ("normal", "normal"), ("threshold", "threshold"),
               ("clear_inner", "clear_inner"), ("clear_outer", "clear_outer"), ("fill", "fill")),
    "symmetrize": (("direction", "direction"), ("center_point", "center"), ("threshold", "threshold")),
    "triangulate": (("quad", "quad"), ("ngon", "ngon")),
    "poke": (("offset_value", "offset"), ("relative", "relative"), ("center_method", "center")),
    "subdivide_edges": (("cuts", "cuts"),),
    "tris_to_quads": (("face_angle", "face_angle"), ("shape_angle", "shape_angle"),
                      ("compare_materials", "compare_materials")),
    "edge_rotate": (("ccw", "ccw"),),
    "beautify_fill": (("angle_limit", "angle_limit"),),
    "grid_fill": (("span", "span"), ("offset_index", "offset")),
    "circle": (("factor", "factor"), ("fit", "fit"), ("regular", "regular"),
               ("rotation", "angle"), ("radius", "radius")),
    "relax": (("iterations", "iterations"), ("even_spacing", "even_spacing"),
              ("interpolation", "interpolation")),
    "space": (("factor", "factor"), ("interpolation", "interpolation")),
    "flatten": (("factor", "factor"), ("plane_method", "method")),
}
_FIELD_LABELS = {
    "ccw": ("Counterclockwise", "反時計回り"),
    "angle_limit": ("Angle Limit", "角度の上限"),
    "factor": ("Influence", "影響度"), "fit": ("Fit", "円の合わせ方"),
    "regular": ("Even Spacing", "等間隔"), "rotation": ("Rotation", "回転"),
    "radius": ("Radius (0 for automatic)", "半径（0で自動）"),
    "iterations": ("Iterations", "繰り返し"),
    "even_spacing": ("Even Spacing", "等間隔"), "interpolation": ("Interpolation", "補間"),
    "plane_method": ("Plane", "基準面"),
    "steps": ("Steps", "段数"), "angle": ("Angle", "角度"),
    "center_point": ("Center", "中心"), "axis": ("Axis", "軸"),
    "screw_offset": ("Rise per Turn", "1回転の進み"),
    "offset_value": ("Offset", "オフセット"), "offset_index": ("Offset", "オフセット"),
    "duplicate": ("Duplicate", "複製"), "merge_ends": ("Merge Ends", "端を結合"),
    "merge_axis": ("Merge Axis Vertices", "軸上の頂点を結合"),
    "axis_distance": ("Axis Distance", "軸との距離"),
    "keep_outward": ("Keep Faces Outward", "面を外向きに保つ"),
    "point": ("Point", "点"), "normal": ("Normal", "法線"),
    "threshold": ("Threshold", "許容距離"), "clear_inner": ("Clear Inner", "内側を削除"),
    "clear_outer": ("Clear Outer", "外側を削除"), "fill": ("Fill Cut", "切断面を埋める"),
    "direction": ("Direction", "方向"), "center_method": ("Center Method", "中心の計算"),
    "quad": ("Quad Method", "四角形の方式"), "ngon": ("N-gon Method", "多角形の方式"),
    "relative": ("Relative Offset", "相対オフセット"), "cuts": ("Cuts", "分割数"),
    "face_angle": ("Face Angle", "面の角度"), "shape_angle": ("Shape Angle", "形状の角度"),
    "compare_materials": ("Compare Materials", "材質を比較"), "span": ("Span", "分割幅"),
    "allow_damage": ("Allow Failed Geometry Checks", "形状検査に失敗しても適用"),
}

_DIRECTION_ITEMS = (
    ("NEG_X", "Keep -X, Replace +X", "Keep the negative X side", 0),
    ("POS_X", "Keep +X, Replace -X", "Keep the positive X side", 1),
    ("NEG_Y", "Keep -Y, Replace +Y", "Keep the negative Y side", 2),
    ("POS_Y", "Keep +Y, Replace -Y", "Keep the positive Y side", 3),
    ("NEG_Z", "Keep -Z, Replace +Z", "Keep the negative Z side", 4),
    ("POS_Z", "Keep +Z, Replace -Z", "Keep the positive Z side", 5),
)
_QUAD_ITEMS = (
    ("BEAUTY", "Beauty", "Choose a balanced split", 0),
    ("FIXED", "Fixed 0-2", "Split along corners 0 and 2", 1),
    ("ALTERNATE", "Alternate 1-3", "Split along corners 1 and 3", 2),
    ("SHORTEST", "Shortest Diagonal", "Split along the shorter diagonal", 3),
    ("LONGEST", "Longest Diagonal", "Split along the longer diagonal", 4),
)
_NGON_ITEMS = (("BEAUTY", "Beauty", "Beautify the triangulation", 0),
               ("CLIP", "Clip", "Use clipped triangulation", 1))
_CENTER_ITEMS = (("MEDIAN_WEIGHTED", "Median Weighted", "Use a length-weighted median", 0),
                 ("MEAN", "Mean", "Use the mean of corners", 1),
                 ("BOUNDS", "Bounds", "Use the bounding-box center", 2))
_FIT_ITEMS = (("LEAST", "Least Squares", "", 0), ("CONTRACT", "Contract", "", 1))
_CURVE_ITEMS = (("CUBIC", "Cubic", "", 0), ("LINEAR", "Linear", "", 1))
_PLANE_ITEMS = (("BEST", "Best Fit", "", 0), ("NORMAL", "Face Normals", "", 1),
                ("ORDERED", "Angular Order", "", 2))
_ENUM_TRANSLATIONS = {
    "Least Squares": "最小二乗法", "Contract": "内側に合わせる",
    "Cubic": "三次補間", "Linear": "線形補間", "Best Fit": "最適な平面",
    "Face Normals": "面の法線", "Angular Order": "角度順の法線",
    "Keep -X, Replace +X": "−X側を残して+X側を置換",
    "Keep +X, Replace -X": "+X側を残して−X側を置換",
    "Keep -Y, Replace +Y": "−Y側を残して+Y側を置換",
    "Keep +Y, Replace -Y": "+Y側を残して−Y側を置換",
    "Keep -Z, Replace +Z": "−Z側を残して+Z側を置換",
    "Keep +Z, Replace -Z": "+Z側を残して−Z側を置換",
    "Beauty": "バランス", "Fixed 0-2": "固定 0–2", "Alternate 1-3": "交互 1–3",
    "Shortest Diagonal": "短い対角線", "Longest Diagonal": "長い対角線",
    "Clip": "クリップ", "Median Weighted": "辺の長さで重み付けした中心", "Mean": "平均",
    "Bounds": "外接枠",
}
_ENUM_CODE = {
    "fit": {row[0]: row[3] for row in _FIT_ITEMS},
    "interpolation": {row[0]: row[3] for row in _CURVE_ITEMS},
    "plane_method": {row[0]: row[3] for row in _PLANE_ITEMS},
    "direction": {row[0]: row[3] for row in _DIRECTION_ITEMS},
    "quad": {row[0]: row[3] for row in _QUAD_ITEMS},
    "ngon": {row[0]: row[3] for row in _NGON_ITEMS},
    "center_method": {row[0]: row[3] for row in _CENTER_ITEMS},
}


def _text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def _whole_turn(value):
    # RNA FloatProperty stores a single-precision angle. Only snap the
    # representable value of a whole turn, leaving partial turns alone.
    from struct import pack, unpack
    exact = round(value / math.tau) * math.tau
    return exact if value == unpack("f", pack("f", exact))[0] else value


class MESH_OT_meldor_shape_edit(bpy.types.Operator):
    bl_idname = "mesh.meldor_shape_edit"
    bl_label = _TITLE
    bl_description = "Apply one Meldor shape or topology edit to the selected mesh"
    bl_translation_context = "Operator"
    bl_options = {"REGISTER", "UNDO"}

    operation: EnumProperty(
        name="Operation", items=tuple((key, en, en, i) for i, (key, en, _) in enumerate(_OPERATIONS)),
        default="spin", options={"HIDDEN", "SKIP_SAVE"},
    )
    target_name: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    target_token: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    mode_at_open: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    factor: FloatProperty(name="Influence", min=0.0, max=1.0, default=1.0, subtype="FACTOR")
    fit: EnumProperty(translation_context=_TITLE, name="Fit", items=_FIT_ITEMS, default="LEAST")
    regular: BoolProperty(name="Even Spacing", default=True)
    rotation: FloatProperty(name="Rotation", min=-64.0, max=64.0, subtype="ANGLE")
    radius: FloatProperty(name="Radius", min=0.0, max=_MAX_COORD, subtype="DISTANCE")
    iterations: IntProperty(name="Iterations", default=1, min=1, max=100)
    even_spacing: BoolProperty(name="Even Spacing", default=True)
    interpolation: EnumProperty(translation_context=_TITLE, name="Interpolation", items=_CURVE_ITEMS, default="CUBIC")
    plane_method: EnumProperty(translation_context=_TITLE, name="Plane", items=_PLANE_ITEMS, default="BEST")
    screw_offset: FloatProperty(name="Rise per Turn", default=1.0, min=-_MAX_COORD, max=_MAX_COORD)
    steps: IntProperty(name="Steps", default=12, min=1, max=4096)
    angle: FloatProperty(name="Angle", default=math.tau, min=-64.0, max=64.0,
                         subtype="ANGLE", precision=6)
    center_point: FloatVectorProperty(name="Center", size=3, subtype="XYZ",
                                      min=-_MAX_COORD, max=_MAX_COORD)
    axis: FloatVectorProperty(name="Axis", size=3, subtype="XYZ", default=(0.0, 0.0, 1.0),
                              min=-_MAX_COORD, max=_MAX_COORD)
    offset_value: FloatProperty(name="Offset", min=-_MAX_COORD, max=_MAX_COORD, precision=6)
    offset_index: IntProperty(name="Offset", min=0, max=250_000)
    duplicate: BoolProperty(name="Duplicate")
    merge_ends: BoolProperty(name="Merge Ends", default=True)
    merge_axis: BoolProperty(name="Merge Axis Vertices", default=True)
    axis_distance: FloatProperty(name="Axis Distance", default=1e-9, min=0.0, max=1.0, precision=6)
    keep_outward: BoolProperty(name="Keep Faces Outward", default=True)
    point: FloatVectorProperty(name="Point", size=3, subtype="XYZ",
                               min=-_MAX_COORD, max=_MAX_COORD)
    normal: FloatVectorProperty(name="Normal", size=3, subtype="XYZ", default=(0.0, 0.0, 1.0),
                                min=-_MAX_COORD, max=_MAX_COORD)
    threshold: FloatProperty(name="Threshold", default=0.0001, min=0.0, max=1.0, precision=6)
    clear_inner: BoolProperty(name="Clear Inner")
    clear_outer: BoolProperty(name="Clear Outer")
    fill: BoolProperty(name="Fill Cut")
    direction: EnumProperty(translation_context=_TITLE, name="Direction", items=_DIRECTION_ITEMS, default="NEG_X")
    quad: EnumProperty(translation_context=_TITLE, name="Quad Method", items=_QUAD_ITEMS, default="BEAUTY")
    ngon: EnumProperty(translation_context=_TITLE, name="N-gon Method", items=_NGON_ITEMS, default="BEAUTY")
    relative: BoolProperty(name="Relative Offset")
    center_method: EnumProperty(translation_context=_TITLE, name="Center Method", items=_CENTER_ITEMS, default="MEDIAN_WEIGHTED")
    cuts: IntProperty(name="Cuts", default=1, min=1, max=100)
    face_angle: FloatProperty(name="Face Angle", default=math.radians(40.0), min=0.0, max=math.pi,
                              subtype="ANGLE")
    shape_angle: FloatProperty(name="Shape Angle", default=math.radians(40.0), min=0.0, max=math.pi,
                               subtype="ANGLE")
    ccw: BoolProperty(name="Counterclockwise")
    angle_limit: FloatProperty(name="Angle Limit", default=math.pi, min=0.0, max=math.pi, subtype="ANGLE")
    compare_materials: BoolProperty(name="Compare Materials")
    span: IntProperty(name="Span", default=0, min=0, max=250_000)
    allow_damage: BoolProperty(name="Allow Failed Geometry Checks")

    @classmethod
    def poll(cls, context):
        if not m.available:
            cls.poll_message_set(_text("Mesh editing is unavailable in this build.",
                                       "このビルドではメッシュ編集を利用できません。"))
            return False
        if _source(context) is None:
            cls.poll_message_set(_text("Select a mesh in Object or Mesh Edit Mode.",
                                       "オブジェクトモードか編集モードでメッシュを選択してください。"))
            return False
        return context.mode in {"OBJECT", "EDIT_MESH"}

    def invoke(self, context, _event):
        source = _source(context)
        if source is None or not m.available:
            self.report({"ERROR"}, _text("Select an editable mesh.", "編集できるメッシュを選択してください。"))
            return {"CANCELLED"}
        self.target_token = str(source.as_pointer())
        self.target_name = source.name
        self.mode_at_open = context.mode
        return context.window_manager.invoke_props_dialog(
            self, width=560, title=_text(_TITLE, "Meldor 形状編集"),
            confirm_text=_text("Apply", "適用"), translate=False,
        )

    def _settings(self):
        values = {}
        for ui_name, setting_name in _FIELDS[self.operation]:
            value = getattr(self, ui_name)
            if ui_name in {"center_point", "axis", "point", "normal"}:
                value = tuple(value)
            elif ui_name == "angle":
                value = _whole_turn(value)
            elif ui_name in {"face_angle", "shape_angle", "angle_limit"}:
                value = min(math.pi, value)
            elif ui_name in _ENUM_CODE:
                value = _ENUM_CODE[ui_name][value]
            elif ui_name == "offset_index":
                value = int(value)
            values[setting_name] = value
        values["allow_damage"] = self.allow_damage
        return values

    def draw(self, _context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        label = _OP_LABELS[self.operation]
        layout.label(text=_text(*label), translate=False)
        layout.label(text=_text("Create an edited copy and keep the original.",
                                "元の形を残して、編集したコピーを作成します。"), translate=False, icon="DUPLICATE")
        for ui_name, _setting_name in _FIELDS[self.operation]:
            en, ja = _FIELD_LABELS[ui_name]
            layout.prop(self, ui_name, text=_text(en, ja), translate=False)
        layout.separator()
        en, ja = _FIELD_LABELS["allow_damage"]
        layout.prop(self, "allow_damage", text=_text(en, ja), translate=False)
        if self.allow_damage:
            layout.label(text=_text("The result may contain failed geometry checks.",
                                    "形状検査に失敗した結果も適用します。"),
                         translate=False, icon="ERROR")

    def execute(self, context):
        if not m.available:
            self.report({"ERROR"}, _text("Mesh editing is unavailable in this build.",
                                         "このビルドではメッシュ編集を利用できません。"))
            return {"CANCELLED"}
        source = _source(context)
        if source is None:
            self.report({"ERROR"}, _text("Select an editable mesh.", "編集できるメッシュを選択してください。"))
            return {"CANCELLED"}
        if not self.target_token:
            self.target_token = str(source.as_pointer())
            self.target_name = source.name
            self.mode_at_open = context.mode
        if (self.target_token != str(source.as_pointer()) or self.target_name != source.name
                or self.mode_at_open != context.mode):
            self.report({"ERROR"}, _text("The mesh or mode changed. Reopen Shape Edit.",
                                         "対象メッシュかモードが変わりました。形状編集を開き直してください。"))
            return {"CANCELLED"}
        try:
            # edit_object retains the live selection and delegates to edit_mesh.
            result, separated, report = m.edit_object(source, self.operation, **self._settings())
        except (ValueError, RuntimeError, ReferenceError) as exc:
            reason = _localized_error(exc, ("", "選択と操作の設定を確認してください。"))
            self.report({"ERROR"}, _text(f"Shape edit failed ({reason})",
                                         f"形状編集に失敗しました（{reason}）"))
            return {"CANCELLED"}
        selection_error = None
        if context.mode == "OBJECT" and result != source:
            try:
                _select_result(context, result)
            except (ValueError, RuntimeError, ReferenceError) as exc:
                selection_error = exc
        _report_edit(self, result, separated, report, selection_error)
        return {"FINISHED"}


class VIEW3D_MT_meldor_shape_edit(bpy.types.Menu):
    bl_idname = _MENU
    bl_label = _TITLE
    bl_translation_context = "Operator"

    def draw(self, _context):
        layout = self.layout
        for index, (operation, en, ja) in enumerate(_OPERATIONS):
            if index in {2, 4, 6, 9, 13}:
                layout.separator()
            button = layout.operator(MESH_OT_meldor_shape_edit.bl_idname,
                                     text=_text(en, ja), translate=False)
            button.operation = operation


def _draw_object_menu(self, context):
    if context.mode == "OBJECT" and _source(context) is not None:
        self.layout.menu(_MENU, text=_text(_TITLE, "Meldor 形状編集"), translate=False)


def _draw_edit_mesh_menu(self, context):
    if context.mode == "EDIT_MESH" and _source(context) is not None:
        self.layout.menu(_MENU, text=_text(_TITLE, "Meldor 形状編集"), translate=False)


classes = (MESH_OT_meldor_shape_edit, VIEW3D_MT_meldor_shape_edit)


def _menus():
    from . import meldor_selection as selection
    return (
        (bpy.types.VIEW3D_MT_object, _draw_object_menu),
        (bpy.types.VIEW3D_MT_edit_mesh, _draw_edit_mesh_menu),
        (bpy.types.VIEW3D_MT_select_edit_mesh, selection.draw_selection_queries),
        (bpy.types.VIEW3D_MT_edit_mesh_edges, selection.draw_edge_tools),
        (bpy.types.VIEW3D_MT_edit_mesh_vertices, selection.draw_vertex_tools),
    )


def register_menus():
    from . import meldor_selection as selection
    items = {(_TITLE, en): ja for en, ja in _ENUM_TRANSLATIONS.items()}
    for rows in (selection._SIMILAR_ITEMS, selection._COMPARE_ITEMS, selection._MODE_ITEMS,
                 selection._MARK_ITEMS):
        items.update({("Meldor Selection", en): ja for _, en, ja, _ in rows})
    items.update({
        ("Operator", _TITLE): "Meldor 形状編集",
        ("Operator", "Meldor Selection Query"): "Meldor 選択ツール",
        ("Operator", "Meldor Edge Marks"): "Meldor 辺の印",
        ("Operator", "Meldor Selection Edit"): "Meldor 選択部分を編集",
    })
    bpy.app.translations.register(__name__, {"ja_JP": items})
    for menu, entry in _menus():
        menu.append(entry)


def unregister_menus():
    for menu, entry in reversed(_menus()):
        menu.remove(entry)
    bpy.app.translations.unregister(__name__)
