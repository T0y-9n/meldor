# SPDX-License-Identifier: GPL-3.0-or-later
"""Mesh generation controls for the active mesh."""

from math import pi

import bpy
from bpy.props import BoolProperty, BoolVectorProperty, FloatProperty, FloatVectorProperty, IntProperty, StringProperty

import meldor as m

from .meldor_mesh_ui import MeshAction, _select_result, available, draw_fields, mesh_object, text


_CONTEXT = "Meldor Generate Mesh"
_LIMIT = 1_000_000.0
_FIELDS = {
    "axes": ("Mirror Axes", "鏡映軸", "Reflect along the enabled local axes", "有効なローカル軸に沿って鏡映します。"),
    "frame_reference": ("Mirror Frame", "鏡映の基準", "Use this object's transform as the mirror frame. Leave blank for local axes",
                        "指定物体の変換を鏡映の基準にします。空欄では元のメッシュのローカル軸を使います。"),
    "merge": ("Merge Seams", "継ぎ目を結合", "Weld vertices within the merge distance", "結合距離内の頂点を結合します。"),
    "merge_distance": ("Merge Distance", "結合距離", "Maximum distance for welding vertices", "頂点を結合する距離の上限です。"),
    "bisect": ("Bisect Axes", "切断軸", "Cut the mesh before reflecting along the corresponding enabled axes",
               "対応する鏡映軸が有効なとき、その軸で鏡映する前にメッシュを切断します。"),
    "bisect_flip": ("Reverse Cut Side", "切断で残す側を反転", "Keep the other side of the cut on the enabled axes",
                    "有効な切断軸ごとに、反対側を残します。"),
    "bisect_distance": ("Cut Tolerance", "切断の許容差", "Distance tolerance at the cutting plane", "切断面の近傍を判定する距離です。"),
    "mirror_u": ("Mirror U", "Uを反転", "Reflect U on the mirrored copy", "写しのU座標を反転します。"),
    "mirror_v": ("Mirror V", "Vを反転", "Reflect V on the mirrored copy", "写しのV座標を反転します。"),
    "uv_offset": ("UV Offset", "UVのずらし", "Offset reflected components for Mirror, or offset UVs per copy for Array",
                  "鏡映では反転した成分を、配列では写しごとのUVをずらします。"),
    "uv_offset_copy": ("Copy UV Offset", "写しのUVのずらし", "Offset both UV components on the mirrored copy",
                       "鏡映した写しのUとVをずらします。"),
    "count": ("Count", "個数", "Total number of meshes, including the first", "最初の1個を含む総数です。"),
    "fit_length": ("Fit Length", "長さに合わせる", "A positive length sets the count from the step distance. Zero uses Count",
                   "正の値では1歩の距離から個数を求めます。0では指定した個数を使います。"),
    "use_relative": ("Relative Offset", "相対移動", "Use the source bounds to scale the step", "元の箱の寸法に合わせて移動量を決めます。"),
    "relative": ("Relative Step XYZ", "相対移動量 XYZ", "Step as a fraction of the source bounds in each axis",
                 "軸ごとの箱の寸法に対する移動量の割合です。"),
    "use_constant": ("Constant Offset", "定量移動", "Add a fixed translation to each step", "1歩ごとに一定の移動量を加えます。"),
    "constant": ("Constant Step XYZ", "定量移動量 XYZ", "Fixed translation in source mesh coordinates",
                 "元のメッシュのローカル座標で指定する移動量です。"),
    "step_reference": ("Step Transform", "1歩の変換", "Use this object's transform relative to the source on each step",
                       "元の物体から見た指定物体の変換を1歩ごとに適用します。"),
    "merge_first_last": ("Merge First and Last", "最初と最後を結合", "Also weld the closing seam when merging is enabled",
                         "継ぎ目の結合が有効なとき、列の始端と終端も結合します。"),
    "thickness": ("Thickness", "厚み", "Signed shell thickness in source mesh coordinates",
                  "元のメッシュのローカル座標で指定する、正負を持つ厚みです。"),
    "offset": ("Shell Offset", "殻の位置", "Shift the shell from the inner side at −1 to the outer side at 1",
               "−1で内側、1で外側に殻を寄せます。"),
    "even": ("Even Thickness", "均一な厚み", "Compensate for bends to keep the shell thickness more even",
             "曲がった箇所を補正して、厚みを均一に近づけます。"),
    "rim": ("Fill Rim", "縁を埋める", "Connect the shell surfaces along boundary edges", "境界辺に沿って殻の表裏をつなぎます。"),
    "flip": ("Flip Output Faces", "出力面を反転", "Reverse the orientation of the generated faces",
             "生成する面の向きを反転します。"),
    "by_angle": ("Split by Angle", "角度で分離", "Use the angle between faces to find edges to split", "面の間の角度で分離する辺を決めます。"),
    "angle": ("Split Angle", "分離する角度", "Angle threshold for edge splitting", "辺を分離する角度のしきい値です。"),
    "by_sharp": ("Split Marked Sharp Edges", "シャープ指定の辺を分離", "Also split edges marked sharp", "シャープを指定した辺で分離します。"),
    "width": ("Bar Thickness", "枠の太さ", "Width in local units, or a factor when Relative is on",
              "通常は元メッシュのローカル単位です。辺の長さに比例させる場合は倍率になります。"),
    "frame_offset": ("Offset", "枠の位置", "Place the bars inside at −1, around the middle at 0, or outside at 1",
                     "−1で内側、0で中央、1で外側に枠を寄せます。"),
    "uniform": ("Even Thickness", "太さをそろえる", "Compensate for the angles of face corners",
                "面の角度に応じて枠の太さを補正します。"),
    "relative": ("Relative", "辺の長さに比例", "Multiply thickness by the mean edge length at each vertex",
                 "頂点ごとに、つながっている辺の平均長を太さに掛けます。"),
    "boundary": ("Boundary", "外周を閉じる", "Add the outside half of bars along open borders",
                 "開いた境界の外側にも枠を作ります。"),
    "replace": ("Replace Faces", "元の面を除く", "Keep just the frame in the copy", "複製に枠だけを残します。"),
    "crease": ("Crease Edges", "折り目を付ける", "Mark the corners of each bar for subdivision",
               "細分割しても枠の角が残るように折り目を付けます。"),
    "crease_weight": ("Crease Weight", "折り目の強さ", "Strength of the new creases", "新しい折り目の強さです。"),
    "material_offset": ("Material Offset", "材質番号のずれ", "Advance the material slot on the bars",
                        "枠の材質を元の面より何個先のスロットから選ぶか指定します。"),
    "vertex_group": ("Vertex Group", "頂点グループ", "Use weights to vary thickness", "重みに合わせて太さを変えます。"),
    "invert": ("Invert", "重みを反転", "Reverse the vertex group weights", "頂点グループの重みを反転して使います。"),
    "weight_floor": ("Minimum Factor", "最小の倍率", "Thickness factor where the weight is zero",
                     "重みが0の所に使う太さの倍率です。"),
    "fit_thickness": ("Reduce Thickness if Needed", "交差したら枠を細くする",
                      "Use a narrower width only if a new check succeeds. See the report for the width used",
                      "細くした候補を再検査し、通った場合に限り採用します。適用した太さは結果に表示します。"),
    "frame_uv": ("Create Frame UV", "枠用のUVを作る",
                 "Unwrap the copy onto a new render UV map and keep the original maps",
                 "複製に新しいUVを展開し、レンダーに使います。元のUVも残します。"),
    "radius": ("Radius", "半径", "Use the same radius for both axes at each point",
               "全ての頂点で2方向に同じ半径を使います。"),
    "smooth_shade": ("Smooth Shading", "滑らかに表示", "Smooth the faces of the new surface",
                     "新しく作る面を滑らかに表示します。"),
    "beside": ("Place Beside Source", "元の形の横に置く",
               "Move the copy along world X to compare it with the source",
               "元の形と並べて比べられるように、複製をワールドX方向にずらします。"),
    "fit_radius": ("Fit Radius at Bend", "半径を局所調整",
                   "Try smaller radii at the sharpest fold and its nearer neighbor. Recheck the whole surface",
                   "折れ込みの大きい点と近い方の隣の点で半径を小さくし、表面全体を再検査します。"),
    "seam_tolerance": ("Seam Tolerance", "継ぎ目の許容差",
                       "Maximum distance between offsets at a shared vertex",
                       "一つの頂点を共有する面ごとに求めた変位の差を、この距離まで許容します。"),
    "detail_tolerance": ("Edge Tolerance", "辺の許容差",
                         "Compare five samples with the straight line between the displaced ends",
                         "変位した両端を結ぶ直線と、辺の途中で測った5点との距離を調べます。"),
    "max_levels": ("Subdivision Limit", "細分割の上限",
                   "Add levels if edges are too coarse. Zero keeps the original topology",
                   "辺のずれが許容差を超えると細分割します。0にすると元の面構成を保ちます。"),
    "uv_map": ("UV Map", "UVマップ", "Use the render UV map when empty",
               "空欄ではレンダー用のUVマップを使います。"),
    "adjust": ("Reduce Strength if Needed", "反転時に強さを調整",
               "Try lower strengths for flipped or collapsed faces and verify the new shape",
               "面が反転したりつぶれたりしたときに、変位を弱めて形を再検査します。"),
    "allow_issues": ("Allow Unverified Surface", "問題が残っても作成",
                     "Create a copy even if folds, intersections or incomplete checks remain",
                     "折れ込みや交差、未検査の項目が残っていても確認用に複製を作ります。"),
}
_FAILED = ("Mesh generation failed. Check the source and settings.", "メッシュを生成できませんでした。元の形状と設定を確認してください。")
_REPORT_FIELDS = (
    ("merged", "Welded vertices {n:,}", "結合頂点 {n:,}"),
    ("removed_faces", "Removed faces {n:,}", "削除面 {n:,}"),
    ("cut_faces", "Cut faces {n:,}", "切断面 {n:,}"),
    ("boundary_edges", "Boundary edges {n:,}", "境界辺 {n:,}"),
    ("nonmanifold_edges", "Non-manifold edges {n:,}", "非多様体辺 {n:,}"),
    ("near_misses", "Nearby unwelded candidates {n:,}", "近くの未結合候補 {n:,}"),
    ("inverted_faces", "Inverted faces {n:,}", "折り返し面 {n:,}"),
)


