# SPDX-License-Identifier: GPL-3.0-or-later
"""Create a reduced copy of the selected mesh."""

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty

from .meldor_mesh_ui import MeshAction, available, draw_fields, enum_items

_METHOD = (
    ('collapse', "Collapse Edges", "辺を縮約"),
    ('unsubdivide', "Reverse Subdivision", "細分割を戻す"),
    ('planar', "Dissolve Planar Edges", "平面内の辺を溶解"),
    ('lod', "Distance Models (LOD)", "距離別モデル（LOD）"),
)
_SYMMETRY = (
    ('NONE', "None", "なし"),
    ('X', "X Axis", "X 軸"),
    ('Y', "Y Axis", "Y 軸"),
    ('Z', "Z Axis", "Z 軸"),
)
_PLANAR_FLAGS = (
    ("dissolve_boundaries", "Dissolve Boundary Vertices", "境界上の頂点も溶解"),
    ("delimit_normal", "Preserve Normal Boundaries", "法線の境界を保護"),
    ("delimit_material", "Preserve Material Boundaries", "材質の境界を保護"),
    ("delimit_seam", "Preserve Seams", "シームを保護"),
    ("delimit_sharp", "Preserve Sharp Edges", "シャープ辺を保護"),
    ("delimit_uv", "Preserve UV Boundaries", "UV の境界を保護"),
)


class OBJECT_OT_meldor_reduce(MeshAction, bpy.types.Operator):
    bl_idname = "object.meldor_reduce"
    caption = ("Meldor Reduce Mesh", "Meldor 減面")
    bl_label = caption[0]
    hint = ("Create a mesh with fewer faces and keep the source object.",
            "元のオブジェクトを残し、面数を減らしたメッシュを作成します。")
    bl_options = {'REGISTER', 'UNDO'}
    function = "reduce_object"
    choices = (_METHOD, _SYMMETRY)

    mode: EnumProperty(items=enum_items(_METHOD), default='collapse')
    protect_selection: BoolProperty(default=False, options={'SKIP_SAVE'})
    medium: IntProperty(default=60, min=1, max=99, subtype='PERCENTAGE')
    far: IntProperty(default=30, min=1, max=99, subtype='PERCENTAGE')
    ratio: FloatProperty(default=0.5, min=0, max=1, subtype='FACTOR')
    triangulate: BoolProperty(default=False)
    symmetry: EnumProperty(items=enum_items(_SYMMETRY), default='NONE')
    invert_group: BoolProperty(default=False)
    group_strength: FloatProperty(default=1, min=0, max=1, subtype='FACTOR')
    iterations: IntProperty(default=1, min=0, max=32)
    angle_deg: FloatProperty(default=5.0, min=0, max=180, precision=3)
    dissolve_boundaries: BoolProperty(default=False)
    delimit_normal: BoolProperty(default=True)
    delimit_material: BoolProperty(default=True)
    delimit_seam: BoolProperty(default=True)
    delimit_sharp: BoolProperty(default=True)
    delimit_uv: BoolProperty(default=True)
    max_faces: IntProperty(default=-1, min=-1, max=65_536)

    def draw(self, _context):
        layout = self.layout
        layout.use_property_split = True
        draw_fields(layout, self, (("mode", "Method", "方法"),))
        if self.mode == 'lod':
            from .meldor_mesh_lod import draw_levels
            draw_levels(self, _context)
            return
        if _context.mode == 'EDIT_MESH':
            draw_fields(layout, self, (("protect_selection", "Protect Selection", "選択箇所を保護"),))
        if self.mode == 'collapse':
            draw_fields(layout, self, (
                ("ratio", "Triangle Ratio", "残す三角形の割合"),
                ("triangulate", "Triangulate Output", "結果を三角面にする"),
                ("symmetry", "Symmetry", "対称軸"),
            ))
            if _context.active_object.vertex_groups:
                draw_fields(layout, self, (
                    ("invert_group", "Invert Vertex Weights", "頂点ウェイトを反転"),
                    ("group_strength", "Vertex Weight Influence", "頂点ウェイトの影響度"),
                ))
        elif self.mode == 'unsubdivide':
            draw_fields(layout, self, (("iterations", "Iterations", "反復回数"),))
        else:
            draw_fields(layout, self, (
                ("angle_deg", "Maximum Angle (°)", "溶解する最大角度 (°)"),
                *_PLANAR_FLAGS,
            ))
        draw_fields(layout, self, (("max_faces", "Face Target (-1 omits)", "目標面数（-1 は指定なし）"),))

    def execute(self, context):
        if self.mode == 'lod':
            from .meldor_mesh_lod import execute_levels
            return execute_levels(self, context)
        return super().execute(context)

    def _shape_options(self):
        options = dict(mode=self.mode, protect_selection=self.protect_selection,
                       max_faces=None if self.max_faces < 0 else self.max_faces)
        if self.mode == 'collapse':
            options.update(ratio=self.ratio, triangulate=self.triangulate,
                           symmetry=None if self.symmetry == 'NONE' else self.symmetry,
                           invert_group=self.invert_group, group_strength=self.group_strength)
        elif self.mode == 'unsubdivide':
            options["iterations"] = self.iterations
        else:
            options["angle_deg"] = self.angle_deg
            options.update((key, getattr(self, key)) for key, _en, _ja in _PLANAR_FLAGS)
        return options


classes = (OBJECT_OT_meldor_reduce,) if available("reduce_object") else ()
