# SPDX-License-Identifier: GPL-3.0-or-later
"""Create a separate subdivided mesh."""

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty

from .meldor_mesh_ui import MeshAction, available, draw_fields, enum_items

_BOUNDARY = (
    ('keep_corners', "Keep Corners", "境界の角を保持"),
    ('smooth', "Smooth Boundary", "境界を滑らかにする"),
)
_UV = (
    ('linear', "Linear", "線形補間"),
    ('keep_corners', "Keep UV Corners", "UV の角を保持"),
    ('keep_boundaries', "Keep UV Boundaries", "UV の境界を保持"),
    ('smooth_all', "Smooth All UVs", "UV 全体を滑らかにする"),
)


class OBJECT_OT_meldor_subdivide(MeshAction, bpy.types.Operator):
    bl_idname = "object.meldor_subdivide"
    caption = ("Meldor Subdivide Mesh", "Meldor 細分割")
    bl_label = caption[0]
    hint = ("Create a subdivided mesh with surface and UV boundary controls.",
            "境界や UV の扱いを指定し、細分割したメッシュを作成します。")
    bl_options = {'REGISTER', 'UNDO'}
    function = "subdivide_object"
    choices = (_BOUNDARY, _UV)

    simple: BoolProperty(default=False)
    levels: IntProperty(default=1, min=0, max=6)
    limit: BoolProperty(default=False)
    boundary: EnumProperty(items=enum_items(_BOUNDARY), default='keep_corners')
    uv_smooth: EnumProperty(items=enum_items(_UV), default='keep_boundaries')
    max_faces: IntProperty(default=131_072, min=1, max=131_072)

    def draw(self, _context):
        layout = self.layout
        layout.use_property_split = True
        draw_fields(layout, self, (
            ("simple", "Keep Original Shape", "元の形を保つ"),
            ("levels", "Levels", "細分割の段数"),
            ("max_faces", "Face Limit", "出力面数の上限"),
        ))
        if self.simple:
            return
        draw_fields(layout, self, (
            ("limit", "Use Limit Surface", "極限曲面に合わせる"),
            ("boundary", "Surface Boundary", "メッシュの境界"),
            ("uv_smooth", "UV Smoothing", "UV の平滑化"),
        ))

    def _shape_options(self):
        return dict(levels=self.levels, simple=self.simple, limit=self.limit and not self.simple,
                    boundary=self.boundary,
                    uv_smooth=self.uv_smooth, max_faces=self.max_faces)


classes = (OBJECT_OT_meldor_subdivide,) if available("subdivide_object") else ()
