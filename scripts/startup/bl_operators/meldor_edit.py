# SPDX-License-Identifier: GPL-3.0-or-later
"""Expose the basic mesh edits in mesh menus and operator search."""

import json
import math

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, StringProperty

import meldor as m

from .meldor_mesh_ui import _localized_error, _select_result


_TITLE = ("Meldor Basic Edit", "Meldor 基本編集")
_DESCRIPTION = ("Apply a basic mesh edit to the selected elements", "選択したメッシュ要素に基本編集を適用します")
_CONTEXT = _TITLE[0]
_SELECT = ("Select a mesh in Object Mode or Mesh Edit Mode.",
           "オブジェクトモードかメッシュの編集モードで、メッシュを選択してください。")
_UNAVAILABLE = ("Mesh editing is unavailable in this build.", "このビルドではメッシュの基本編集を利用できません。")
_BAD_PATH = ("Enter at least two distinct local XYZ points separated by semicolons.",
             "異なる2点以上のローカルXYZ座標をセミコロンで区切って入力してください。")
_BAD_AXIS = ("Enter a nonzero local direction.", "長さが0ではないローカル方向を指定してください。")
_BAD_LOCK = ("Enter nonnegative vertex indices separated by spaces or commas.",
             "0以上の頂点番号を空白かコンマで区切って入力してください。")
_COORD = 1_000_000
_COLLECT = {}

# Each operation names exactly the controls it uses.
_OPERATIONS = {
    "move": ("Move", "移動", ("offset",)),
    "rotate": ("Rotate", "回転", ("axis", "angle", "pivot")),
    "scale": ("Scale XYZ", "XYZ拡縮", ("factors", "pivot", "keep_outward")),
    "scale_along": ("Scale Along Axis", "軸に沿って拡縮", ("axis", "axis_factor", "pivot", "keep_outward")),
    "extrude_region": ("Extrude Region", "領域を押し出し", ("offset", "along_normal", "dissolve_orthogonal")),
    "extrude_edges": ("Extrude Edges", "辺を押し出し", ("offset", "along_normal")),
    "extrude_vertices": ("Extrude Vertices", "頂点を押し出し", ("offset", "along_normal")),
    "delete_vertices": ("Delete Vertices", "頂点を削除", ()),
    "delete_edges": ("Delete Edges", "辺を削除", ()),
    "delete_faces": ("Delete Faces", "面を削除", ()),
    "delete_only_faces": ("Delete Only Faces", "面だけを削除", ()),
    "dissolve_vertices": ("Dissolve Vertices", "頂点を溶解", ()),
    "dissolve_edges": ("Dissolve Edges", "辺を溶解", ()),
    "dissolve_faces": ("Dissolve Faces", "面を溶解", ()),
    "merge_center": ("Merge at Center", "中心に結合", ()),
    "merge_first": ("Merge at First", "最初に選んだ頂点に結合", ()),
    "merge_last": ("Merge at Last", "最後に選んだ頂点に結合", ()),
    "merge_point": ("Merge at Point", "指定位置に結合", ("point",)),
    "merge_collapse": ("Merge by Connected Part", "連結部分ごとに結合", ()),
    "merge_distance": ("Merge by Distance", "距離で結合", ("distance",)),
    "separate_out": ("Separate to Object", "別オブジェクトに分離", ()),
    "separate_split": ("Split in Mesh", "同じメッシュ内で切り離す", ()),
    "inset_region": ("Inset Region", "領域をインセット", ("thickness", "depth", "even_offset", "use_boundary")),
    "inset_individual": ("Inset Individual Faces", "面ごとにインセット", ("thickness", "depth", "even_offset", "use_boundary")),
    "loop_cut": ("Loop Cut", "ループカット", ("cuts",)),
    "knife_through": ("Knife Through", "ナイフ・貫通", ("path", "axis")),
    "knife_visible": ("Knife Visible", "ナイフ・見えている面", ("path", "axis")),
    "bridge_loops": ("Bridge Loops", "ループをブリッジ", ("bridge_cuts", "bridge_smooth", "twist")),
}
_PIVOTS = (
    ("median", "Selection Mean", "選択の平均"),
    ("bounds", "Bounds Center", "外接枠の中心"),
    ("origin", "Local Origin", "ローカル原点"),
    ("point", "Local Point", "ローカル指定位置"),
)
_HINTS = {
    "loop_cut": ("Select an edge in Edge Select mode to start each cut.",
                 "辺選択モードで、切断の起点となる辺を選択してください。"),
    "bridge_loops": ("Select two edge loops or two face regions.",
                     "辺のループを2本、または面の領域を2つ選択してください。"),
}
_WARN = (
    ("distorted", "Some faces became nonplanar", "平らでなくなった面があります"),
    ("inside_out", "A closed surface turned inward", "閉じた表面が内向きになりました"),
    ("dissolved_sides", "Overlapping side faces were dissolved", "重なった側面を溶解しました"),
    ("cut_ends_inside", "A knife endpoint left a face uncut", "経路が面の途中で終わり、その面は切断していません"),
    ("ring_ends", "The cut stopped at a non-quad face", "四角形でない面でループカットが止まりました"),
    ("uneven_bridge", "Unequal loops were joined using triangles", "頂点数の異なるループを三角形でつなぎました"),
)
_SKIP = (
    ("none", "Unspecified", "理由の指定なし"),
    ("locked", "Locked vertices", "固定された頂点"),
    ("not_disk", "The region cannot become one face", "領域を1枚の面にできません"),
    ("too_few", "Too few corners would remain", "面に残る角が不足します"),
)
_DAMAGE = (
    ("none", "None", "なし"),
    ("not_finite", "Non-finite values", "有限でない値"),
    ("non_manifold", "Non-manifold edges", "非多様体の辺"),
    ("winding", "Inconsistent face winding", "面の向きの食い違い"),
    ("degenerate", "Degenerate geometry", "退化した形状"),
    ("opened", "Unexpected opening", "予期しない開口"),
    ("overlap", "Overlapping faces", "面の重なり"),
)


