# SPDX-License-Identifier: GPL-3.0-or-later
"""Create a reduced copy of the selected mesh."""

from math import isfinite

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty

import meldor as m

from .meldor_mesh_ui import MeshAction, _MESH_ERRORS, _localized_error, available, draw_fields, enum_items, mesh_object, text

_METHOD = (
    ('collapse', "Collapse Edges", "辺を縮約"),
    ('unsubdivide', "Reverse Subdivision", "細分割を戻す"),
    ('planar', "Dissolve Planar Edges", "平面内の辺を溶解"),
    ('lod', "Distance Models (LOD)", "距離別モデル（LOD）"),
    ('auto', "Automatic (Screen Error)", "自動（画面の誤差）"),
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

_AUTO_ERRORS = {
    "fit_mm must be a finite positive number": "寸法の許容差には0より大きい数値を指定してください。",
    **_MESH_ERRORS,
    "Automatic reduction uses the original transform in Object Mode":
        "自動減面はオブジェクトモードで元の変換を保持したまま実行してください。",
    "bake_size must be an integer in 16..1024": "焼き付け解像度は16〜1024の整数で指定してください。",
    "Use one image per requested base_color, roughness, metallic or ao map":
        "ベースカラー・粗さ・金属度・環境遮蔽には、それぞれ画像を1つ指定してください。",
    "Triangle count changed during conversion": "メッシュの変換中に三角形数が変わりました。",
    "The requested map checks need an active UV map": "画像を比較するにはアクティブなUVマップが必要です。",
    "Repair collapsed source UV triangles first": "先に元のメッシュのつぶれたUV三角形を直してください。",
}
_AUTO_UNAVAILABLE = (
    "Automatic reduction is unavailable in this build.",
    "このビルドでは自動減面を利用できません。",
)
_AUTO_SELECT = (
    "Select the source mesh in Object Mode.",
    "オブジェクトモードで元のメッシュを選択してください。",
)
_MAPS = (
    ("base_color", "Base Color", "ベースカラー"),
    ("roughness", "Roughness", "粗さ"),
    ("metallic", "Metallic", "金属度"),
    ("ao", "Ambient Occlusion", "環境遮蔽"),
)
_REASONS = {
    "fit": ("Size or center exceeds the tolerance", "寸法か中心のずれが許容差を超えています"),
    "silhouette": ("Outline or opening changed", "輪郭や穴が変化"),
    "surface_coverage": ("Too few matching samples", "対応点が不足"),
    "surface_distance": ("Surface too far from the original", "表面のずれが大きすぎます"),
    "surface_unmeasurable": ("Surface could not be measured", "表面を測定できません"),
    "normal_unmeasurable": ("Missing normals", "法線を測定できません"),
    "normal_angle": ("Normal error too high", "法線のずれが大きすぎます"),
    "uv_degenerate": ("Collapsed UVs", "UVがつぶれています"),
    "uv_coverage": ("Insufficient UV coverage", "UVの測定点が不足"),
    "uv_drift": ("UV error too high", "UVのずれが大きすぎます"),
    "bake_angle": ("Baked normal error too high", "焼き付け後の法線のずれが大きすぎます"),
    "bake_failed": ("Check UVs and bake resolution", "UVと焼き付け解像度を確認してください"),
    "bake_coverage": ("Baked normals lack coverage", "焼き付けた法線の測定点が不足"),
    "minimum_size": ("Already at minimum size", "これ以上減らせません"),
    "no_safe_reduction": ("No safe reduction", "形を保ったまま減面できません"),
}


def _stop_reason(code):
    if code in _REASONS:
        return text(*_REASONS[code])
    for key, en, ja in _MAPS:
        if code == key + "_error":
            return text(en + " error too high", ja + "の誤差が大きすぎます")
        if code == key + "_unmeasurable":
            return text("Could not measure " + en, ja + "を測定できません")
    return code


_AUTO_FIELDS = (
    ("pixels", "On-Screen Object Size (px)", "物体の画面上の大きさ (px)"),
    ("error_px", "Allowed Screen Error (px)", "画面上の許容誤差 (px)"),
    ("attempts", "Maximum Attempts", "試行回数の上限"),
    ("keep_bounds", "Preserve Size and Center", "寸法と中心を保つ"),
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
    pixels: IntProperty(default=360, min=16, max=1024)
    error_px: FloatProperty(default=1.0, min=0.001, max=32.0, soft_max=4.0, precision=3)
    keep_bounds: BoolProperty(default=False)
    fit_mm: FloatProperty(default=1.0, min=0.001, soft_max=10, precision=3)
    attempts: IntProperty(default=7, min=1, max=16)
    compare_maps: BoolProperty(default=False, options={'SKIP_SAVE'})
    base_color: StringProperty(options={'SKIP_SAVE'})
    roughness: StringProperty(options={'SKIP_SAVE'})
    metallic: StringProperty(options={'SKIP_SAVE'})
    ao: StringProperty(options={'SKIP_SAVE'})
    map_error: FloatProperty(default=0.04, min=0, max=1, precision=3)
    uv_px: FloatProperty(default=8, min=0, max=65_536, soft_max=32)
    normal_deg: FloatProperty(default=10, min=0, max=90)
    bake: BoolProperty(default=False, options={'SKIP_SAVE'})
    bake_size: IntProperty(default=256, min=16, max=1024)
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
        if self.mode == 'auto':
            self._draw_auto(_context)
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
        if self.mode == 'auto':
            return self._execute_auto(context)
        return super().execute(context)

    def _draw_auto(self, context):
        layout = self.layout
        draw_fields(layout, self, _AUTO_FIELDS)
        if self.keep_bounds:
            layout.prop(self, "fit_mm", text=text("Tolerance per Axis (mm)", "各軸の許容差 (mm)"), translate=False)
        layout.prop(self, "normal_deg", text=text("Normal Limit (degrees)", "法線の許容角度（度）"), translate=False)
        layout.prop(self, "uv_px", text=text("UV Limit at 1024 px", "UVの許容誤差（1024 px換算）"), translate=False)
        layout.prop(self, "compare_maps", text=text("Check Texture Images", "テクスチャ画像を比較"), translate=False)
        if self.compare_maps:
            box = layout.box()
            for key, en, ja in _MAPS:
                box.prop_search(self, key, bpy.data, "images", text=text(en, ja), translate=False)
            box.prop(self, "map_error", text=text("Maximum Difference", "差の上限"), translate=False)
        layout.prop(self, "bake", text=text("Bake and Check Normals", "法線を焼き付けて検査"), translate=False)
        if self.bake:
            layout.prop(self, "bake_size", text=text("Map Size (px)", "一辺の画素数"), translate=False)
        layout.label(text=text("Example object sizes are 720 px near, 360 px medium, and 120 px far.",
                               "画素の例　近景 720 px、中景 360 px、遠景 120 px。"), translate=False)
        layout.label(text=text("Choose the size the object occupies at the intended distance.",
                               "使う距離で、物体が画面に占める大きさを指定します。"), translate=False)
        layout.label(text=text("A passing copy starts hidden at the source location.",
                               "基準を満たしたコピーは元と同じ位置に非表示で追加します。"), translate=False)
        layout.label(text=text("Keep the source if no candidate passes.",
                               "基準を満たす候補がなければ、元のメッシュだけを残します。"), translate=False)
        if not available("auto_reduce"):
            layout.label(text=text(*_AUTO_UNAVAILABLE), icon='ERROR', translate=False)
        elif context.mode != 'OBJECT':
            layout.label(text=text(*_AUTO_SELECT), icon='ERROR', translate=False)

    def _execute_auto(self, context):
        if not available("auto_reduce"):
            self.report({'ERROR'}, text(*_AUTO_UNAVAILABLE))
            return {'CANCELLED'}
        obj = mesh_object(context) if context.mode == 'OBJECT' else None
        if obj is None:
            self.report({'ERROR'}, text(*_AUTO_SELECT))
            return {'CANCELLED'}
        if obj != getattr(self, "_source", obj) or getattr(self, "_source_mode", 'OBJECT') != 'OBJECT':
            self.report({'ERROR'}, text("The source changed. Reopen Meldor Reduce Mesh.",
                                         "元のメッシュかモードが変わりました。Meldor 減面を開き直してください。"))
            return {'CANCELLED'}
        if not isfinite(self.error_px):
            self.report({'ERROR'}, text("Enter a finite screen error.", "画面上の許容誤差に有限の値を入力してください。"))
            return {'CANCELLED'}
        try:
            maps = {}
            if self.compare_maps:
                for key, en, ja in _MAPS:
                    name = getattr(self, key)
                    if name:
                        image = bpy.data.images.get(name)
                        if image is None:
                            raise ValueError(text("Missing image for " + en, ja + "の画像が見つかりません"))
                        maps[key] = image
                if not maps:
                    raise ValueError(text("Choose at least one image", "比較する画像を選んでください"))
            if (maps or self.bake) and not obj.data.uv_layers.active:
                raise ValueError(text("Unwrap the mesh first", "先にUVを展開してください"))
            result = m.auto_reduce(obj, pixels=self.pixels, error_px=self.error_px,
                                   attempts=self.attempts, context=context, maps=maps,
                                   fit_mm=self.fit_mm if self.keep_bounds else None,
                                   map_error=self.map_error, uv_px=self.uv_px, normal_deg=self.normal_deg,
                                   bake_size=self.bake_size if self.bake else None)
            passed = result["passed"]
            copy = result["object"]
            before, triangles = result["before"], result["triangles"]
            stop, attempts = result["stop"], result["attempts"]
        except (ValueError, RuntimeError, ReferenceError, ArithmeticError, TypeError, KeyError) as exc:
            detail = _localized_error(exc, (
                "", "元のメッシュと画面誤差の設定を確認してください。",
            ), _AUTO_ERRORS)
            reason = text("Automatic reduction failed. ", "自動減面に失敗しました。") + detail
            self.report({'ERROR'}, reason)
            return {'CANCELLED'}

        count = text("Attempts {count}", "試行 {count}回").format(count=attempts)
        reason = _stop_reason(stop) if stop and not passed else None
        fit = (result if passed else result.get("last", {})).get("fit")
        if fit:
            size = max(map(abs, fit["size_delta_mm"]))
            center = max(map(abs, fit["center_delta_mm"]))
            delta = text("Size Δ {size:.4g} mm, center Δ {center:.4g} mm",
                         "寸法差 {size:.4g} mm、中心のずれ {center:.4g} mm").format(size=size, center=center)
            reason = " · ".join(filter(None, (reason, delta)))
        if not passed:
            if copy is not None and copy != obj:
                self.report({'ERROR'}, text("An unsuccessful calculation returned a new mesh.",
                                             "未達の計算から新しいメッシュが返りました。"))
                return {'CANCELLED'}
            summary = text("No candidate met the limits. Kept the original.",
                           "設定した条件を満たす候補がなく、元のメッシュを残しました。")
            original = text("Source triangles {count}", "元の三角形数 {count}").format(count=before)
            candidate = text("Candidate triangles {count}", "候補の三角形数 {count}").format(
                count=triangles,
            ) if triangles is not None else None
            self.report({'WARNING'}, " · ".join(part for part in (summary, original, candidate, count, reason) if part))
            return {'CANCELLED'}

        if copy is None or copy == obj or copy.type != 'MESH':
            self.report({'ERROR'}, text("The calculation returned no new mesh.",
                                         "計算から新しいメッシュが返りませんでした。"))
            return {'CANCELLED'}
        summary = text("Created hidden copy {name}", "非表示のコピー「{name}」を作成しました。").format(name=copy.name)
        comparison = text("Triangles {before} → {after}", "三角形数 {before} → {after}").format(
            before=before, after=triangles,
        )
        self.report({'INFO'}, " · ".join(part for part in (summary, comparison, count, reason) if part))
        return {'FINISHED'}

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
