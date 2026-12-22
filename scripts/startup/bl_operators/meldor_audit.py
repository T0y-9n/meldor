# SPDX-License-Identifier: GPL-3.0-or-later
"""Display diagnostics for the evaluated mesh selected for inspection."""

import bpy
from bpy.app.handlers import persistent

import meldor as m

from .meldor_mesh_ui import _localized_error


def _selected_mesh(context):
    from meldor.audit_mesh import _selected_mesh as selected_mesh
    return selected_mesh(context)


_ACTION = ("Audit Mesh Shape", "形状検査")
_PANEL = ("Mesh Audit", "形状検査")
_RESULT = ("Mesh Audit Result", "形状検査結果")
_SHOW_RESULT = ("Show Last Audit", "直近の検査結果を表示")
_last_result = None
_NO_MESH = ("Select a mesh in Object Mode.", "オブジェクトモードでメッシュを選択してください。")
_UNAVAILABLE = ("Unavailable", "算出不可")
_YES_NO = (("No", "いいえ"), ("Yes", "はい"))
_STATUS = {
    "ok": ("Audit complete", "検査完了"),
    "issues": ("Issues found", "異常あり"),
    "incomplete": ("Audit incomplete", "一部未検査"),
}
_COMPLETE_WITH_WARNINGS = ("Audit complete with warnings", "検査完了・注意あり")
_INTERSECTION_NOT_CHECKED = {
    "work_limit": ("Unchecked (work limit)", "未検査（処理上限）"),
    "bvh_error": ("Unchecked (intersection check failed)", "未検査（交差判定に失敗）"),
}
_CORE_ERRORS = {
    "Select one mesh or make the intended selected mesh active":
        "メッシュを1つ選択するか、調べるメッシュをアクティブにしてください。",
    "A mesh in Object Mode is required": _NO_MESH[1],
    "A finite, positive scene unit scale is required": "シーンの単位尺度には有限の正の値が必要です。",
    "The evaluated object has no mesh": "評価後のオブジェクトにメッシュがありません。",
    "Evaluated mesh exceeds the audit work limit": "評価後メッシュが検査の処理上限を超えています。",
    "Non-finite or out-of-range mesh coordinates or transform":
        "メッシュ座標か変換に有限範囲外の値があります。",
}

_COUNTS = (
    ("vertices", "Vertices", "頂点"),
    ("edges", "Edges", "辺"),
    ("faces", "Faces", "面"),
    ("triangles", "Triangles", "三角形"),
)
_TOPOLOGY = (
    ("surface_components", "Surface components", "面の連結成分"),
    ("boundary_edges", "Open boundary edges", "開いた境界の辺"),
    ("boundary_loops", "Open boundary loops", "開いた境界ループ"),
    ("irregular_boundary_components", "Irregular boundaries", "不規則な境界成分"),
    ("non_manifold_edges", "Non-manifold edges", "非多様体の辺"),
    ("non_manifold_vertices", "Non-manifold vertices", "非多様体の頂点"),
    ("loose_edges", "Edges without faces", "面を持たない辺"),
    ("wire_only_vertices", "Wire-only vertices", "辺にだけ属する頂点"),
    ("isolated_vertices", "Isolated vertices", "孤立頂点"),
    ("duplicate_faces", "Duplicate faces", "重複面"),
    ("degenerate_faces", "Degenerate faces", "退化面"),
    ("degenerate_triangles", "Degenerate triangles", "退化三角形"),
)
_ORIENTATION = (
    ("outward", "Outward shells", "外向きの殻"),
    ("inward", "Inward shells", "内向きの殻"),
    ("indeterminate", "Indeterminate shells", "向きを判定できない殻"),
    ("unchecked", "Unchecked shells", "未検査の殻"),
)


def _text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def _measure(value, unit):
    return _text(*_UNAVAILABLE) if value is None else f"{value:.6g} {unit}"


def _xyz(values):
    if values is None:
        return _text(*_UNAVAILABLE)
    return " × ".join(f"{value:.6g}" for value in values) + " m"


def _intersection_value(result):
    status = result["status"]
    if status == "checked":
        return str(result["pairs"])
    if status == "not_applicable":
        return _text("Not applicable", "対象なし")
    return _text(*_INTERSECTION_NOT_CHECKED.get(result["reason"], ("Unchecked", "未検査")))


