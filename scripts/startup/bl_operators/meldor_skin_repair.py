# SPDX-License-Identifier: GPL-3.0-or-later
"""Preview repairs and motion-based changes from Object > Clean Up."""

import bpy
import meldor

from .meldor_mesh_ui import _select_result, text
from .meldor_transfer_motion import MeldorMotionTake, _frame_label, _list_takes, _selected_takes


_ORIGINAL = "_meldor_motion_original"


class OBJECT_OT_meldor_fill_skin_gaps(bpy.types.Operator):
    bl_idname = "object.meldor_fill_skin_gaps"
    bl_label = "Fill Missing Bone Weights on a Copy"
    bl_description = "Use connected neighbours to fill unweighted vertices on a preview copy"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return (meldor.available and context.mode == 'OBJECT' and obj is not None
                and obj.type == 'MESH' and obj.find_armature() is not None)

    def execute(self, context):
        source = context.active_object
        try:
            result, plan = meldor.fill_skin_gaps(source, context=context)
        except (ValueError, RuntimeError, TypeError, ReferenceError, ArithmeticError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        n = len(plan["changes"])
        missing = len(plan["isolated"]) + len(plan["conflict"])
        if result is None:
            self.report({'INFO'}, text(f"No weights changed. {missing} vertices need review.",
                                       f"補える点はありません。要確認は{missing}点です。"))
            return {'CANCELLED'}
        try:
            _select_result(context, result)
            source.hide_set(True, view_layer=context.view_layer)
        except (ValueError, RuntimeError, ReferenceError):
            self.report({'WARNING'}, text("Select the preview copy in the Outliner.",
                                          "アウトライナーで確認用の複製を選択してください。"))
        self.report({'INFO'}, text(f"Filled {n} vertices. Review {missing}. Rendering uses the original.",
                                   f"{n}点を補間し、{missing}点を保留しました。レンダーには元のメッシュを使います。"))
        return {'FINISHED'}

    @classmethod
    def register(cls):
        bpy.app.translations.register(__name__, {"ja_JP": {
            ("Operator", cls.bl_label): "ボーンの重みがない点を複製上で補間",
            ("*", cls.bl_description): "確認用の複製を作り、重みがない点を辺でつながった隣の点から補います。",
            ("Operator", "Refine Humanoid Skin Motion"): "人型の動きに合わせて重みを調整",
            ("*", "Fit a preview copy to one or more actions on the same rig"):
                "同じ骨格の1本以上の動作に合わせ、複製で重みを調整します。",
            ("*", "Fit multiple actions"): "複数の動作に合わせる",
            ("Operator", "Compare Motion Weights"): "調整前と調整後を切り替え",
            ("*", "Switch between the original and the preview at the current pose"):
                "現在の姿勢のまま、元のメッシュと調整後のメッシュを切り替えます。",
            ("*", "Evenly spaced samples including both action endpoints."): "アクションの開始と終了を含む等間隔のサンプル数です。",
        }})

    @classmethod
    def unregister(cls):
        bpy.app.translations.unregister(__name__)


def _refine_skin_source(context):
    obj = context.active_object
    if (not meldor.available or context.mode != 'OBJECT' or obj is None
            or obj.type != 'MESH' or len(context.selected_objects) != 1
            or context.selected_objects[0] != obj):
        return None
    if obj.get(_ORIGINAL) or obj.hide_render or obj.library or obj.data.library:
        return None
    rig = obj.find_armature()
    if rig is None or rig.type != 'ARMATURE' or not rig.animation_data or not rig.animation_data.action:
        return None
    try:
        roles = meldor.humanoid_map({b.name: b.parent.name if b.parent else None
                                     for b in rig.data.bones})
        if not all(roles[key] in obj.vertex_groups for key in
                   ("pelvis", "head", "L.upper_arm", "R.upper_arm", "L.thigh", "R.thigh")):
            return None
    except (ValueError, RuntimeError, TypeError, ReferenceError):
        return None
    return obj


class OBJECT_OT_meldor_refine_skin_motion(bpy.types.Operator):
    bl_idname = "object.meldor_refine_skin_motion"
    bl_label = "Refine Humanoid Skin Motion"
    bl_description = "Fit a preview copy to one or more actions on the same rig"
    bl_options = {'REGISTER', 'UNDO'}

    samples: bpy.props.IntProperty(
        name="Samples",
        description="Evenly spaced samples including both action endpoints.",
        default=24,
        min=2,
        max=96,
    )
    related: bpy.props.BoolProperty(name="Fit multiple actions", options={'SKIP_SAVE'})
    takes: bpy.props.CollectionProperty(type=MeldorMotionTake, options={'HIDDEN', 'SKIP_SAVE'})
    take_index: bpy.props.IntProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return _refine_skin_source(context) is not None

    def invoke(self, context, event):
        source = _refine_skin_source(context)
        if source is None:
            return {'CANCELLED'}
        self.related = False
        try:
            actions = meldor.related_humanoid_actions(source.find_armature())
            _list_takes(self, actions, extract=False)
        except (ValueError, RuntimeError, TypeError, ReferenceError, ArithmeticError) as exc:
            self.takes.clear()
            self.report({'WARNING'}, str(exc))
        return context.window_manager.invoke_props_dialog(self, width=420)

    def draw(self, context):
        source = _refine_skin_source(context)
        if source is None:
            return
        action = source.find_armature().animation_data.action
        layout = self.layout
        layout.label(text=text("Body", "素体") + "  " + source.name, icon='MESH_DATA')
        if len(self.takes) > 1:
            layout.prop(self, "related", text=text("Fit multiple actions", "複数の動作に合わせる"))
        if self.related and len(self.takes) > 1:
            layout.template_list("MELDOR_UL_motion_takes", "skin_motion", self, "takes",
                                 self, "take_index", rows=min(len(self.takes), 5), maxrows=5)
            count = sum(1 for i, t in enumerate(self.takes) if i == 0 or t.include)
            total = count * self.samples
            layout.prop(self, "samples", text=text("Samples per action", "動作ごとの姿勢数"))
            layout.label(text=text(f"Actions {count} / 8     Poses {total} / 96",
                                   f"動作 {count} / 8本　　調整に使う姿勢 {total} / 96"),
                         icon='ERROR' if count > 8 or total > 96 else 'TIME')
            if count > 8:
                layout.label(text=text("Select up to eight actions.", "動作は8本まで選べます。"))
            elif total > 96:
                layout.label(text=text(f"Use at most {96 // count} samples per action.",
                                       f"動作ごとの姿勢数を{96 // count}以下にしてください。"))
        else:
            layout.label(text=action.name, icon='ACTION', translate=False)
            _frame_label(layout, action)
            layout.prop(self, "samples", text=text("Samples", "姿勢数"))
        layout.label(text=text("Fit evenly spaced poses. Check every frame.",
                               "等間隔の姿勢で調整し、全コマを検査します。"))
        layout.label(text=text("Only common bones on this copy can change.",
                               "複製した素体の共通ボーンだけを調整します。"))
        layout.label(text=text("Rendering uses the original mesh.", "レンダーには元のメッシュを使います。"))

    def execute(self, context):
        source = _refine_skin_source(context)
        if source is None:
            return {'CANCELLED'}
        try:
            additional = ()
            if self.related:
                if not self.takes:
                    raise ValueError(text("Open the dialog to choose actions.",
                                          "画面を開いて動作を選んでください。"))
                additional = _selected_takes(self, source.find_armature())[1:]
                if len(additional) > 7:
                    raise ValueError(text("Select up to eight actions.", "動作は8本まで選べます。"))
            result, report = meldor.refine_skin_motion(
                source, samples=self.samples, additional_actions=additional, context=context)
        except (ValueError, RuntimeError, TypeError, ReferenceError, ArithmeticError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        changes = report["changes"]
        samples = report["verified"]
        before = float(report["before_rms"])
        after = float(report["after_rms"])
        if result is None:
            self.report({'INFO'}, text(
                f"No changes from {samples} samples. RMS {before:.5g} to {after:.5g} object units.",
                f"{samples}時点を調べましたが調整点はありません。誤差は{before:.5g}から{after:.5g}（オブジェクト距離単位）です。"))
            return {'CANCELLED'}
        try:
            result.hide_set(False, view_layer=context.view_layer)
            context.view_layer.update()
            _select_result(context, result)
            source.hide_set(True, view_layer=context.view_layer)
        except (ValueError, RuntimeError, ReferenceError):
            self.report({'WARNING'}, text(
                "Select the preview copy in the Outliner.",
                "アウトライナーで確認用の複製を選択してください。"))
        count = len(changes)
        self.report({'INFO'}, text(
            f"Refined {count} vertices. Checked {samples} poses. Edge RMS {before:.5g} to {after:.5g}.",
            f"{count}点を調整し、{samples}姿勢を検査しました。辺の伸縮誤差は{before:.5g}から{after:.5g}です。"))
        return {'FINISHED'}


def _comparison_targets(context):
    obj = context.active_object
    if (context.mode != 'OBJECT' or not obj or obj.type != 'MESH'
            or not obj.select_get() or len(context.selected_objects) != 1):
        return ()
    layer = context.view_layer
    original = obj.get(_ORIGINAL)
    rig = obj.find_armature()
    if not rig:
        return ()
    if original is not None:
        if (not isinstance(original, bpy.types.Object) or layer.objects.get(original.name) != original
                or not obj.hide_render):
            return ()
        candidates = (original,)
    else:
        candidates = (o for o in layer.objects if o.hide_render and o.get(_ORIGINAL) == obj)
    return tuple(o for o in candidates if o.type == 'MESH' and o.data != obj.data
                 and not o.hide_viewport and not o.hide_select and o.find_armature() == rig)


class OBJECT_OT_meldor_compare_skin_motion(bpy.types.Operator):
    bl_idname = "object.meldor_compare_skin_motion"
    bl_label = "Compare Motion Weights"
    bl_description = "Switch between the original and the preview at the current pose"
    bl_options = {'UNDO'}

    preview: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return bool(_comparison_targets(context))

    def invoke(self, context, event):
        candidates = _comparison_targets(context)
        if len(candidates) < 2 or self.preview:
            return self.execute(context)
        names = tuple(sorted(o.name for o in candidates))

        def draw(menu, _context):
            menu.layout.operator_context = 'EXEC_DEFAULT'
            for name in names:
                menu.layout.operator("object.meldor_compare_skin_motion",
                                     text=name, translate=False, icon='MESH_DATA').preview = name

        context.window_manager.popup_menu(draw, title=text("Compare with", "比較する調整案"))
        return {'CANCELLED'}

    def execute(self, context):
        candidates = _comparison_targets(context)
        if self.preview:
            candidates = tuple(o for o in candidates if o.name == self.preview)
        if len(candidates) != 1:
            self.report({'WARNING'}, text("Choose a motion preview for this body.",
                                          "この素体の調整案を選んでください。"))
            return {'CANCELLED'}
        current, other = context.active_object, candidates[0]
        layer = context.view_layer
        hidden = other.hide_get(view_layer=layer)
        try:
            other.hide_set(False, view_layer=layer)
            layer.update()
            if not other.visible_get(view_layer=layer):
                raise ValueError(text("The other mesh is hidden by its collection.",
                                      "切り替え先のコレクションが非表示です。"))
            _select_result(context, other)
            current.hide_set(True, view_layer=layer)
        except (ValueError, RuntimeError, ReferenceError) as exc:
            other.hide_set(hidden, view_layer=layer)
            _select_result(context, current)
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        self.report({'INFO'}, text("Adjusted weights", "調整後の重み") if other.get(_ORIGINAL)
                    else text("Original weights", "調整前の重み"))
        return {'FINISHED'}


classes = (OBJECT_OT_meldor_fill_skin_gaps, OBJECT_OT_meldor_refine_skin_motion,
           OBJECT_OT_meldor_compare_skin_motion)