def _field(key, prop, **options):
    en, _ja, hint, _hint_ja = _FIELDS[key]
    return prop(name=en, description=hint, translation_context=_CONTEXT, **options)


def _distance(key, default, *, signed=False):
    return _field(key, FloatProperty, default=default, min=-_LIMIT if signed else 0.0,
                  max=_LIMIT, precision=6, subtype='DISTANCE')


def _vector(key, default, subtype='NONE'):
    return _field(key, FloatVectorProperty, default=default, size=len(default),
                  min=-_LIMIT, max=_LIMIT, precision=6, subtype=subtype)


def _axes(key, default=(False, False, False)):
    return _field(key, BoolVectorProperty, default=default, size=3, subtype='XYZ')


def _reference_matrix(context, source, name):
    if not name:
        return None
    reference = context.scene.objects.get(name)
    if reference is None:
        raise ValueError(text("Choose a reference object in this scene.", "現在のシーンにある基準物体を指定してください。"))
    try:
        matrix = source.matrix_world.inverted() @ reference.matrix_world
    except ValueError:
        raise ValueError(text("The source transform must be invertible.", "元の物体の変換は逆変換できる必要があります。")) from None
    return tuple(tuple(row) for row in matrix)


def _report_result(action, obj, report):
    notes = [text("Created {name}", "「{name}」を作成しました").format(name=obj.name)]
    if "closed" in report:
        notes.append(text("Closed by edge count", "辺の使用回数による閉鎖判定あり") if report["closed"]
                     else text("Open by edge count", "辺の使用回数による閉鎖判定なし"))
    notes.extend(text(en, ja).format(n=report[key]) for key, en, ja in _REPORT_FIELDS if report.get(key))
    warning = any(report.get(key) for key in ("nonmanifold_edges", "near_misses", "inverted_faces"))
    if "displacement_check" in report:
        from meldor.displacement_object import _diagnosis
        warning = report["displacement_check"]["status"] != "checked"
        notes.append(text("Moved {n:,} vertices", "移動した頂点 {n:,}個").format(n=report["changed"]))
        if report["levels"]:
            notes.append(text("Subdivision level {n}", "細分割 {n}段").format(n=report["levels"]))
        if report["factor"] < 1.0:
            notes.append(text("Strength {x:.2%}", "適用した強さ {x:.2%}").format(x=report["factor"]))
        diagnosis = _diagnosis(report)
        if diagnosis:
            notes.append(diagnosis)
    if "skin_check" in report:
        from meldor.skin_object import _warning
        check = report["skin_check"]
        notes.append(text("{n:,} quads", "四角面 {n:,}枚").format(n=report["faces"]))
        if report["applied_radii"]:
            changed = ", ".join(str(row["vertex"]) for row in report["applied_radii"])
            notes.append(text("Adjusted radii at vertices ", "半径を調整した頂点 ") + changed)
        warning = check["status"] != "checked"
        if warning:
            notes.append(_warning(check))
    if "frame_check" in report:
        check = report["frame_check"]
        warning = check["status"] != "checked"
        notes.append(text("Thickness {w:.6g}", "太さ {w:.6g}").format(w=report["applied_thickness"]))
        if check["overlapping_edges"] or check["pinched"]:
            notes.append(text("Bars meet or cross", "枠同士が接触または交差しています"))
        if check["intersection"]["pairs"]:
            notes.append(text("Intersecting triangles {n:,} pairs", "三角形の交差 {n:,}組").format(
                n=check["intersection"]["pairs"]))
        if check["intersection"]["status"] != "checked":
            notes.append(text("Triangle intersections unchecked", "三角形の交差は未確認です"))
        if check["collapsed"]:
            notes.append(text("Collapsed triangles {n:,}", "つぶれた三角形 {n:,}枚").format(n=check["collapsed"]))
        if check["spikes"]:
            notes.append(text("Sharp tips {n:,}", "角の突出 {n:,}か所").format(n=check["spikes"]))
        if warning and report["recommended_thickness"] is not None:
            notes.append(text("Try {w:.6g}", "再検査済みの太さ {w:.6g}").format(w=report["recommended_thickness"]))
        if report.get("frame_uv"):
            notes.append(text("Render UV {name}", "レンダー用UV {name}").format(name=report["frame_uv"]["name"]))
        elif report.get("inherited_uv_collapsed"):
            warning = True
            notes.append(text("UVs collapse on {n:,} triangles. Try Create Frame UV.",
                              "UVが{n:,}枚の三角形でつぶれます。「枠用のUVを作る」を試してください。").format(
                                  n=report["inherited_uv_collapsed"]))
    action.report({'WARNING'} if warning else {'INFO'}, " · ".join(notes))


