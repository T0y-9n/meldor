# SPDX-License-Identifier: GPL-3.0-or-later
"""Add motion transfer to the existing animation menu."""

import bpy
import meldor

from .meldor_mesh_ui import text


def _frames(act):
    return tuple(act.frame_range)


def _frame_label(layout, act):
    first, last = _frames(act)
    layout.label(text=text(f"Frames {first:g}–{last:g}", f"{first:g}〜{last:g}コマ"), icon='TIME')


def _duration(frames, samples):
    if frames != samples:
        return text(f"{samples:,} samples including subframes", f"{samples:,}時点（コマの間を含む）")
    return text(f"{frames:,} frames", f"{frames:,}コマ")


def _warn_placement(operator, result):
    if result["object_motion_omitted"]:
        operator.report({'WARNING'}, text("Object motion was excluded. Only the bones were keyed.",
                                         "骨格全体の移動、回転、拡縮は記録していません。"))


def _source(context):
    dst = context.active_object
    if (context.mode != 'OBJECT' or not dst or dst.type != 'ARMATURE'
            or not dst.select_get() or len(context.selected_objects) != 2):
        return None
    return next((o for o in context.selected_objects if o != dst and o.type == 'ARMATURE'), None)


class OBJECT_OT_meldor_transfer_motion(bpy.types.Operator):
    bl_idname = "object.meldor_transfer_motion"
    bl_label = "Transfer Humanoid Motion"
    bl_description = "Create a new action for the active rig from the other selected rig"
    bl_options = {'REGISTER', 'UNDO'}

    activate: bpy.props.BoolProperty(name="Play on Target", default=False)
    rest_fingers: bpy.props.BoolProperty(name="Reset Fingers to Rest", default=True)

    @classmethod
    def poll(cls, context):
        src = _source(context)
        return bool(meldor.available and src and src.animation_data and src.animation_data.action)

    def invoke(self, context, event):
        dst = context.active_object
        try:
            counts = [len(meldor.humanoid_map({b.name: b.parent.name if b.parent else None
                                               for b in obj.data.bones}))
                      for obj in (_source(context), dst)]
        except ValueError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        self._joints = min(counts)
        self._can_reset_fingers = counts == [22, 52]
        a = dst.animation_data
        self.activate = not (a and (a.action or a.drivers or a.use_tweak_mode
                                    or a.use_nla and any(not t.mute for t in a.nla_tracks)))
        return context.window_manager.invoke_props_dialog(self, width=380)

    def draw(self, context):
        src = _source(context)
        if not src or not src.animation_data or not src.animation_data.action:
            return
        layout = self.layout
        act = src.animation_data.action
        layout.label(text=text("From  ", "移動元　") + src.name, icon='ARMATURE_DATA')
        layout.label(text=text("To  ", "移動先　") + context.active_object.name, icon='ARMATURE_DATA')
        layout.label(text=act.name, icon='ACTION')
        _frame_label(layout, act)
        joints = getattr(self, "_joints", 0)
        if joints:
            layout.label(text=text(f"{joints} bones", f"ボーン{joints}本"), icon='BONE_DATA')
        if getattr(self, "_can_reset_fingers", False):
            layout.prop(self, "rest_fingers", text=text("Reset Fingers to Rest", "指を基準姿勢に戻す"))
        elif joints == 22:
            layout.label(text=text("Finger motion is excluded.", "指の動きは含みません。"), icon='INFO')
        layout.prop(self, "activate", text=text("Play on Target", "移動先に割り当てる"))
        if not self.activate:
            layout.label(text=text("Choose the result in the Action Editor.",
                                   "保存後はアクションエディターで選べます。"))

    def execute(self, context):
        if not type(self).poll(context):
            return {'CANCELLED'}
        try:
            action, result = meldor.retarget_action(
                _source(context), context.active_object, activate=self.activate,
                rest_fingers=self.rest_fingers, context=context)
        except (ValueError, RuntimeError, TypeError, ReferenceError, ArithmeticError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        joints = result["joints"]
        duration = _duration(result["frames"], result["samples"])
        self.report({'INFO'}, text(f"{action.name}  {joints} bones, {duration}",
                                  f"{action.name}  {joints}本のボーン、{duration}"))
        _warn_placement(self, result)
        return {'FINISHED'}

    @classmethod
    def register(cls):
        bpy.app.translations.register(__name__, {"ja_JP": {
            ("Operator", cls.bl_label): "人型の動作を移す",
            ("*", cls.bl_description): "一緒に選択した骨格の動作を、新しいアクションとして作業中の骨格に移します。",
        }})

    @classmethod
    def unregister(cls):
        bpy.app.translations.unregister(__name__)


class MeldorMotionTake(bpy.types.PropertyGroup):
    first: bpy.props.FloatProperty()
    last: bpy.props.FloatProperty()
    frames: bpy.props.IntProperty()
    samples: bpy.props.IntProperty()
    shapes: bpy.props.BoolProperty()
    include: bpy.props.BoolProperty(name="Include This Action", default=True)


class MELDOR_UL_motion_takes(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        if index == 0:
            row.label(text="", icon='CHECKMARK')
        else:
            row.prop(item, "include", text="")
        parts = row.split(factor=0.72)
        parts.enabled = index == 0 or item.include
        parts.label(text=item.name.removeprefix(context.active_object.name + "|"), translate=False)
        span = parts.row()
        span.alignment = 'RIGHT'
        span.label(text=f"{item.first:g}–{item.last:g}", translate=False)


def _list_takes(operator, actions, *, extract):
    operator.takes.clear()
    operator.take_index = 0
    for action in actions:
        take = operator.takes.add()
        take.name = action.name
        take.first, take.last = _frames(action)
        take.include = extract
        if extract:
            timing = meldor.humanoid_action_timing(action)
            take.frames = timing["frames"]
            take.samples = timing["samples"]
            take.shapes = len(action.slots) > 1


def _selected_takes(operator, rig):
    actions = meldor.related_humanoid_actions(rig)
    preview = tuple((t.name, t.first, t.last) for t in operator.takes)
    if len(actions) < 2 or (preview and preview != tuple((a.name, *_frames(a)) for a in actions)):
        raise ValueError(text("Reopen the dialog to check the actions.",
                              "画面を開き直して動作を確認してください。"))
    if not preview:
        return actions
    return tuple(a for i, a in enumerate(actions) if i == 0 or operator.takes[i].include)


class OBJECT_OT_meldor_extract_humanoid(bpy.types.Operator):
    bl_idname = "object.meldor_extract_humanoid"
    bl_label = "Extract Humanoid Rig"
    bl_description = "Make a separate standard skeleton with an optional copy of the current motion"
    bl_options = {'REGISTER', 'UNDO'}

    bake: bpy.props.BoolProperty(name="Include Current Motion", default=True)
    related: bpy.props.BoolProperty(name="Include Related Actions", default=False)
    takes: bpy.props.CollectionProperty(type=MeldorMotionTake, options={'HIDDEN', 'SKIP_SAVE'})
    take_index: bpy.props.IntProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        src = context.active_object
        return bool(meldor.available and context.mode == 'OBJECT' and src and src.type == 'ARMATURE'
                    and src.select_get() and len(context.selected_objects) == 1)

    def invoke(self, context, event):
        src = context.active_object
        try:
            self._joints = len(meldor.humanoid_map({b.name: b.parent.name if b.parent else None
                                                    for b in src.data.bones}))
        except ValueError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        self.bake = bool(src.animation_data and src.animation_data.action)
        self.related = False
        takes = meldor.related_humanoid_actions(src) if self.bake else ()
        try:
            _list_takes(self, takes, extract=True)
        except ValueError as exc:
            self.takes.clear()
            self.report({'WARNING'}, str(exc))
        return context.window_manager.invoke_props_dialog(self, width=380)

    def draw(self, context):
        if not type(self).poll(context):
            return
        layout = self.layout
        src = context.active_object
        layout.label(text=src.name, icon='ARMATURE_DATA', translate=False)
        joints = getattr(self, "_joints", 0)
        if joints:
            layout.label(text=text(f"{joints} bones, no mesh",
                                   f"共通ボーン{joints}本、メッシュなし"), icon='BONE_DATA')
        if src.animation_data and src.animation_data.action:
            if joints == 22 and self.bake:
                layout.label(text=text("Finger motion is excluded.", "指の動きは含みません。"), icon='INFO')
            layout.prop(self, "bake", text=text("Include Current Motion", "現在の動作を含める"))
            if self.bake:
                n = len(self.takes)
                if n > 1:
                    layout.prop(self, "related", text=text(
                        f"Include related actions ({n} total)", f"同じ骨格の動作も取り出す（計{n}本）"))
                if self.related and n > 1:
                    selected = [t for i, t in enumerate(self.takes) if i == 0 or t.include]
                    count = len(selected)
                    length = _duration(sum(t.frames for t in selected), sum(t.samples for t in selected))
                    layout.label(text=text(f"{count} selected, {length}",
                                           f"{count}本を選択、計{length}"), icon='TIME')
                    layout.template_list("MELDOR_UL_motion_takes", "extract", self, "takes",
                                         self, "take_index", rows=min(n, 5), maxrows=5)
                    if any(t.shapes for t in selected):
                        layout.label(text=text("Shape keys stay on the original meshes.",
                                               "シェイプキーは元のメッシュに残ります。"), icon='INFO')
                    layout.label(text=text("Switch actions in the Action Editor.",
                                           "アクションエディターで切り替えられます。"))
                else:
                    act = src.animation_data.action
                    layout.label(text=act.name, icon='ACTION', translate=False)
                    _frame_label(layout, act)

    def execute(self, context):
        if not type(self).poll(context):
            return {'CANCELLED'}
        src = context.active_object
        try:
            if self.bake and self.related:
                takes = _selected_takes(self, src)
                target, _, result = meldor.extract_humanoid_actions(src, takes, context=context)
            else:
                target, _, result = meldor.extract_humanoid(src, bake=self.bake, context=context)
        except (ValueError, RuntimeError, TypeError, ReferenceError, ArithmeticError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        # Leave the original in place and show the separate rig beside it.
        world = target.matrix_world
        points = [(world @ bone.head_local).x for bone in target.data.bones]
        target.location.x += max(points) - min(points) + 0.15
        src.select_set(False)
        target.select_set(True)
        context.view_layer.objects.active = target
        n = result["joints"]
        if "actions" in result:
            count = len(result["actions"])
            length = _duration(result["frames"], result["samples"])
            self.report({'INFO'}, text(f"{target.name}  {n} bones, {count} actions, {length}",
                                      f"{target.name}  ボーン{n}本、動作{count}本、計{length}"))
        else:
            self.report({'INFO'}, text(f"{target.name}  {n} bones", f"{target.name}  ボーン{n}本"))
        _warn_placement(self, result)
        return {'FINISHED'}

    @classmethod
    def register(cls):
        bpy.app.translations.register(__name__ + ".extract", {"ja_JP": {
            ("Operator", cls.bl_label): "人型の骨格を取り出す",
            ("*", "Include This Action"): "この動作を含める",
            ("*", "Include Current Motion"): "現在の動作を含める",
            ("*", "Include Related Actions"): "同じ骨格の動作も取り出す",
            ("*", cls.bl_description): "メッシュを含めず、共通の名前を付けた骨格と動作を取り出します。",
        }})

    @classmethod
    def unregister(cls):
        bpy.app.translations.unregister(__name__ + ".extract")


classes = (MeldorMotionTake, MELDOR_UL_motion_takes,
           OBJECT_OT_meldor_transfer_motion, OBJECT_OT_meldor_extract_humanoid)
