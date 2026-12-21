# SPDX-License-Identifier: GPL-3.0-or-later
"""Create a separate mesh with the selected corners rounded."""

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty

from .meldor_mesh_ui import MeshAction, available, draw_fields, enum_items

_WIDTH = (
    ('offset', "Offset", "オフセット"),
    ('width', "Chord Width", "面取り帯の幅"),
    ('depth', "Depth", "深さ"),
    ('percent', "Percent", "割合"),
    ('absolute', "Absolute", "絶対距離"),
)
_OUTER = (
    ('sharp', "Sharp", "鋭角"),
    ('arc', "Arc", "円弧"),
    ('patch', "Patch", "パッチ"),
)
_INNER = _OUTER[:2]
_FILL = (
    ('grid', "Grid", "格子"),
    ('poly', "Polygon", "単一ポリゴン"),
)


class OBJECT_OT_meldor_fillet(MeshAction, bpy.types.Operator):
    bl_idname = "object.meldor_fillet"
    caption = ("Meldor Bevel", "Meldor 面取り")
    bl_label = caption[0]
    hint = ("Bevel the mesh selection into a new object.",
            "メッシュの選択箇所を面取りして、新しいオブジェクトを作成します。")
    bl_options = {'REGISTER', 'UNDO'}
    function = "bevel_object"
    choices = (_WIDTH, _OUTER, _FILL)

    width_mode: EnumProperty(items=enum_items(_WIDTH), default='offset')
    width: FloatProperty(default=0.1, min=0.000001, max=1_000_000, precision=5)
    segments: IntProperty(default=2, min=1, max=64)
    profile: FloatProperty(default=0.5, min=0, max=1, subtype='FACTOR')
    clamp: BoolProperty(default=True)
    advanced: BoolProperty(default=False, options={'SKIP_SAVE'})
    miter_outer: EnumProperty(items=enum_items(_OUTER), default='sharp')
    miter_inner: EnumProperty(items=enum_items(_INNER), default='sharp')
    spread: FloatProperty(default=0.1, min=0.000001, max=1_000_000, precision=5)
    fill: EnumProperty(items=enum_items(_FILL), default='grid')
    material: IntProperty(default=-1, min=-1)
    mark_seam: BoolProperty(default=False)
    mark_sharp: BoolProperty(default=False)
    strict: BoolProperty(default=True)

    def draw(self, _context):
        layout = self.layout
        layout.use_property_split = True
        amount = ("Width (%)", "幅 (%)") if self.width_mode == 'percent' else ("Width", "幅")
        draw_fields(layout, self, (
            ("width_mode", "Width Method", "幅の測り方"),
            ("width", *amount),
            ("segments", "Segments", "分割数"),
            ("profile", "Profile", "断面の丸み"),
            ("clamp", "Clamp Overlap", "重なる場合は幅を抑える"),
            ("advanced", "Corner and Attribute Settings", "角と属性の設定"),
        ))
        if self.advanced:
            box = layout.box()
            draw_fields(box, self, (
                ("miter_outer", "Outer Corner", "外角のつなぎ方"),
                ("miter_inner", "Inner Corner", "内角のつなぎ方"),
                ("fill", "Corner Fill", "角の面の張り方"),
            ))
            if self.miter_inner == 'arc':
                draw_fields(box, self, (("spread", "Inner Arc Spread", "内側の円弧の広がり"),))
            draw_fields(box, self, (
                ("material", "Material Slot (-1 inherits)", "材質枠（-1 は元の材質を引き継ぐ）"),
                ("mark_seam", "Carry Seams to Bevel Sides", "面取り帯の両側へシームを引き継ぐ"),
                ("mark_sharp", "Carry Sharp Edges to Bevel Sides", "面取り帯の両側へシャープを引き継ぐ"),
                ("strict", "Require All Selected Elements", "選択箇所すべてに適用できる場合だけ作成"),
            ))

    def _shape_options(self):
        return dict(width=self.width, width_mode=self.width_mode, segments=self.segments,
                    profile=self.profile, clamp=self.clamp, miter_outer=self.miter_outer,
                    miter_inner=self.miter_inner, spread=self.spread, fill=self.fill,
                    material=None if self.material < 0 else self.material, mark_seam=self.mark_seam,
                    mark_sharp=self.mark_sharp, strict=self.strict)


classes = (OBJECT_OT_meldor_fillet,) if available("bevel_object") else ()