class _GenerateAction(MeshAction):
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def register(cls):
        translations = {("Operator", cls.bl_label): cls.caption[1]}
        for key in cls.__annotations__:
            en, ja, hint, hint_ja = _FIELDS[key]
            translations[(_CONTEXT, en)] = ja
            translations[(_CONTEXT, hint)] = hint_ja
        bpy.app.translations.register(f"{cls.__module__}.{cls.__name__}", {"ja_JP": translations})

    @classmethod
    def unregister(cls):
        bpy.app.translations.unregister(f"{cls.__module__}.{cls.__name__}")

    def draw(self, context):
        self.layout.use_property_split = True
        self.layout.use_property_decorate = False
        self._draw_settings(context)

    def _draw(self, *keys):
        draw_fields(self.layout, self, ((key, *_FIELDS[key][:2]) for key in keys))

    def _draw_reference(self, context, key):
        self.layout.prop_search(self, key, context.scene, "objects",
                                text=text(*_FIELDS[key][:2]), translate=False)

    def _options(self, *keys):
        return {key: getattr(self, key) for key in keys}

    def execute(self, context):
        if not available(self.function):
            self.report({'ERROR'}, text("This mesh tool is unavailable in this build.",
                                        "このビルドではこのメッシュ操作を利用できません。"))
            return {'CANCELLED'}
        source = mesh_object(context)
        if source is None:
            self.report({'ERROR'}, text("Select a mesh to process.", "処理するメッシュを選択してください。"))
            return {'CANCELLED'}
        mode = context.mode
        if getattr(self, "_source", source) != source or getattr(self, "_source_mode", mode) != mode:
            self.report({'ERROR'}, text("The source mesh or mode changed. Reopen the tool.",
                                        "元のメッシュかモードが変わりました。操作を開き直してください。"))
            return {'CANCELLED'}

        try:
            obj, result = getattr(m, self.function)(source, **self._shape_options(context, source))
            if obj is None or obj == source or obj.type != 'MESH' or result.get("status") != "done":
                raise RuntimeError
        except ValueError as exc:
            detail = text(getattr(exc, "reason_en", ""), getattr(exc, "reason_ja", ""))
            self.report({'ERROR'}, detail or str(exc) or text(*_FAILED))
            return {'CANCELLED'}
        except (RuntimeError, TypeError, ReferenceError, AttributeError) as exc:
            detail = text(getattr(exc, "reason_en", ""), getattr(exc, "reason_ja", ""))
            self.report({'ERROR'}, detail or text(*_FAILED))
            return {'CANCELLED'}

        _report_result(self, obj, result.get("report") or {})
        if mode == 'OBJECT' and context.mode == 'OBJECT':
            try:
                _select_result(context, obj)
            except (ValueError, RuntimeError, ReferenceError):
                self.report({'WARNING'}, text("The result was created but could not be selected.",
                                              "結果は作成されましたが、選択できませんでした。"))
        return {'FINISHED'}