def _status(result):
    if result["status"] == "ok" and result["warning_codes"]:
        return _text(*_COMPLETE_WITH_WARNINGS)
    return _text(*_STATUS[result["status"]])


def _metric(layout, en, ja, value):
    row = layout.split(factor=0.63, align=True)
    row.label(text=_text(en, ja), translate=False)
    value_cell = row.row()
    value_cell.alignment = 'RIGHT'
    value_cell.label(text=str(value), translate=False)


def _stats(layout, values, fields):
    for key, en, ja in fields:
        _metric(layout, en, ja, values[key])


def _section(layout, en, ja):
    section = layout.box().column(align=True)
    section.label(text=_text(en, ja), translate=False)
    return section


def _draw_result(layout, result, alert):
    layout.ui_units_x = 41
    layout.label(text=result["object"], icon='OBJECT_DATA', translate=False)
    layout.label(text=_text("Evaluated mesh at time of audit", "検査実行時の評価後メッシュ"), translate=False)
    layout.label(text=_status(result), icon='ERROR' if alert else 'CHECKMARK', translate=False)
    columns = layout.split(factor=0.5)
    left, right = columns.column(), columns.column()
    counts = _section(left, "Mesh counts", "メッシュの要素数")
    _stats(counts, result["counts"], _COUNTS)
    topology = result["topology"]
    structure = _section(left, "Topology", "接続と境界")
    _metric(structure, "Closed surface", "閉じた表面", _text(*_YES_NO[topology["closed"]]))
    _stats(structure, topology, _TOPOLOGY)

    orientation = _section(right, "Orientation and intersections", "向きと自己交差")
    orientation.label(text=_text("Shell orientation before reflection", "殻の向きは反転前の判定"),
                      translate=False)
    _stats(orientation, result["orientation"], _ORIENTATION)
    _metric(orientation, "Winding conflicts", "向きが矛盾する辺", topology["winding_conflict_edges"])
    intersection = result["self_intersections"]
    orientation.label(text=_text("Intersecting triangle pairs", "交差する三角形の組"), translate=False)
    orientation.label(text=_intersection_value(intersection), translate=False)
    if intersection["status"] == "checked":
        orientation.label(text=_text("Pairs sharing vertices are skipped.", "頂点を共有する組は除外しています。"),
                          translate=False)
        orientation.label(text=_text("Coplanar overlaps may be missed.", "同一平面上の重なりは検出できない場合があります。"),
                          translate=False)

    transform = result["transform"]
    placement = _section(right, "Transform", "変換")
    axes = ", ".join(transform["negative_scale_axes"]) or "—"
    _metric(placement, "Negative scale axes", "負の尺度軸", axes)
    _metric(placement, "Mirrored in world", "ワールドで反転", _text(*_YES_NO[transform["world_mirrored"]]))
    _metric(placement, "Singular transform", "特異な変換", _text(*_YES_NO[transform["world_singular"]]))
    _metric(placement, "World determinant", "ワールド変換の行列式", f'{transform["world_determinant"]:.6g}')

    measurement = _section(layout, "World measurements", "ワールド寸法と体積")
    _metric(measurement, "Size X × Y × Z", "寸法 X × Y × Z", _xyz(result["bounds_world"]["size_m"]))
    _metric(measurement, "Volume", "体積", _measure(result["volume_m3"], "m³"))
    _metric(measurement, "Signed shell volume", "殻の符号付き体積",
            _measure(result["signed_shell_volume_m3"], "m³"))


def _summary(result):
    counts, topology = result["counts"], result["topology"]
    dimensions = _xyz(result["bounds_world"]["size_m"])
    volume = _measure(result["volume_m3"], "m³")
    intersections = _intersection_value(result["self_intersections"])
    return _text(
        "{} | {} | {} vertices, {} edges, {} faces | {} open loops | Intersection pairs {} | Size {} | Volume {}",
        "{}｜{}｜頂点 {}・辺 {}・面 {}｜開いた境界ループ {}｜交差する組 {}｜寸法 {}｜体積 {}",
    ).format(_status(result), result["object"], counts["vertices"], counts["edges"], counts["faces"],
             topology["boundary_loops"], intersections, dimensions, volume)


def _can_audit(context):
    return (context.mode == 'OBJECT' and context.scene is not None
            and any(obj.type == 'MESH' for obj in (getattr(context, "selected_objects", None) or ())))


