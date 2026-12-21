# SPDX-License-Identifier: GPL-3.0-or-later
"""Selection and marking tools for the standard mesh menus."""

import math

import bpy
import meldor as m
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty

from .meldor_edit import _WARN, _code_label, _report_edit, _source
from .meldor_mesh_ui import _localized_error, _select_result


_MAX_COORD = 1_000_000.0
_DELIMIT = {"seam": 1, "sharp": 2, "material": 4, "ngons": 8,
            "inner_corners": 16, "outer_corners": 32}
_NON_MANIFOLD = {"wire": 1, "boundary": 2, "multi_face": 4,
                 "non_contiguous": 8, "vertices": 16}

_QUERY_OPERATIONS = (
    ("select_loop", "Select Loop", "辺ループを選択"),
    ("select_ring", "Select Ring", "辺リングを選択"),
    ("select_region_border", "Select Region Border", "面領域の縁を選択"),
    ("grow", "Grow Selection", "選択範囲を広げる"),
    ("shrink", "Shrink Selection", "選択範囲を狭める"),
    ("select_linked", "Select Linked", "つながった要素を選択"),
    ("select_sharp", "Select Sharp Edges", "鋭い辺を選択"),
    ("select_non_manifold", "Select Non-Manifold", "非多様体を選択"),
    ("select_similar", "Select Similar", "似た要素を選択"),
    ("shortest_path", "Shortest Path", "最短経路を選択"),
)
_MARK_OPERATIONS = (
    ("mark", "Mark or Clear", "辺の印を付ける／解除"),
    ("sharp_by_angle", "Sharp by Angle", "角度でシャープを設定"),
    ("seams_from_islands", "Seams from Islands", "UV島の縁にシームを設定"),
)
_EDIT_OPERATIONS = (
    ("shrink_fatten", "Shrink/Fatten", "縮小／膨張"),
    ("edge_slide", "Edge Slide", "辺をスライド"),
    ("vertex_slide", "Vertex Slide", "頂点をスライド"),
    ("edge_split", "Edge Split", "辺を分割"),
    ("rip", "Rip", "切り離す"),
)

_SIMILAR_ITEMS = (
    ("VERT_EDGES", "Vertex Edge Count", "頂点の辺数", 0),
    ("VERT_FACES", "Vertex Face Count", "頂点の面数", 1),
    ("VERT_NORMAL", "Vertex Normal", "頂点法線", 2),
    ("EDGE_LENGTH", "Edge Length", "辺の長さ", 3),
    ("EDGE_DIR", "Edge Direction", "辺の向き", 4),
    ("EDGE_FACES", "Edge Face Count", "辺の面数", 5),
    ("EDGE_FACE_ANGLE", "Edge Face Angle", "辺の面角度", 6),
    ("EDGE_SEAM", "Seam", "シーム", 7),
    ("EDGE_SHARP", "Sharp", "シャープ", 8),
    ("EDGE_CREASE", "Crease", "クリース", 9),
    ("FACE_MATERIAL", "Face Material", "面の材質", 10),
    ("FACE_AREA", "Face Area", "面積", 11),
    ("FACE_SIDES", "Face Side Count", "面の辺数", 12),
    ("FACE_PERIMETER", "Face Perimeter", "面の周長", 13),
    ("FACE_NORMAL", "Face Normal", "面法線", 14),
    ("FACE_COPLANAR", "Coplanar", "同一平面", 15),
)
_COMPARE_ITEMS = (("EQUAL", "Equal", "同じ", 0),
                  ("GREATER", "Greater", "より大きい", 1),
                  ("LESS", "Less", "より小さい", 2))
_MODE_ITEMS = (("VERTEX", "Vertex", "頂点", 0),
               ("EDGE", "Edge", "辺", 1),
               ("FACE", "Face", "面", 2))
_MARK_ITEMS = (("SEAM", "Seam", "シーム", 0),
               ("SHARP", "Sharp", "シャープ", 1),
               ("CREASE", "Crease", "クリース", 2))


def _text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def _localized_enum_items(rows):
    return tuple((key, en, "", value) for key, en, _, value in rows)


def _target_ok(context):
    if not m.available:
        return None
    try:
        obj = _source(context)
    except (ValueError, RuntimeError, ReferenceError):
        return None
    return obj


def _capture_target(operator, context):
    obj = _target_ok(context)
    if obj is None:
        return None
    operator.target_token = str(obj.as_pointer())
    operator.target_name = obj.name
    operator.target_mode = context.mode
    return obj