class OBJECT_OT_meldor_mirror(_GenerateAction, bpy.types.Operator):
    bl_idname = "object.meldor_mirror"
    caption = ("Meldor Mirror", "Meldor 鏡映")
    bl_label = caption[0]
    hint = ("Create a mirrored copy of the active mesh.", "選択中のメッシュから鏡映したコピーを作成します。")
    function = "mirror_object"

    axes: _axes("axes", (True, False, False))
    frame_reference: _field("frame_reference", StringProperty, options={'SKIP_SAVE'})
    merge: _field("merge", BoolProperty, default=True)
    merge_distance: _distance("merge_distance", 0.001)
    bisect: _axes("bisect")
    bisect_flip: _axes("bisect_flip")
    bisect_distance: _distance("bisect_distance", 0.001)
    mirror_u: _field("mirror_u", BoolProperty, default=False)
    mirror_v: _field("mirror_v", BoolProperty, default=False)
    uv_offset: _vector("uv_offset", (0.0, 0.0))
    uv_offset_copy: _vector("uv_offset_copy", (0.0, 0.0))

    def _draw_settings(self, context):
        self._draw("axes")
        self._draw_reference(context, "frame_reference")
        self._draw("bisect")
        if any(a and b for a, b in zip(self.axes, self.bisect)):
            self._draw("bisect_flip", "bisect_distance")
        self._draw("merge")
        if self.merge:
            self._draw("merge_distance")
        self._draw("mirror_u", "mirror_v")
        if self.mirror_u or self.mirror_v:
            self._draw("uv_offset")
        self._draw("uv_offset_copy")

    def _shape_options(self, context, source):
        return dict(
            frame=_reference_matrix(context, source, self.frame_reference),
            **{key: tuple(getattr(self, key)) for key in ("axes", "bisect", "bisect_flip", "uv_offset", "uv_offset_copy")},
            **self._options("merge", "merge_distance", "bisect_distance", "mirror_u", "mirror_v"),
        )