def _result_key(context, source):
    return context.window.as_pointer(), context.scene.session_uid, source.session_uid


def _current_result(context):
    if _last_result is None or context.window is None or not _can_audit(context):
        return None
    try:
        key = _result_key(context, _selected_mesh(context))
    except (ValueError, ReferenceError):
        return None
    recorded_key, result = _last_result
    return result if key == recorded_key else None


@persistent
def _clear_result(_unused):
    global _last_result
    _last_result = None


def _show_result(operator, context, result):
    alert = result["status"] != "ok" or bool(result["warning_codes"])
    operator.report({'WARNING'} if alert else {'INFO'}, _summary(result))
    if not bpy.app.background and context.window is not None and context.area is not None:
        def draw(popup, _context):
            _draw_result(popup.layout, result, alert)

        context.window_manager.popup_menu(draw, title=_text(*_RESULT), icon='ERROR' if alert else 'INFO')


class OBJECT_OT_meldor_audit(bpy.types.Operator):
    bl_idname = "object.meldor_audit"
    caption = _ACTION
    bl_label = _ACTION[0]

    @classmethod
    def description(cls, _context, _properties):
        return _text("Inspect the selected mesh as evaluated with modifiers.",
                     "選択メッシュをモディファイア適用後の評価形状で検査します。")

    @classmethod
    def poll(cls, context):
        if _can_audit(context):
            return True
        cls.poll_message_set(_text(*_NO_MESH))
        return False

    def execute(self, context):
        global _last_result
        try:
            source = _selected_mesh(context)
            result = m.audit_mesh(source, context=context)
        except (ValueError, RuntimeError, ReferenceError) as exc:
            detail = _localized_error(exc, ("", "選択中のメッシュとビューレイヤーを確認してください。"),
                                      _CORE_ERRORS)
            self.report({'ERROR'}, _text("Mesh audit failed.", "形状検査に失敗しました。")
                        + (" " + detail if detail else ""))
            return {'CANCELLED'}

        if context.window is not None:
            _last_result = (_result_key(context, source), result)
        _show_result(self, context, result)
        return {'FINISHED'}


class OBJECT_OT_meldor_audit_result(bpy.types.Operator):
    bl_idname = "object.meldor_audit_result"
    bl_label = _SHOW_RESULT[0]

    @classmethod
    def poll(cls, context):
        return _current_result(context) is not None

    def execute(self, context):
        result = _current_result(context)
        if result is None:
            self.report({'WARNING'}, _text("Audit this mesh first.", "先にこのメッシュを検査してください。"))
            return {'CANCELLED'}
        _show_result(self, context, result)
        return {'FINISHED'}


def _draw_action(layout):
    row = layout.row()
    row.operator_context = 'EXEC_REGION_WIN'
    row.operator(OBJECT_OT_meldor_audit.bl_idname, text=_text(*_ACTION), icon='VIEWZOOM', translate=False)


def draw_menu(self, context):
    """Draw the shape audit entry from the standard Object menu."""
    if _can_audit(context):
        _draw_action(self.layout)
        if _current_result(context) is not None:
            self.layout.operator(OBJECT_OT_meldor_audit_result.bl_idname,
                                 text=_text(*_SHOW_RESULT), icon='INFO', translate=False)


class VIEW3D_PT_meldor_audit(bpy.types.Panel):
    bl_label = _PANEL[0]
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Item"

    @classmethod
    def poll(cls, context):
        return _current_result(context) is not None

    def draw(self, _context):
        self.layout.operator(OBJECT_OT_meldor_audit_result.bl_idname,
                             text=_text(*_SHOW_RESULT), icon='INFO', translate=False)

    @classmethod
    def register(cls):
        bpy.app.translations.register(__name__, {"ja_JP": {
            ("*", cls.bl_label): _PANEL[1],
            ("Operator", OBJECT_OT_meldor_audit.bl_label): _ACTION[1],
            ("Operator", _SHOW_RESULT[0]): _SHOW_RESULT[1],
        }})
        bpy.app.handlers.load_post.append(_clear_result)

    @classmethod
    def unregister(cls):
        bpy.app.handlers.load_post.remove(_clear_result)
        bpy.app.translations.unregister(__name__)
        _clear_result(None)


classes = (OBJECT_OT_meldor_audit, OBJECT_OT_meldor_audit_result, VIEW3D_PT_meldor_audit)