def _same_target(operator, context):
    obj = _target_ok(context)
    if obj is None:
        return None
    token = operator.target_token
    name = operator.target_name
    mode = operator.target_mode
    if token and (token != str(obj.as_pointer()) or name != obj.name or mode != context.mode):
        return None
    return obj


def _dialog(operator, context, title, has_fields=True):
    _capture_target(operator, context)
    if not has_fields:
        return operator.execute(context)
    return context.window_manager.invoke_props_dialog(
        operator, width=520, title=title, confirm_text=_text("Apply", "適用"), translate=False
    )


def _report_diagnostic(operator, operation, result):
    if operation in {item[0] for item in _MARK_OPERATIONS}:
        count = result["changed"]
        message = _text(f"Changed {count} edges on the copy", f"コピー上の辺を{count}本変更しました")
    else:
        selection = result["selection"]
        v, e, f = (len(selection[key]) for key in ("vertices", "edges", "faces"))
        message = _text(f"Selected {v} vertices, {e} edges, {f} faces", f"選択中の頂点 {v}、辺 {e}、面 {f}")
        if operation == "shortest_path" and 40 not in result["warnings"]:
            length = result["length"]
            message += _text(f" · Path length {length:.6g}", f"　経路長 {length:.6g}")
    for code in result["warnings"]:
        message += " · " + _code_label(code, _WARN, "warn_")
    operator.report({"WARNING"} if result["warnings"] else {"INFO"}, message)


def _delimit(operator, operation):
    names = {
        "select_loop": ("seam", "sharp", "inner_corners", "outer_corners"),
        "select_ring": ("seam", "sharp", "material", "ngons"),
        "select_linked": ("seam", "sharp", "material"),
    }[operation]
    return sum(_DELIMIT[name] for name in names if getattr(operator, "delimit_" + name))


class _TargetDialog:
    def _invoke(self, context, title, has_fields=True):
        obj = _capture_target(self, context)
        if obj is None:
            self.report({"ERROR"}, _text("Select an editable mesh.", "編集可能なメッシュを選択してください。"))
            return {"CANCELLED"}
        return _dialog(self, context, title, has_fields)