class OBJECT_OT_meldor_array(_GenerateAction, bpy.types.Operator):
    bl_idname = "object.meldor_array"
    caption = ("Meldor Array", "Meldor 配列")
    bl_label = caption[0]
    hint = ("Create a new mesh by repeating the active mesh.", "選択中のメッシュを繰り返した新しいメッシュを作成します。")
    function = "array_object"

    count: _field("count", IntProperty, default=2, min=1, max=1024)
    fit_length: _distance("fit_length", 0.0)
    use_relative: _field("use_relative", BoolProperty, default=True)
    relative: _vector("relative", (1.0, 0.0, 0.0), 'XYZ')
    use_constant: _field("use_constant", BoolProperty, default=False)
    constant: _vector("constant", (0.0, 0.0, 0.0), 'TRANSLATION')
    step_reference: _field("step_reference", StringProperty, options={'SKIP_SAVE'})
    merge: _field("merge", BoolProperty, default=False)
    merge_distance: _distance("merge_distance", 0.01)
    merge_first_last: _field("merge_first_last", BoolProperty, default=False)
    uv_offset: _vector("uv_offset", (0.0, 0.0))

    def _draw_settings(self, context):
        self._draw("fit_length")
        if self.fit_length == 0:
            self._draw("count")
        self._draw("use_relative")
        if self.use_relative:
            self._draw("relative")
        self._draw("use_constant")
        if self.use_constant:
            self._draw("constant")
        self._draw_reference(context, "step_reference")
        self._draw("merge")
        if self.merge:
            self._draw("merge_distance", "merge_first_last")
        self._draw("uv_offset")

    def _shape_options(self, context, source):
        return dict(
            object=_reference_matrix(context, source, self.step_reference),
            **{key: tuple(getattr(self, key)) for key in ("relative", "constant", "uv_offset")},
            **self._options("count", "fit_length", "use_relative", "use_constant", "merge", "merge_distance",
                            "merge_first_last"),
        )


