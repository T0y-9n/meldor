# SPDX-License-Identifier: GPL-3.0-or-later
"""Transfer surface detail from the other selected mesh to the active mesh."""

import json

import bpy
from bpy.props import EnumProperty, FloatProperty, IntProperty

import meldor as md
from .meldor_mesh_ui import _localized_error, text, draw_fields


_BAKE_ERRORS = {
    "Choose two meshes in Object Mode": "オブジェクトモードでメッシュを2つ選んでください。",
    "Cannot bake a mesh with a singular transform": "変換に逆変換がないメッシュは焼き付けられません。尺度を確認してください。",
    "The active target needs a UV map": "転写先にUVマップを作成してください。",
    "Choose separate source and target meshes": "転写元と転写先には別々のメッシュを選んでください。",
    "Margin must be between 0 and 32 pixels": "余白は0〜32ピクセルで指定してください。",
    "Both meshes must be in the active view layer": "転写元と転写先を現在のビューレイヤーに置いてください。",
    "Could not pack the normal map": "法線マップを画像に格納できませんでした。",
}


def _pair(context):
    low = context.active_object
    selected = context.selected_objects
    if context.mode != 'OBJECT' or len(selected) != 2 or low not in selected:
        return None, None
    if any(ob.type != 'MESH' for ob in selected):
        return None, None
    return next(ob for ob in selected if ob != low), low


class OBJECT_OT_meldor_normals(bpy.types.Operator):
    bl_idname = "object.meldor_normals"
    caption = ("Meldor Bake Normal Map", "Meldor 法線マップを焼く")
    bl_label = caption[0]
    bl_options = {'REGISTER', 'UNDO'}

    width: IntProperty(default=256, min=1, max=2048)
    height: IntProperty(default=256, min=1, max=2048)
    margin: IntProperty(default=2, min=0, max=32)
    distance: FloatProperty(default=0, min=0, precision=5, subtype='DISTANCE')
    weight: EnumProperty(items=(('ANGLE', "Corner Angle", ""), ('AREA', "Triangle Area", "")),
                         default='ANGLE')

    @classmethod
    def register(cls):
        bpy.app.translations.register(__name__, {"ja_JP": {
            ("Operator", cls.caption[0]): cls.caption[1],
            ("*", "Corner Angle"): "角度", ("*", "Triangle Area"): "三角形の面積",
        }})

    @classmethod
    def unregister(cls):
        bpy.app.translations.unregister(__name__)

    @classmethod
    def description(cls, _context, _props):
        return text("Select the detailed mesh first and the UV target last.",
                    "高精細な物体を先に、UV のある転写先を最後に選択します。")

    @classmethod
    def poll(cls, context):
        if _pair(context)[0] is None:
            cls.poll_message_set(cls.description(context, None))
            return False
        return True

    def invoke(self, context, _event):
        self._pair = _pair(context)
        return context.window_manager.invoke_props_dialog(self, width=390)

    def draw(self, context):
        high, low = _pair(context)
        if low is None:
            return
        ui = self.layout
        ui.label(text=text("From  ", "転写元  ") + high.name)
        ui.label(text=text("To  ", "転写先  ") + low.name)
        ui.use_property_split = True
        draw_fields(ui, self, (
            ("width", "Width", "幅"), ("height", "Height", "高さ"),
            ("margin", "Edge Padding (px)", "塗り足し (px)"),
            ("distance", "Distance Limit (0 for none)", "最大距離（0 は制限なし）"),
            ("weight", "Normal Weight", "法線の重み"),
        ))
        if self.width * self.height > 1048576:
            ui.label(text=text("Use at most 1,048,576 pixels.", "総画素数は 1,048,576 以下です。"), icon='ERROR')

    def execute(self, context):
        high, low = _pair(context)
        if not low or getattr(self, "_pair", (high, low)) != (high, low):
            self.report({'ERROR'}, text("The selection changed.", "選択が変わりました。"))
            return {'CANCELLED'}
        try:
            image = md.bake_object(high, low, context=context, width=self.width, height=self.height,
                                   max_distance=self.distance or None, margin=self.margin,
                                   mode=int(self.weight == 'ANGLE'))
        except (ValueError, RuntimeError, OverflowError, ReferenceError, OSError) as exc:
            self.report({'ERROR'}, _localized_error(exc, (
                "Normal map baking failed.", "法線マップを焼き付けられませんでした。転写元と転写先のUVと設定を確認してください。",
            ), _BAKE_ERRORS))
            return {'CANCELLED'}
        count = json.loads(image["meldor_bake"])["covered"]
        self.report({'INFO'}, image.name + text(f" · {count} pixels", f" ・転写 {count} 画素"))
        return {'FINISHED'}


classes = (OBJECT_OT_meldor_normals,)