def _text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def _field(en, ja, **options):
    _COLLECT[en] = ja
    return dict(name=en, translation_context=_CONTEXT, **options)


def _items(entries):
    entries = tuple(entries)
    _COLLECT.update({en: ja for _, en, ja in entries})
    return tuple((key, en, "") for key, en, _ in entries)


def _vector(en, ja, default=(0., 0., 0.)):
    return _field(en, ja, size=3, subtype='XYZ', default=default, min=-_COORD, max=_COORD)


def _source(context):
    obj = context.active_object
    if obj is None or obj.type != 'MESH' or context.scene is None:
        return None
    if context.mode == 'EDIT_MESH' and context.edit_object == obj:
        return obj
    if context.mode == 'OBJECT' and obj.select_get(view_layer=context.view_layer):
        return obj
    return None


def _knife_path(value):
    rows = value.replace("\r\n", "\n").replace("\r", "\n").replace("\n", ";").split(";", 100_000)
    points = []
    try:
        for row in rows:
            if not row.strip():
                continue
            point = tuple(float(word) for word in row.replace(",", " ").split())
            if len(point) != 3 or any(not math.isfinite(v) or abs(v) > _COORD for v in point):
                raise ValueError
            points.append(point)
        if not 2 <= len(points) <= 100_000 or all(point == points[0] for point in points):
            raise ValueError
    except ValueError as exc:
        raise ValueError(_text(*_BAD_PATH)) from exc
    return tuple(points)


def _locked_vertices(value):
    words = value.replace(",", " ").split()
    if any(not (word.isascii() and word.isdecimal() and len(word) <= 10) for word in words):
        raise ValueError(_text(*_BAD_LOCK))
    return tuple(dict.fromkeys(map(int, words)))


_EXTRA_WARNINGS = {
    20: ("Turned the surface outward", "面を外向きにそろえました"),
    21: ("Parts of the sweep overlap", "回転した部分が重なっています"),
    22: ("A cut could not be filled safely", "安全に埋められない切断面を開いたまま残しました"),
    23: ("Cut edges crossing the symmetry plane", "対称面をまたぐ辺を切断しました"),
    30: ("Used a fan for a folded face", "折れた面を扇状に分割しました"),
    31: ("Choose one closed loop with an even number of edges", "辺が偶数本の閉じた輪を1つ選んでください"),
    40: ("No path between the vertices", "2頂点を結ぶ経路がありません"),
    41: ("Some edges do not form a loop", "輪を作れない辺があります"),
    42: ("No UV map to compare", "比較できるUVマップがありません"),
    50: ("Skipped a group with too few points", "点が足りない部分を残しました"),
    60: ("Some selected edges could not be rotated", "回転できない辺がありました"),
    51: ("Could not determine a plane for part of the selection", "平面を決められない部分を残しました"),
}


