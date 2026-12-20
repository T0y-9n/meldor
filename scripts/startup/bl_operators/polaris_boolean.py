# SPDX-License-Identifier: GPL-3.0-or-later
"""User controls for the panel measurements in polaris_modeling."""

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty

from polaris_modeling import (
    _last_cut, _length, _text, available, cut_panel, locate_panel, measure_panel, refit_panel,
)


class OBJECT_OT_polaris_panel_cut(bpy.types.Operator):
    """Measure the first wall, preserve the next surface and leave the cutter editable"""

    bl_idname = "object.polaris_panel_cut"
    bl_label = "Measured Panel Cut"
    bl_options = {'REGISTER', 'UNDO'}

    face_index: IntProperty(name="Face", description="Evaluated face index, or -1 for the active face",
                            default=-1, min=-1)
    mode: EnumProperty(name="Cut", items=(
        ('THROUGH', "First Wall", "Stop before the next surface"),
        ('POCKET', "Recess", "Leave at least the requested back thickness"),
    ))
    width: FloatProperty(name="Width", subtype='DISTANCE', default=0.5, min=0.000001, precision=5)
    height: FloatProperty(name="Height", subtype='DISTANCE', default=0.25, min=0.000001, precision=5)
    depth: FloatProperty(name="Requested Depth", subtype='DISTANCE', default=0.1, min=0.000001, precision=5)
    reserve: FloatProperty(name="Leave at Least", subtype='DISTANCE', default=0.01, min=0.000001, precision=5)
    offset_x: FloatProperty(name="Offset X", subtype='DISTANCE', precision=5)
    offset_y: FloatProperty(name="Offset Y", subtype='DISTANCE', precision=5)
    angle: FloatProperty(name="Angle", subtype='ANGLE')
    protect_selected: BoolProperty(
        name="Protect Other Selected Meshes",
        description="Keep the cutter clear of the surfaces of other selected meshes",
        default=True,
    )

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        return ob is not None and ob.type == 'MESH' and ob.mode == 'OBJECT' and ob.is_editable

    def _options(self, context):
        obj = context.active_object
        guards = [other for other in context.selected_objects
                  if other != obj and other.type == 'MESH'] if self.protect_selected else ()
        return dict(face_index=self.face_index, width=self.width, height=self.height,
                    depth=self.depth, reserve=self.reserve, through=self.mode == 'THROUGH',
                    offset_x=self.offset_x, offset_y=self.offset_y, angle=self.angle, protect=guards)

    def _preview(self, context):
        # Keep draw() read-only, and never reuse these measurements on execute.
        try:
            plan = measure_panel(context, context.active_object, **self._options(context))
        except (ValueError, RuntimeError) as exc:
            self._summary = [(str(exc), 'ERROR')]
            return
        wall = _length(context, plan.thickness_min)
        if plan.thickness_max - plan.thickness_min > 1e-7 * plan.thickness_max:
            wall += " – " + _length(context, plan.thickness_max)
        rows = [(_text("Wall thickness  ", "板厚  ") + wall, 'MOD_SOLIDIFY')]
        if plan.clearance >= 0:
            rows.append((_text("Gap behind wall  ", "裏の隙間  ") + _length(context, plan.clearance), 'DRIVER_DISTANCE'))
        if self.mode == 'POCKET':
            rows.append((_text("Minimum left  ", "加工後の最小厚  ") + _length(context, plan.remaining), 'CHECKMARK'))
        adjusted = self.mode == 'POCKET' and plan.depth < self.depth
        caption = _text("Adjusted depth  ", "補正後の深さ  ") if adjusted else _text("Cutter depth  ", "型の深さ  ")
        rows.append((caption + _length(context, plan.depth), 'INFO' if adjusted else 'CHECKMARK'))
        self._summary = rows

    def invoke(self, context, event):
        self._preview(context)
        return context.window_manager.invoke_props_dialog(
            self, width=390, title=_text("Measured Panel Cut", "板厚を測って切り抜く"),
        )

    def check(self, context):
        self._preview(context)
        return True

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.prop(self, "face_index", text=_text("Face", "面番号"))
        row = layout.row(align=True)
        row.use_property_split = False
        row.prop_enum(self, "mode", 'THROUGH', text=_text("First Wall", "手前の板を貫通"))
        row.prop_enum(self, "mode", 'POCKET', text=_text("Recess", "くぼみ"))
        layout.prop(self, "width", text=_text("Width", "幅"))
        layout.prop(self, "height", text=_text("Height", "高さ"))
        if self.mode == 'POCKET':
            layout.prop(self, "depth", text=_text("Requested Depth", "希望の深さ"))
            layout.prop(self, "reserve", text=_text("Leave at Least", "最低残し厚"))
        layout.prop(self, "offset_x", text=_text("Offset X", "横のずれ"))
        layout.prop(self, "offset_y", text=_text("Offset Y", "縦のずれ"))
        layout.prop(self, "angle", text=_text("Angle", "回転角"))
        count = sum(1 for ob in context.selected_objects if ob != context.active_object and ob.type == 'MESH')
        caption = _text("Protect Other Selected Meshes", "選択した別部品を保護")
        layout.prop(self, "protect_selected", text=f"{caption} ({count})")
        if getattr(self, "_summary", None):
            summary = layout.box()
            summary.use_property_split = False
            for text, icon in self._summary:
                row = summary.row()
                row.alert = icon == 'ERROR'
                row.label(text=text, icon=icon, translate=False)

    def execute(self, context):
        obj = context.active_object
        try:
            _, plan = cut_panel(context, obj, **self._options(context))
        except (ValueError, RuntimeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        fmt = _text("Wall %s, cutter depth %s, remaining %s", "板厚 %s、型の深さ %s、残り %s")
        self.report({'INFO'}, fmt % tuple(_length(context, v) for v in (
            plan.thickness_min, plan.depth, plan.remaining,
        )))
        return {'FINISHED'}


class OBJECT_OT_polaris_panel_refit(bpy.types.Operator):
    """Remeasure the last panel cut and keep manual changes intact"""

    bl_idname = "object.polaris_panel_refit"
    bl_label = "Refit Measured Panel Cut"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _last_cut(context.active_object) is not None

    def execute(self, context):
        try:
            plan = refit_panel(context, context.active_object)
        except (ValueError, RuntimeError, TypeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, _text("New depth  ", "再計測した深さ  ") + _length(context, plan.depth))
        return {'FINISHED'}


class OBJECT_OT_polaris_panel_pick(bpy.types.Operator):
    """Click a surface to place a measured cut, or Shift-click to use the face center"""

    bl_idname = "object.polaris_panel_pick"
    bl_label = "Pick Panel Cut Position"

    @classmethod
    def poll(cls, context):
        return (context.area is not None and context.area.type == 'VIEW_3D'
                and OBJECT_OT_polaris_panel_cut.poll(context))

    def invoke(self, context, event):
        if not context.region_data:
            return {'CANCELLED'}
        self._piece = context.active_object
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set(_text(
            "Click to place the cut    Shift-click for face center    Esc to cancel",
            "クリックで切り抜き位置を指定    Shift とクリックで面の中央    Esc で取り消し"))
        return {'RUNNING_MODAL'}

    def cancel(self, context):
        context.workspace.status_text_set(None)

    def modal(self, context, event):
        if (event.type in {'RIGHTMOUSE', 'ESC'} or context.active_object != self._piece
                or not context.region_data):
            self.cancel(context)
            return {'CANCELLED'}
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return {'PASS_THROUGH'}
        if event.type != 'LEFTMOUSE' or event.value != 'PRESS':
            return {'RUNNING_MODAL'}
        from bpy_extras import view3d_utils
        region, view = context.region, context.region_data
        xy = (event.mouse_region_x, event.mouse_region_y)
        if not (0 <= xy[0] < region.width and 0 <= xy[1] < region.height):
            return {'RUNNING_MODAL'}
        try:
            origin = view3d_utils.region_2d_to_origin_3d(region, view, xy)
            direction = view3d_utils.region_2d_to_vector_3d(region, view, xy)
            position = locate_panel(context, self._piece, origin, direction, centered=event.shift)
        except (ValueError, RuntimeError) as exc:
            self.report({'WARNING'}, str(exc))
            return {'RUNNING_MODAL'}
        self.cancel(context)
        result = bpy.ops.object.polaris_panel_cut('INVOKE_DEFAULT', **position)
        return {'FINISHED'} if 'RUNNING_MODAL' in result else {'CANCELLED'}


classes = (
    OBJECT_OT_polaris_panel_cut,
    OBJECT_OT_polaris_panel_refit,
    OBJECT_OT_polaris_panel_pick,
) if available else ()