class OBJECT_OT_meldor_solidify(_GenerateAction, bpy.types.Operator):
    bl_idname = "object.meldor_solidify"
    caption = ("Meldor Solidify", "Meldor 厚み付け")
    bl_label = caption[0]
    hint = ("Create a new shell with thickness from the active mesh.", "選択中のメッシュから厚みのある殻を作成します。")
    function = "solidify_object"

    thickness: _distance("thickness", 0.01, signed=True)
    offset: _field("offset", FloatProperty, default=-1.0, min=-1.0, max=1.0)
    even: _field("even", BoolProperty, default=False)
    rim: _field("rim", BoolProperty, default=True)
    flip: _field("flip", BoolProperty, default=False)

    def _draw_settings(self, _context):
        self._draw("thickness", "offset", "even", "rim", "flip")

    def _shape_options(self, _context, _source):
        return self._options("thickness", "offset", "even", "rim", "flip")


class OBJECT_OT_meldor_wireframe(_GenerateAction, bpy.types.Operator):
    bl_idname = "object.meldor_wireframe"
    caption = ("Meldor Wireframe", "Meldor ワイヤーフレーム")
    bl_label = caption[0]
    hint = ("Build bars along the edges on a copy and check their thickness.",
            "複製の辺に沿って枠を作り、太すぎて交差する箇所を調べます。")
    function = "wireframe_object"

    width: _field("width", FloatProperty, default=0.02, min=0.0000001, max=_LIMIT, precision=6)
    frame_offset: _field("frame_offset", FloatProperty, default=0.0, min=-1.0, max=1.0)
    uniform: _field("uniform", BoolProperty, default=True)
    relative: _field("relative", BoolProperty, default=False)
    boundary: _field("boundary", BoolProperty, default=False)
    replace: _field("replace", BoolProperty, default=True)
    crease: _field("crease", BoolProperty, default=False)
    crease_weight: _field("crease_weight", FloatProperty, default=1.0, min=0.0, max=1.0)
    material_offset: _field("material_offset", IntProperty, default=0, min=0, max=32767)
    vertex_group: _field("vertex_group", StringProperty, default="")
    invert: _field("invert", BoolProperty, default=False)
    weight_floor: _field("weight_floor", FloatProperty, default=0.0, min=0.0, max=1.0)
    fit_thickness: _field("fit_thickness", BoolProperty, default=False)
    frame_uv: _field("frame_uv", BoolProperty, default=False)

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and super().poll(context)

    def _draw_settings(self, context):
        self._draw("width", "frame_offset", "uniform", "relative", "boundary", "replace", "crease")
        if self.crease:
            self._draw("crease_weight")
        if len(context.active_object.material_slots) > 1:
            self._draw("material_offset")
        if context.active_object.vertex_groups:
            self.layout.prop_search(self, "vertex_group", context.active_object, "vertex_groups",
                                    text=text(*_FIELDS["vertex_group"][:2]), translate=False)
            if self.vertex_group:
                self._draw("invert", "weight_floor")
        self._draw("fit_thickness", "frame_uv")

    def _shape_options(self, _context, _source):
        values = self._options("relative", "boundary", "replace", "crease", "crease_weight",
                               "material_offset", "vertex_group", "invert", "weight_floor",
                               "fit_thickness", "frame_uv")
        return dict(values, thickness=self.width, offset=self.frame_offset, even=self.uniform)