def _code_label(code, descriptions, prefix):
    if descriptions is _WARN and code in _EXTRA_WARNINGS:
        return _text(*_EXTRA_WARNINGS[code])
    if descriptions is _SKIP and code == 10:
        return _text("Neither endpoint can be split", "両端の頂点を分離できません")
    if type(code) is int and 0 <= code < len(descriptions):
        return _text(*descriptions[code][1:])
    key = str(code).lower().removeprefix(prefix)
    for name, en, ja in descriptions:
        if key == name:
            return _text(en, ja)
    return str(code)


def _report_edit(operator, result, separated, report, selection_error):
    partial = report.get("status") == "partial"
    message = _text("Partial edit on {}", "「{}」の部分編集").format(result.name) if partial else _text(
        "Edited {}", "「{}」を編集しました").format(result.name)
    notes = []
    if separated is not None:
        notes.append(_text("Separated {}", "「{}」に分離しました").format(separated.name))
    warnings = report.get("warnings") or ()
    notes.extend(_code_label(code, _WARN, "warn_") for code in warnings)
    repair = report.get("uv_repair_faces") or ()
    if repair:
        notes.append(_text("Unwrap {} new faces with collapsed UVs",
                           "新しい{}面でUVがつぶれています。UV展開で直してください").format(len(repair)))
    skipped = report.get("skipped") or ()
    if skipped:
        reasons = dict.fromkeys(_code_label(code, _SKIP, "skip_") for code in report.get("skipped_why") or ())
        note = _text("Skipped {} elements", "{} 要素を除外").format(len(skipped))
        if reasons:
            note += " (" + ", ".join(reasons) + ")"
        notes.append(note)
    damage = report.get("damage")
    damaged = damage not in (None, 0, "", "none", "damage_none", "DAMAGE_NONE")
    if damaged:
        note = _text("Geometry check: {}", "形状検査で問題を検出（{}）").format(
            _code_label(damage, _DAMAGE, "damage_"))
        if report.get("bad") is not None:
            note += _text(" at index {}", " 番号 {}").format(report["bad"])
        notes.append(note)
    flipped = report.get("flipped_faces")
    if flipped:
        notes.append(_text("Corrected the winding of {} faces", "{} 面の向きを補正").format(flipped))
    if selection_error is not None:
        reason = _localized_error(selection_error, ("", "現在のビューレイヤーと選択状態を確認してください。"))
        note = _text("The result could not be selected", "結果を選択できませんでした")
        notes.append(_text(f"{note} ({reason})", f"{note}。{reason}"))
    level = {'WARNING'} if partial or warnings or repair or skipped or damaged or selection_error is not None else {'INFO'}
    operator.report(level, " | ".join((message, *notes)))


