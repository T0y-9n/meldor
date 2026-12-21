# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared 3D View controls for available mesh operations."""

import bpy

import meldor as md

_MODES = {'OBJECT', 'EDIT_MESH'}
_OPERATORS = (
    ("OBJECT_OT_meldor_fillet", "bevel_object"),
    ("OBJECT_OT_meldor_reduce", "reduce_object"),
    ("OBJECT_OT_meldor_subdivide", "subdivide_object"),
    ("OBJECT_OT_meldor_normals", "bake_object"),
    ("OBJECT_OT_meldor_audit", "audit_mesh"),
)
_ERRORS = (ValueError, RuntimeError, TypeError, ReferenceError, AttributeError,
           ArithmeticError, KeyError, IndexError, OSError)


def text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def available(name):
    return bool(getattr(md, "available", True)) and callable(getattr(md, name, None))


def mesh_object(context):
    if context.mode not in _MODES or context.scene is None or context.scene.library:
        return None
    obj = context.active_object
    if obj is None or obj.type != 'MESH':
        return None
    if context.mode == 'EDIT_MESH':
        return obj if context.edit_object == obj else None
    return obj if obj.select_get(view_layer=context.view_layer) else None


def _select_result(context, result):
    layer = context.view_layer
    if layer.objects.get(result.name) != result:
        raise ValueError(text("The result is outside the active view layer.",
                              "結果のメッシュは現在のビューレイヤーに表示されていません。"))
    previous = tuple(context.selected_objects)
    result.select_set(True, view_layer=layer)
    if not result.select_get(view_layer=layer):
        raise ValueError(text("The result cannot be selected in the current view.",
                              "結果のメッシュは現在のビューで選択できません。"))
    layer.objects.active = result
    for obj in previous:
        if obj != result:
            obj.select_set(False, view_layer=layer)


def enum_items(entries):
    return tuple((key, en, "") for key, en, _ja in entries)


def draw_fields(layout, operator, fields):
    for name, en, ja in fields:
        layout.prop(operator, name, text=text(en, ja), translate=False)


class MeshAction:
    """The wrapper owns geometry and edit selections. The operator owns UI state."""

    @classmethod
    def register(cls):
        strings = {("*", en): ja for entries in cls.choices for _key, en, ja in entries}
        strings[("Operator", cls.bl_label)] = cls.caption[1]
        bpy.app.translations.register(cls.__module__, {"ja_JP": strings})

    @classmethod
    def unregister(cls):
        bpy.app.translations.unregister(cls.__module__)

    @classmethod
    def description(cls, _context, _properties):
        return text(*cls.hint)

    @classmethod
    def poll(cls, context):
        if not available(cls.function):
            cls.poll_message_set(text("This mesh tool is unavailable in this build.",
                                      "このビルドではこのメッシュ操作を利用できません。"))
            return False
        if mesh_object(context) is None:
            cls.poll_message_set(text("Select a mesh in Object Mode or Mesh Edit Mode.",
                                      "オブジェクトモードかメッシュの編集モードで、メッシュを選択してください。"))
            return False
        return True

    def invoke(self, context, _event):
        self._source = mesh_object(context)
        self._source_mode = context.mode
        return context.window_manager.invoke_props_dialog(
            self, width=420, title=text(*self.caption),
            confirm_text=text("Create Mesh", "メッシュを作成"), translate=False,
        )

    def check(self, _context):
        return True

    def execute(self, context):
        try:
            if not available(self.function):
                raise ValueError(text("This mesh tool is unavailable in this build.",
                                      "このビルドではこのメッシュ操作を利用できません。"))
            source = mesh_object(context)
            if source is None:
                raise ValueError(text("Select a mesh to process.", "処理するメッシュを選択してください。"))
            mode = context.mode
            if getattr(self, "_source", source) != source or getattr(self, "_source_mode", mode) != mode:
                raise ValueError(text("The source mesh or mode changed. Reopen the tool.",
                                      "元のメッシュかモードが変わりました。操作を開き直してください。"))
            result = getattr(md, self.function)(source, context=context, beside=True, **self._shape_options())
            if result is None or result == source or result.type != 'MESH':
                raise RuntimeError(text("The operation did not return a new mesh object.",
                                        "新しいメッシュオブジェクトが返されませんでした。"))
        except _ERRORS as exc:
            self.report({'ERROR'}, str(exc) or text("Mesh operation failed.", "メッシュを処理できませんでした。"))
            return {'CANCELLED'}

        stats = md.mesh_report(result)
        report = stats["report"]
        before, after = stats["triangles_before"], stats["triangles"]
        message = text(f"Triangles {before} → {after}", f"三角形 {before} → {after}")
        warning = report.get("status") == "partial"
        if report.get("clamp", 1) < 1:
            factor = report["clamp"]
            message += text(f" · width {factor:.1%}", f" ・幅を {factor:.1%} に調整")
            warning = True
        if warning and "stop" in report:
            descriptions = {
                "face_goal_unmet": ("Face target not reached", "目標の面数に未到達"),
                "blocked": ("No safe edge remains", "安全に減らせる辺なし"),
                "no_grid": ("No regular grid remains", "規則的な格子なし"),
                "safety": ("Stopped to protect the surface", "表面の保護のため停止"),
            }
            reason = report["stop"]
            message += " · " + text(*descriptions.get(reason, (reason, reason)))
        if isinstance(report.get("skipped"), list) and report["skipped"]:
            count = len(report["skipped"])
            message += text(f" · skipped {count}", f" ・未処理 {count} 箇所")
        self.report({'WARNING'} if warning else {'INFO'}, message)
        if mode == 'OBJECT':
            try:
                if context.mode != 'OBJECT':
                    raise ValueError(text("The mode changed while creating the result.",
                                          "結果を作成している間にモードが変わりました。"))
                _select_result(context, result)
            except _ERRORS as exc:
                self.report({'WARNING'}, str(exc))
        return {'FINISHED'}


def _tools():
    ready = []
    for class_name, function in _OPERATORS:
        cls = getattr(bpy.types, class_name, None)
        if cls is not None and available(function):
            ready.append(cls)
    return ready


def _draw_tools(layout):
    layout.operator_context = 'INVOKE_REGION_WIN'
    for operator in _tools():
        layout.operator(operator.bl_idname, text=text(*operator.caption), translate=False)


class VIEW3D_MT_meldor_mesh_tools(bpy.types.Menu):
    bl_label = "Mesh Tools"

    def draw(self, _context):
        _draw_tools(self.layout)

    @classmethod
    def register(cls):
        bpy.app.translations.register(__name__, {"ja_JP": {("*", "Mesh Tools"): "メッシュツール"}})

    @classmethod
    def unregister(cls):
        bpy.app.translations.unregister(__name__)


def draw_menu(self, context):
    """Call from the 3D View header in Object and Mesh Edit Mode for F3."""
    if mesh_object(context) is not None and _tools():
        self.layout.menu(VIEW3D_MT_meldor_mesh_tools.__name__,
                         text=text("Mesh Tools", "メッシュツール"), translate=False)


class VIEW3D_PT_meldor_mesh_tools(bpy.types.Panel):
    bl_label = "Mesh Tools"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Meldor"

    @classmethod
    def poll(cls, context):
        return mesh_object(context) is not None and bool(_tools())

    def draw(self, _context):
        _draw_tools(self.layout)


classes = (
    VIEW3D_MT_meldor_mesh_tools,
    VIEW3D_PT_meldor_mesh_tools,
)