class OBJECT_OT_meldor_skin(_GenerateAction, bpy.types.Operator):
    bl_idname = "object.meldor_skin"
    caption = ("Meldor Skin from Edges", "Meldor 辺から肉付け")
    bl_label = caption[0]
    hint = ("Build a quad surface around open chains and isolated points. Keep the source.",
            "開いた辺の列と孤立した点から、元を残して四角面の立体を作ります。")
    function = "skin_object"

    radius: _field("radius", FloatProperty, default=0.25, min=0.0000001, max=_LIMIT,
                   precision=6, subtype='DISTANCE')
    smooth_shade: _field("smooth_shade", BoolProperty, default=False)
    beside: _field("beside", BoolProperty, default=False, options={'SKIP_SAVE'})
    fit_radius: _field("fit_radius", BoolProperty, default=False, options={'SKIP_SAVE'})
    allow_issues: _field("allow_issues", BoolProperty, default=False, options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return (context.mode == 'OBJECT' and super().poll(context)
                and bool(context.active_object.data.vertices) and not context.active_object.data.polygons)

    def invoke(self, context, event):
        self._input_mesh = context.active_object.data
        if not self.properties.is_property_set("beside"):
            self.beside = any(mod.type == 'SKIN' and mod.show_viewport
                              for mod in context.active_object.modifiers)
        return super().invoke(context, event)

    def _draw_settings(self, context):
        obj = context.active_object
        if obj and obj.modifiers and obj.modifiers[0].type == 'SKIN':
            self.layout.label(text=text("Using Skin radii, roots and shading",
                                        "スキンの半径、ルート、表示設定を使います"), translate=False)
        else:
            self._draw("radius", "smooth_shade")
        self._draw("beside", "fit_radius", "allow_issues")

    def _shape_options(self, _context, source):
        if getattr(self, "_input_mesh", source.data) != source.data:
            raise ValueError(text("The mesh changed. Reopen the tool.", "元のメッシュが変わりました。開き直してください。"))
        options = self._options("beside", "fit_radius", "allow_issues")
        if not source.modifiers:
            options.update(self._options("radius", "smooth_shade"))
        return options


class OBJECT_OT_meldor_displace(_GenerateAction, bpy.types.Operator):
    bl_idname = "object.meldor_displace"
    caption = ("Meldor Displace a Copy", "Meldor 複製に変位を適用")
    bl_label = caption[0]
    hint = ("Inspect a Displace modifier or material displacement and create an editable copy.",
            "ディスプレイスまたは材質の変位を検査し、編集できる複製を作ります。")
    function = "displace_object"

    seam_tolerance: _distance("seam_tolerance", 0.0001)
    detail_tolerance: _distance("detail_tolerance", 0.001)
    max_levels: _field("max_levels", IntProperty, default=0, min=0, max=6, options={'SKIP_SAVE'})
    uv_map: _field("uv_map", StringProperty, options={'SKIP_SAVE'})
    beside: _field("beside", BoolProperty, default=True, options={'SKIP_SAVE'})
    adjust: _field("adjust", BoolProperty, default=False, options={'SKIP_SAVE'})
    allow_issues: _field("allow_issues", BoolProperty, default=False, options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        if context.mode != 'OBJECT' or not super().poll(context):
            return False
        obj = context.active_object
        if not obj.data.polygons:
            return False
        if obj.modifiers:
            return len(obj.modifiers) == 1 and obj.modifiers[0].type == 'DISPLACE'
        return bool(obj.material_slots)

    def invoke(self, context, event):
        obj = context.active_object
        self._input_mesh = obj.data
        self._modifier = obj.modifiers[0] if obj.modifiers else None
        return super().invoke(context, event)

    def _draw_settings(self, context):
        obj = context.active_object
        if obj.modifiers:
            self.layout.label(text=text("Using the Displace modifier", "ディスプレイスの設定を使います"),
                              translate=False)
            if not obj.modifiers[0].show_viewport:
                self.layout.label(text=text("Viewport display is off. The copy will still use this modifier.",
                                            "非表示のモディファイアーも複製に適用します。"),
                                  icon='INFO', translate=False)
        else:
            self.layout.label(text=text("Using material displacement", "材質出力の変位を使います"), translate=False)
            if obj.data.uv_layers:
                self.layout.prop_search(self, "uv_map", obj.data, "uv_layers",
                                        text=text(*_FIELDS["uv_map"][:2]), translate=False)
            self._draw("max_levels")
        self._draw("detail_tolerance", "seam_tolerance", "adjust", "beside", "allow_issues")

    def _shape_options(self, _context, source):
        mod = source.modifiers[0] if source.modifiers else None
        if (getattr(self, "_input_mesh", source.data) != source.data
                or getattr(self, "_modifier", mod) != mod):
            raise ValueError(text("Displacement source changed. Reopen the tool.",
                                  "変位元が変わりました。操作を開き直してください。"))
        options = self._options("detail_tolerance", "seam_tolerance", "adjust", "beside", "allow_issues")
        if not mod:
            options.update(max_levels=self.max_levels, uv_map=self.uv_map or None)
        return options


class OBJECT_OT_meldor_split_edges(_GenerateAction, bpy.types.Operator):
    bl_idname = "object.meldor_split_edges"
    caption = ("Meldor Split Edges", "Meldor 辺の分離")
    bl_label = caption[0]
    hint = ("Create a mesh with edges split by angle or sharp marks.",
            "角度またはシャープ指定に沿って辺を分離したメッシュを作成します。")
    function = "split_edges_object"

    by_angle: _field("by_angle", BoolProperty, default=True)
    angle: _field("angle", FloatProperty, default=pi / 6, min=0.0, max=pi, subtype='ANGLE')
    by_sharp: _field("by_sharp", BoolProperty, default=True)

    def _draw_settings(self, _context):
        self._draw("by_angle")
        if self.by_angle:
            self._draw("angle")
        self._draw("by_sharp")

    def _shape_options(self, _context, _source):
        return self._options("by_angle", "angle", "by_sharp")


classes = (
    OBJECT_OT_meldor_mirror, OBJECT_OT_meldor_array, OBJECT_OT_meldor_solidify,
    OBJECT_OT_meldor_wireframe, OBJECT_OT_meldor_skin, OBJECT_OT_meldor_displace, OBJECT_OT_meldor_split_edges,
)
# Append these entries to meldor_mesh_ui._OPERATORS from the composition module.
_OPERATORS = tuple((cls.__name__, cls.function) for cls in classes)