class MESH_OT_meldor_selection_query(_TargetDialog, bpy.types.Operator):
    bl_idname = "mesh.meldor_selection_query"
    bl_label = "Meldor Selection Query"
    bl_translation_context = "Operator"
    bl_options = {"REGISTER", "UNDO"}

    operation: EnumProperty(items=tuple((key, en, ja, i) for i, (key, en, ja) in enumerate(_QUERY_OPERATIONS)),
                            default="select_loop", options={"HIDDEN", "SKIP_SAVE"})
    target_name: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    target_token: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    target_mode: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    delimit_seam: BoolProperty(name="Stop at Seams")
    delimit_sharp: BoolProperty(name="Stop at Sharp Edges")
    delimit_material: BoolProperty(name="Stop at Material Borders")
    delimit_ngons: BoolProperty(name="Stop at N-gons", default=True)
    delimit_inner_corners: BoolProperty(name="Stop at Inner Corners")
    delimit_outer_corners: BoolProperty(name="Stop at Outer Corners", default=True)
    mode: EnumProperty(name="Mode", translation_context="Meldor Selection", items=_localized_enum_items(_MODE_ITEMS), default="VERTEX")
    face_step: BoolProperty(name="Face Step")
    sharpness: FloatProperty(name="Sharpness", default=math.radians(30.0), min=0.0,
                             max=math.pi, subtype="ANGLE")
    kind: EnumProperty(name="Similar To", translation_context="Meldor Selection", items=_localized_enum_items(_SIMILAR_ITEMS), default="FACE_AREA")
    compare: EnumProperty(name="Compare", translation_context="Meldor Selection", items=_localized_enum_items(_COMPARE_ITEMS), default="EQUAL")
    threshold: FloatProperty(name="Threshold", default=0.001, min=0.0, max=_MAX_COORD, precision=6)
    nm_wire: BoolProperty(name="Wire Edges", default=True)
    nm_boundary: BoolProperty(name="Boundary Edges", default=True)
    nm_multi_face: BoolProperty(name="Three or More Faces", default=True)
    nm_non_contiguous: BoolProperty(name="Inconsistent Face Winding", default=True)
    nm_vertices: BoolProperty(name="Disconnected Vertex Fans", default=True)
    start: IntProperty(name="Start Vertex", min=0, max=249_999, default=0)
    end: IntProperty(name="End Vertex", min=0, max=249_999, default=1)
    topology: BoolProperty(name="Count Edges")
    fill: BoolProperty(name="Fill Path")

    @classmethod
    def poll(cls, context):
        if context.mode != "EDIT_MESH":
            cls.poll_message_set(_text("Selection queries require Mesh Edit Mode.",
                                       "選択の問い合わせはメッシュ編集モードで使います。"))
            return False
        return _target_ok(context) is not None

    def invoke(self, context, _event):
        # Start a path at the first of two selected vertices, if available.
        if self.operation == "shortest_path":
            import bmesh
            mesh = bmesh.from_edit_mesh(context.edit_object.data)
            endpoints = [i for i, vertex in enumerate(mesh.verts) if vertex.select and not vertex.hide]
            if len(endpoints) == 2:
                self.start, self.end = endpoints
        self.delimit_seam = self.operation == "select_linked"
        self.delimit_sharp = False
        self.delimit_material = False
        self.delimit_ngons = self.operation == "select_ring"
        self.delimit_inner_corners = False
        self.delimit_outer_corners = self.operation == "select_loop"
        if self.operation in {"grow", "shrink"}:
            modes = context.tool_settings.mesh_select_mode
            active = next((mode for mode, enabled in zip(("VERTEX", "EDGE", "FACE"), modes) if enabled), "VERTEX")
            self.mode = active
        return self._invoke(context, _text("Meldor Selection Query", "Meldor 選択ツール"),
                             self.operation != "select_region_border")

    def draw(self, _context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        operation = self.operation
        labels = {
            "select_loop": ("Loop Delimiters", "ループの停止条件"),
            "select_ring": ("Ring Delimiters", "リングの停止条件"),
            "select_linked": ("Linked Delimiters", "つながりの停止条件"),
        }
        if operation in labels:
            en, ja = labels[operation]
            layout.label(text=_text(en, ja), translate=False)
            allowed = {
                "select_loop": ("seam", "sharp", "inner_corners", "outer_corners"),
                "select_ring": ("seam", "sharp", "material", "ngons"),
                "select_linked": ("seam", "sharp", "material"),
            }[operation]
            for name in allowed:
                key = "delimit_" + name
                label = {"seam": ("Seam", "シーム"), "sharp": ("Sharp", "シャープ"),
                         "material": ("Material", "材質"), "ngons": ("N-gons", "多角形"),
                         "inner_corners": ("Inner Corners", "内角"),
                         "outer_corners": ("Outer Corners", "外角")}[name]
                layout.prop(self, key, text=_text(*label), translate=False)
        elif operation in {"grow", "shrink"}:
            layout.prop(self, "mode", text=_text("Element Mode", "要素モード"))
            layout.prop(self, "face_step", text=_text("Face Step", "面単位"))
        elif operation == "select_sharp":
            layout.prop(self, "sharpness", text=_text("Angle", "角度"))
        elif operation == "select_non_manifold":
            for key, label in (("nm_wire", ("Wire Edges", "面のない辺")),
                               ("nm_boundary", ("Boundary Edges", "境界辺")),
                               ("nm_multi_face", ("Three or More Faces", "3面以上の辺")),
                               ("nm_non_contiguous", ("Inconsistent Winding", "面の向きが不連続")),
                               ("nm_vertices", ("Disconnected Vertex Fans", "頂点の扇が分離"))):
                layout.prop(self, key, text=_text(*label), translate=False)
        elif operation == "select_similar":
            layout.prop(self, "kind", text=_text("Similar To", "比較対象"))
            layout.prop(self, "compare", text=_text("Comparison", "比較方法"))
            layout.prop(self, "threshold", text=_text("Threshold", "しきい値"))
        elif operation == "shortest_path":
            layout.prop(self, "start", text=_text("Start Vertex Index", "始点の頂点番号"))
            layout.prop(self, "end", text=_text("End Vertex Index", "終点の頂点番号"))
            layout.prop(self, "topology", text=_text("Count Edges", "辺数で数える"))
            layout.prop(self, "fill", text=_text("Fill Path", "経路を面で埋める"))

    def _options(self):
        op = self.operation
        if op in {"select_loop", "select_ring", "select_linked"}:
            return {"delimit": _delimit(self, op)}
        if op in {"grow", "shrink"}:
            return {"mode": {"VERTEX": 0, "EDGE": 1, "FACE": 2}[self.mode], "face_step": self.face_step}
        if op == "select_sharp":
            return {"sharpness": min(math.pi, self.sharpness)}
        if op == "select_non_manifold":
            flags = ((self.nm_wire, _NON_MANIFOLD["wire"]),
                     (self.nm_boundary, _NON_MANIFOLD["boundary"]),
                     (self.nm_multi_face, _NON_MANIFOLD["multi_face"]),
                     (self.nm_non_contiguous, _NON_MANIFOLD["non_contiguous"]),
                     (self.nm_vertices, _NON_MANIFOLD["vertices"]))
            return {"kinds": sum(value for enabled, value in flags if enabled)}
        if op == "select_similar":
            return {"kind": next(row[3] for row in _SIMILAR_ITEMS if row[0] == self.kind),
                    "compare": next(row[3] for row in _COMPARE_ITEMS if row[0] == self.compare),
                    "threshold": self.threshold}
        if op == "shortest_path":
            return {"start": self.start, "end": self.end,
                    "topology": self.topology, "fill": self.fill}
        return {}

    def execute(self, context):
        obj = _same_target(self, context)
        if obj is None or context.mode != "EDIT_MESH":
            self.report({"ERROR"}, _text("The edit-mode target changed. Reopen the query.",
                                         "編集対象が変わりました。問い合わせを開き直してください。"))
            return {"CANCELLED"}
        try:
            diagnostic = m.select_object(obj, operation=self.operation, **self._options())
        except (ValueError, RuntimeError, ReferenceError) as exc:
            reason = _localized_error(exc, ("", "選択と設定を確認してください。"))
            self.report({"ERROR"}, _text(f"Selection query failed ({reason})",
                                         f"選択の問い合わせに失敗しました（{reason}）"))
            return {"CANCELLED"}
        _report_diagnostic(self, self.operation, diagnostic)
        return {"FINISHED"}


class MESH_OT_meldor_edge_marks(_TargetDialog, bpy.types.Operator):
    bl_idname = "mesh.meldor_edge_marks"
    bl_label = "Meldor Edge Marks"
    bl_translation_context = "Operator"
    bl_options = {"REGISTER", "UNDO"}

    operation: EnumProperty(items=tuple((key, en, ja, i) for i, (key, en, ja) in enumerate(_MARK_OPERATIONS)),
                            default="mark", options={"HIDDEN", "SKIP_SAVE"})
    target_name: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    target_token: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    target_mode: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    kind: EnumProperty(name="Mark", translation_context="Meldor Selection", items=_localized_enum_items(_MARK_ITEMS), default="SEAM")
    clear: BoolProperty(name="Clear Mark")
    value: FloatProperty(name="Crease Value", min=0.0, max=1.0, precision=4, default=1.0)
    angle: FloatProperty(name="Angle", default=math.radians(30.0), min=0.0, max=math.pi, subtype="ANGLE")
    extend: BoolProperty(name="Keep Existing Sharp Edges")
    seams: BoolProperty(name="Mark Seams", default=True)
    sharp: BoolProperty(name="Mark Sharp Edges")

    @classmethod
    def poll(cls, context):
        return _target_ok(context) is not None and context.mode in {"OBJECT", "EDIT_MESH"}

    def invoke(self, context, _event):
        return self._invoke(context, _text("Meldor Edge Marks", "Meldor 辺の印"))

    def draw(self, _context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.label(text=_text("Apply edge marks to a copy.", "コピーに辺の印を反映します。"),
                     translate=False, icon="DUPLICATE")
        if self.operation == "mark":
            layout.prop(self, "kind", text=_text("Mark", "印"))
            layout.prop(self, "clear", text=_text("Clear", "解除"))
            if self.kind == "CREASE" and not self.clear:
                layout.prop(self, "value", text=_text("Crease Value", "クリース値"))
        elif self.operation == "sharp_by_angle":
            layout.prop(self, "angle", text=_text("Angle", "角度"))
            layout.prop(self, "extend", text=_text("Keep Existing Sharp Edges", "既存のシャープを保持"))
        else:
            layout.prop(self, "seams", text=_text("Mark Seams", "シームを付ける"))
            layout.prop(self, "sharp", text=_text("Mark Sharp Edges", "シャープを付ける"))

    def _options(self):
        if self.operation == "mark":
            kind = next(row[3] for row in _MARK_ITEMS if row[0] == self.kind)
            return {"kind": kind, "clear": self.clear, "value": self.value}
        if self.operation == "sharp_by_angle":
            return {"angle": min(math.pi, self.angle), "extend": self.extend}
        return {"mark_seams": self.seams, "mark_sharp": self.sharp}

    def execute(self, context):
        obj = _same_target(self, context)
        if obj is None:
            self.report({"ERROR"}, _text("The mesh target changed. Reopen Edge Marks.",
                                         "対象メッシュが変わりました。辺の印を開き直してください。"))
            return {"CANCELLED"}
        try:
            result, diagnostic = m.mark_object(obj, operation=self.operation, **self._options())
        except (ValueError, RuntimeError, ReferenceError) as exc:
            reason = _localized_error(exc, ("", "辺の選択と設定を確認してください。"))
            self.report({"ERROR"}, _text(f"Edge marking failed ({reason})",
                                         f"辺の印に失敗しました（{reason}）"))
            return {"CANCELLED"}
        selection_error = None
        if context.mode == "OBJECT":
            try:
                _select_result(context, result)
            except (ValueError, RuntimeError, ReferenceError) as exc:
                selection_error = str(exc)
        _report_diagnostic(self, self.operation, diagnostic)
        if selection_error:
            self.report({"WARNING"}, _text("The marked copy could not be selected.",
                                           "印を付けたコピーを選択できませんでした。"))
        return {"FINISHED"}


class MESH_OT_meldor_selection_edit(_TargetDialog, bpy.types.Operator):
    bl_idname = "mesh.meldor_selection_edit"
    bl_label = "Meldor Selection Edit"
    bl_translation_context = "Operator"
    bl_options = {"REGISTER", "UNDO"}

    operation: EnumProperty(items=tuple((key, en, ja, i) for i, (key, en, ja) in enumerate(_EDIT_OPERATIONS)),
                            default="edge_slide", options={"HIDDEN", "SKIP_SAVE"})
    target_name: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    target_token: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    target_mode: StringProperty(options={"HIDDEN", "SKIP_SAVE"})
    value: FloatProperty(name="Value", min=-_MAX_COORD, max=_MAX_COORD, precision=6)
    edge_value: FloatProperty(name="Slide", min=-1.0, max=1.0, precision=4)
    vertex_value: FloatProperty(name="Slide", min=0.0, max=1.0, precision=4, default=0.5)
    even: BoolProperty(name="Even Offset")
    flip: BoolProperty(name="Flip Side")
    allow_damage: BoolProperty(name="Allow Failed Geometry Checks")
    vertex: IntProperty(name="Vertex Index", min=0, default=0)
    toward: IntProperty(name="Along Edge To Vertex", min=0, default=1)

    @classmethod
    def poll(cls, context):
        return _target_ok(context) is not None and context.mode in {"OBJECT", "EDIT_MESH"}

    def invoke(self, context, _event):
        if self.operation == "edge_slide":
            self.edge_value = 0.0
        elif self.operation == "vertex_slide":
            self.vertex_value = 0.5
        return self._invoke(context, _text("Meldor Mesh Edit", "Meldor メッシュ編集"))

    def draw(self, _context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.label(text=_text("Make an edited copy.", "編集したコピーを作成します。"),
                     translate=False, icon="DUPLICATE")
        if self.operation == "shrink_fatten":
            layout.prop(self, "value", text=_text("Distance", "距離"))
            layout.prop(self, "even", text=_text("Even Offset", "面ごとに同じ距離"))
        elif self.operation == "edge_slide":
            layout.prop(self, "edge_value", text=_text("Slide", "移動量"))
            layout.prop(self, "flip", text=_text("Flip Side", "反対側"))
        elif self.operation == "vertex_slide":
            layout.prop(self, "vertex", text=_text("Vertex Index", "頂点番号"))
            layout.prop(self, "toward", text=_text("Along Edge To Vertex", "辺の終点頂点番号"))
            layout.prop(self, "vertex_value", text=_text("Slide", "移動量"))
        elif self.operation == "rip":
            layout.prop(self, "flip", text=_text("Flip Side", "反対側"))
        layout.separator()
        layout.prop(self, "allow_damage",
                    text=_text("Allow Failed Geometry Checks", "形状検査に失敗しても適用"))

    def _options(self):
        if self.operation == "shrink_fatten":
            return {"value": self.value, "even": self.even, "allow_damage": self.allow_damage}
        if self.operation == "edge_slide":
            return {"value": self.edge_value, "flip": self.flip, "allow_damage": self.allow_damage}
        if self.operation == "vertex_slide":
            return {"pairs": [(self.vertex, self.toward)], "value": self.vertex_value,
                    "allow_damage": self.allow_damage}
        if self.operation == "rip":
            return {"flip": self.flip, "allow_damage": self.allow_damage}
        return {"allow_damage": self.allow_damage}

    def execute(self, context):
        obj = _same_target(self, context)
        if obj is None:
            self.report({"ERROR"}, _text("The mesh target changed. Reopen Mesh Edit.",
                                         "対象メッシュが変わりました。メッシュ編集を開き直してください。"))
            return {"CANCELLED"}
        try:
            result, separated, report = m.edit_object(obj, self.operation, **self._options())
        except (ValueError, RuntimeError, ReferenceError) as exc:
            reason = _localized_error(exc, ("", "選択と編集の設定を確認してください。"))
            self.report({"ERROR"}, _text(f"Mesh edit failed ({reason})", f"メッシュ編集に失敗しました（{reason}）"))
            return {"CANCELLED"}
        selection_error = None
        if context.mode == "OBJECT" and result != obj:
            try:
                _select_result(context, result)
            except (ValueError, RuntimeError, ReferenceError) as exc:
                selection_error = exc
        _report_edit(self, result, separated, report, selection_error)
        return {"FINISHED"}


class VIEW3D_MT_meldor_selection_queries(bpy.types.Menu):
    bl_idname = "VIEW3D_MT_meldor_selection_queries"
    bl_label = "Meldor Selection Queries"

    def draw(self, layout_context):
        layout = self.layout
        for index, (operation, en, ja) in enumerate(_QUERY_OPERATIONS):
            if index in {3, 6, 9}:
                layout.separator()
            item = layout.operator(MESH_OT_meldor_selection_query.bl_idname,
                                   text=_text(en, ja), translate=False)
            item.operation = operation


class VIEW3D_MT_meldor_edge_tools(bpy.types.Menu):
    bl_idname = "VIEW3D_MT_meldor_edge_tools"
    bl_label = "Meldor Edge Tools"

    def draw(self, layout_context):
        layout = self.layout
        for operation, en, ja in _MARK_OPERATIONS:
            item = layout.operator(MESH_OT_meldor_edge_marks.bl_idname,
                                   text=_text(en, ja), translate=False)
            item.operation = operation
        layout.separator()
        for operation in ("edge_slide", "edge_split", "rip"):
            en, ja = next((en, ja) for key, en, ja in _EDIT_OPERATIONS if key == operation)
            item = layout.operator(MESH_OT_meldor_selection_edit.bl_idname,
                                   text=_text(en, ja), translate=False)
            item.operation = operation


class VIEW3D_MT_meldor_vertex_tools(bpy.types.Menu):
    bl_idname = "VIEW3D_MT_meldor_vertex_tools"
    bl_label = "Meldor Vertex Tools"

    def draw(self, layout_context):
        layout = self.layout
        for operation in ("shrink_fatten", "vertex_slide"):
            en, ja = next((en, ja) for key, en, ja in _EDIT_OPERATIONS if key == operation)
            item = layout.operator(MESH_OT_meldor_selection_edit.bl_idname,
                                   text=_text(en, ja), translate=False)
            item.operation = operation


def draw_selection_queries(self, context):
    if context.mode == "EDIT_MESH" and _target_ok(context) is not None:
        self.layout.menu(VIEW3D_MT_meldor_selection_queries.bl_idname,
                         text=_text("Meldor Selection", "Meldor 選択ツール"), translate=False)


def draw_edge_tools(self, context):
    if context.mode == "EDIT_MESH" and _target_ok(context) is not None:
        self.layout.menu(VIEW3D_MT_meldor_edge_tools.bl_idname,
                         text=_text("Meldor Edge Tools", "Meldor 辺ツール"), translate=False)


def draw_vertex_tools(self, context):
    if context.mode == "EDIT_MESH" and _target_ok(context) is not None:
        self.layout.menu(VIEW3D_MT_meldor_vertex_tools.bl_idname,
                         text=_text("Meldor Vertex Tools", "Meldor 頂点ツール"), translate=False)


classes = (
    MESH_OT_meldor_selection_query,
    MESH_OT_meldor_edge_marks,
    MESH_OT_meldor_selection_edit,
    VIEW3D_MT_meldor_selection_queries,
    VIEW3D_MT_meldor_edge_tools,
    VIEW3D_MT_meldor_vertex_tools,
)