class MESH_OT_meldor_basic_edit(bpy.types.Operator):
    bl_idname = "mesh.meldor_basic_edit"
    bl_label, bl_description = _TITLE[0], _DESCRIPTION[0]
    bl_translation_context = 'Operator'
    bl_options = {'UNDO'}

    operation: EnumProperty(**_field("Operation", "操作", default="move",
                                     items=_items((key, en, ja) for key, (en, ja, _) in _OPERATIONS.items())))
    offset: FloatVectorProperty(**_vector("Local Offset", "ローカル移動量"))
    along_normal: FloatProperty(**_field("Normal Offset", "法線方向の移動量", min=-_COORD, max=_COORD))
    axis: FloatVectorProperty(**_vector("Local Axis", "ローカル軸", (0., 0., 1.)))
    angle: FloatProperty(**_field("Angle", "角度", subtype='ANGLE', min=-64., max=64.))
    factors: FloatVectorProperty(**_vector("Scale Factors", "XYZ倍率", (1., 1., 1.)))
    axis_factor: FloatProperty(**_field("Axis Scale Factor", "軸方向の倍率", default=1., min=-_COORD, max=_COORD))
    pivot: EnumProperty(**_field("Pivot", "基準点", items=_items(_PIVOTS), default="median"))
    point: FloatVectorProperty(**_vector("Local Point", "ローカル指定位置"))
    distance: FloatProperty(**_field("Merge Distance", "結合距離", default=0.0001, min=0., max=_COORD, precision=6))
    keep_outward: BoolProperty(**_field("Keep Faces Outward", "面の外向きを保持", default=True))
    dissolve_orthogonal: BoolProperty(**_field("Dissolve Overlapping Side Faces", "重なる側面を溶解", default=True))
    thickness: FloatProperty(**_field("Thickness", "厚み", min=0., max=_COORD))
    depth: FloatProperty(**_field("Normal Depth", "法線方向の深さ", min=-_COORD, max=_COORD))
    even_offset: BoolProperty(**_field("Even Offset", "均一な幅", default=True))
    use_boundary: BoolProperty(**_field("Inset Open Borders", "開いた境界も寄せる", default=True))
    cuts: IntProperty(**_field("Cut Count", "カット数", default=1, min=1, max=1000))
    factor: FloatProperty(**_field("Cut Position", "カット位置", min=-1., max=1.))
    path: StringProperty(**_field("Knife Path", "ナイフ経路"))
    bridge_cuts: IntProperty(**_field("Intermediate Loops", "間に入れるループ数", min=0, max=1000))
    bridge_smooth: FloatProperty(**_field("Bridge Smoothness", "ブリッジの滑らかさ", min=0., max=4.))
    twist: IntProperty(**_field("Twist Steps", "ねじりの段数", min=0, max=1_000_000))
    locked: StringProperty(**_field("Locked Vertex Indices", "固定する頂点番号"))
    skip_locked: BoolProperty(**_field("Skip Locked Elements", "固定に関わる要素を除外"))
    allow_damage: BoolProperty(**_field("Allow Failed Geometry Checks", "形状検査に失敗しても結果を返す"))

    @classmethod
    def poll(cls, context):
        if not m.available:
            cls.poll_message_set(_text(*_UNAVAILABLE))
        elif _source(context) is None:
            cls.poll_message_set(_text(*_SELECT))
        else:
            return True
        return False

    def invoke(self, context, _event):
        self._source = _source(context)
        self._mode = context.mode
        if self._source is None:
            self.report({'ERROR'}, _text(*_SELECT))
            return {'CANCELLED'}
        return context.window_manager.invoke_props_dialog(
            self, width=510, title=_text(*_TITLE), confirm_text=_text("Apply Edit", "編集を適用"), translate=False,
        )

    def check(self, _context):
        return True

    def _operation_fields(self):
        fields = list(_OPERATIONS[self.operation][2])
        if "pivot" in fields and self.pivot == "point":
            fields.insert(fields.index("pivot") + 1, "point")
        if self.operation == "loop_cut" and self.cuts == 1:
            fields.append("factor")
        return fields

    def draw(self, _context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.prop(self, "operation")
        hint = _HINTS.get(self.operation)
        if hint:
            layout.label(text=_text(*hint), translate=False)
        knife = self.operation.startswith("knife_")
        for field in self._operation_fields():
            if knife and field == "axis":
                layout.prop(self, field, text=_text("Local View Direction", "ローカル視線方向"), translate=False)
            else:
                layout.prop(self, field)
        if knife:
            layout.label(text=_text("Local XYZ points, e.g. -1,0,0; 1,0,0", "ローカルXYZの入力例　-1,0,0; 1,0,0"),
                         translate=False)
            layout.label(text=_text("With no face selection, the knife considers all faces.",
                                    "面の選択がなければ、ナイフは全ての面を対象にします。"), translate=False)
        if self.operation == "loop_cut" and self.cuts == 1:
            layout.label(text=_text("Position −1 to 1, with 0 at the center.", "位置は −1〜1、0 が中央です。"),
                         translate=False)
        layout.separator()
        for field in ("locked", "skip_locked", "allow_damage"):
            layout.prop(self, field)
        if self.allow_damage:
            layout.label(text=_text("The result may contain damaged geometry.", "結果に壊れた形状が含まれる場合があります。"),
                         translate=False, icon='ERROR')

    def _settings(self):
        options = {key: getattr(self, key) for key in self._operation_fields()}
        for key in ("axis", "offset", "factors", "point"):
            if key in options:
                options[key] = tuple(options[key])
        if "axis" in options and not any(options["axis"]):
            raise ValueError(_text(*_BAD_AXIS))
        if "path" in options:
            options["path"] = _knife_path(options["path"])
        if "axis_factor" in options:
            options["factors"] = (options.pop("axis_factor"), 1., 1.)
        options.update(locked=_locked_vertices(self.locked), skip_locked=self.skip_locked, allow_damage=self.allow_damage)
        return options

    def execute(self, context):
        if not m.available:
            self.report({'ERROR'}, _text(*_UNAVAILABLE))
            return {'CANCELLED'}
        source = _source(context)
        if source is None:
            self.report({'ERROR'}, _text(*_SELECT))
            return {'CANCELLED'}
        mode = context.mode
        if getattr(self, "_source", source) != source or getattr(self, "_mode", mode) != mode:
            self.report({'ERROR'}, _text("The mesh or mode changed. Reopen Basic Edit.",
                                        "対象メッシュかモードが変わりました。基本編集を開き直してください。"))
            return {'CANCELLED'}
        try:
            # Leaving all three selection arguments omitted preserves the live selection and its order.
            result, separated, report = m.edit_object(source, self.operation, **self._settings())
        except (ValueError, RuntimeError) as exc:
            reason = _localized_error(exc, ("", "選択範囲と操作の設定を確認してください。"))
            self.report({'ERROR'}, _text(f"Mesh edit failed ({reason})", f"メッシュを編集できませんでした。{reason}"))
            return {'CANCELLED'}

        selection_error = None
        if mode == 'OBJECT' and result != source:
            try:
                _select_result(context, result)
            except (ValueError, RuntimeError, ReferenceError) as exc:
                selection_error = exc
        _report_edit(self, result, separated, report, selection_error)
        return {'FINISHED'}

    @classmethod
    def register(cls):
        bpy.app.translations.register(__name__, {"ja_JP": {
            ("Operator", _TITLE[0]): _TITLE[1],
            ("Operator", "Meldor Batch Edit"): "Meldor 一括編集",
            ("Operator", _DESCRIPTION[0]): _DESCRIPTION[1],
            **{(_CONTEXT, en): ja for en, ja in _COLLECT.items()},
        }})

    @classmethod
    def unregister(cls):
        bpy.app.translations.unregister(__name__)


def _step_object(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError(_text("A step contains duplicate keys", "手順に同じ項目が複数あります"))
    return fields


class OBJECT_OT_meldor_edit_batch(bpy.types.Operator):
    """Run scripted edits as one undoable object operation."""
    bl_idname = "object.meldor_edit_batch"
    bl_label = "Meldor Batch Edit"
    bl_options = {'UNDO', 'INTERNAL'}

    steps_json: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return m.available and context.mode == 'OBJECT' and _source(context) is not None

    def execute(self, context):
        try:
            payload = self.steps_json
            if len(payload) > 2_097_152:
                raise ValueError(_text("The batch exceeds the text limit", "一括編集の文字数が上限を超えています"))
            steps = json.loads(payload, object_pairs_hook=_step_object)
            result, report = m.edit_object_batch(_source(context), steps=steps)
        except (ValueError, TypeError, OverflowError, RecursionError, RuntimeError) as exc:
            reason = _localized_error(exc, ("Check the input and selection.",
                                            "入力と選択範囲を確認してください。"))
            self.report({'ERROR'}, reason)
            return {'CANCELLED'}
        try:
            _select_result(context, result)
        except (ValueError, ReferenceError, RuntimeError):
            self.report({'WARNING'}, _text("Select the new copy in the Outliner.",
                                           "アウトライナーでコピーを選択してください。"))
        stats = report["stats"]
        self.report({'INFO'}, _text("Edits {count}, table reuses {reuse}",
                                    "一括編集 {count}手、接続表の再利用 {reuse}回").format(
                                        count=len(report["steps"]), reuse=stats["transforms_reused"]))
        return {'FINISHED'}


classes = (MESH_OT_meldor_basic_edit, OBJECT_OT_meldor_edit_batch)
