# SPDX-License-Identifier: GPL-3.0-or-later
"""Expose voxel remeshing in the mesh tools menu and operator search."""

from math import isfinite, radians

import bpy
from bpy.props import BoolProperty, FloatProperty, IntProperty

import meldor as m

from .meldor_mesh_ui import _localized_error, _select_result, available, draw_fields, mesh_object, text


_CONTEXT = "Meldor Remesh"
_TITLE = ("Meldor Remesh", "Meldor リメッシュ")
_DESCRIPTION = (
    "Rebuild the active closed mesh as an editable quad copy",
    "選択中の閉じたメッシュを四角形で組み直し、編集可能なコピーを作成します",
)
_SELECT = ("Select a mesh in Object Mode.", "オブジェクトモードでメッシュを選択してください。")
_UNAVAILABLE = ("Remeshing is unavailable in this build.", "このビルドではリメッシュを利用できません。")
_INPUT = (
    "Use a closed manifold mesh with consistently oriented faces.",
    "面の向きが揃った閉じた多様体メッシュを使ってください。",
)
_MATERIALS = ("Check material assignments along the rebuilt boundaries.", "組み直した境界の材質割り当てを確認してください。")
_UV = ("UVs are not carried over. Unwrap the result again.", "UVは引き継がれません。結果のUVを展開し直してください。")
_LIMIT = ("Try a larger voxel to fit the grid budget.", "格子の上限に収まるようにボクセル幅を大きくしてください。")
_RETRY = ("Select the source mesh before running Remesh again.", "やり直すときは元のメッシュを選んで実行してください。")
_INVALID = {
    1: ("Check the remesh settings.", "リメッシュの設定を確認してください。"),
    2: ("Check mesh size and face counts. A face can have up to 128 corners.",
        "メッシュの大きさと面数を確認してください。1面の頂点数は128までです。"),
    3: ("A vertex is non-finite or outside the coordinate range.", "有限でない、または座標範囲外の頂点があります。"),
    4: ("A face has invalid or repeated vertices.", "無効な頂点や重複した頂点を含む面があります。"),
    5: _INPUT,
    6: ("The grid exceeds the point or memory limit.", "格子が点数またはメモリの上限を超えています。"),
    7: ("Shape could not be preserved within the limits.", "指定の上限内で形状を保てませんでした。"),
    8: ("The result failed the closed mesh check.", "結果が閉じたメッシュの検査に通りませんでした。"),
}
_WARNINGS = {
    0: ("Nearby parts merged. Try Separate Parts.", "近接部品が融合しました。「部品ごとに処理」を試してください。"),
    1: ("A finer voxel was used to preserve the shape.", "形状を保つため、ボクセル幅を小さくしました。"),
    2: ("Some vertices stayed off the source to avoid flipped quads.", "四角形の反転を防ぐため、一部の頂点を元の面へ投影しませんでした。"),
}
_FIELDS = {
    "voxel": ("Voxel Size (m)", "ボクセル幅 (m)"),
    "keep_shape": ("Preserve Shape", "形状を保持"),
    "volume_percent": ("Volume Change Limit (%)", "体積変化の上限 (%)"),
    "max_refine": ("Refinement Limit", "格子を細かくする回数上限"),
    "separate_parts": ("Separate Parts", "部品ごとに処理"),
    "project": ("Project onto Source", "元の表面へ投影"),
    "preserve_volume": ("Restore Volume", "体積を補正"),
    "keep_sharp": ("Preserve Sharp Features", "鋭い辺と角を保持"),
    "sharp_angle": ("Sharp Angle", "鋭い辺の角度"),
    "max_points": ("Grid Point Limit", "格子点数の上限"),
    "max_bytes": ("Grid Memory Limit (bytes)", "格子メモリの上限 (バイト)"),
}
_FIELD_HELP = {
    "voxel": ("Starting grid spacing in metres", "最初に使う格子の間隔をメートル単位で指定します。"),
    "keep_shape": ("Refine the grid if the result changes the shape too much",
                   "形状の変化が大きい場合に格子を細かくしてやり直します。"),
    "volume_percent": ("Allowed volume change as a percentage of the source",
                       "元の体積に対して許容する変化の割合を％で指定します。"),
    "max_refine": ("Maximum number of grid refinements",
                   "格子を細かくして再計算する回数の上限です。"),
    "separate_parts": ("Process disconnected parts separately", "つながっていない部品を個別に処理します。"),
    "project": ("Move the resulting vertices onto the source surface",
                "結果の頂点を元の表面へ移動します。"),
    "preserve_volume": ("Adjust the result toward the original volume",
                        "結果の体積が元の体積に近づくよう補正します。"),
    "keep_sharp": ("Try to retain sharp edges and corners",
                   "鋭い辺や角の形をできるだけ保ちます。"),
    "sharp_angle": ("Angle threshold used to detect sharp features",
                    "鋭い形状を判定する角度のしきい値です。"),
    "max_points": ("Maximum number of grid points", "計算に使う格子点数の上限です。"),
    "max_bytes": ("Maximum estimated memory for the grid in bytes",
                  "格子に使う見込みメモリの上限をバイト単位で指定します。"),
}
_GRID_LIMITS = ("Grid Limits", "格子の上限")
_GRID_HELP = ("Show point and memory limits for the grid", "格子点数とメモリの上限を表示します。")
_menu = None


def _field(key, prop, **kwargs):
    return prop(name=_FIELDS[key][0], description=_FIELD_HELP[key][0],
                translation_context=_CONTEXT, **kwargs)


def _draw_fields(layout, operator, *names):
    draw_fields(layout, operator, ((name, *_FIELDS[name]) for name in names))


def _source(context):
    return mesh_object(context) if context.mode == 'OBJECT' else None


def _grid_lines(estimate):
    if not estimate:
        return []
    grid = estimate.get("grid")
    lines = []
    if grid and all(grid):
        axes = " × ".join(f"{axis:,}" for axis in grid)
        lines.append(text("Grid {axes}", "格子 {axes}").format(axes=axes))
    if estimate.get("points") and estimate.get("bytes"):
        lines.append(text("Grid estimate {points:,} points, {bytes:,} bytes",
                          "格子の見積もり {points:,}点、{bytes:,}バイト").format(**estimate))
    return lines


def _popup(context, title, lines, icon):
    if bpy.app.background or context.window is None:
        return

    def draw(menu, _context):
        column = menu.layout.column()
        for line in lines:
            column.label(text=line, translate=False)

    context.window_manager.popup_menu(draw, title=title, icon=icon)


def _refine_advice():
    return text(
        "Try a smaller starting voxel or allow more refinements within the grid limits.",
        "格子の上限内で開始幅を小さくするか、格子を細かくする回数を増やしてください。",
    )


def _input_error(exc):
    invalid = getattr(exc, "invalid", None)
    fallback = ("Check the source mesh and settings.", "元のメッシュと設定を確認してください。")
    if invalid in _INVALID:
        reason = text(*_INVALID[invalid])
    elif invalid is None:
        reason = _localized_error(exc, fallback)
    else:
        reason = text(*fallback)
    lines = [reason]
    bad = getattr(exc, "bad", None)
    if isinstance(bad, int) and 0 <= bad < 2**32 - 1:
        if invalid == 4:
            lines.append(text("Source face index {index}", "元の面の番号 {index}").format(index=bad))
        if invalid in {3, 5}:
            lines.append(text("Source vertex index {index}", "元の頂点の番号 {index}").format(index=bad))
    estimate = getattr(exc, "estimate", None)
    lines.extend(_grid_lines(estimate))
    suggested = getattr(exc, "suggested_voxel", None) or (estimate or {}).get("suggested_voxel")
    if suggested and isfinite(suggested) and suggested > 0:
        lines.append(text("Suggested voxel for the grid limits {size:.6g} m",
                          "格子の上限に収まるボクセル幅の目安 {size:.6g} m").format(size=suggested))
    if invalid == 6:
        lines.append(text(*_LIMIT))
    if invalid == 7:
        lines.append(_refine_advice())
    return reason, lines


def _comparison(before, after, key, caption):
    if key in before and key in after:
        return f"{text(*caption)}  {before[key]:,} → {after[key]:,}"
    return None


def _result_lines(source_name, result_name, report, volume_limit, selection_warning):
    partial = report.get("status") == "partial"
    title = text("Partial Remesh Result", "リメッシュの部分結果") if partial else text("Remesh Result", "リメッシュ結果")
    lines = [text("Source {name}", "元のメッシュ {name}").format(name=source_name),
             text("Editable copy {name}", "編集可能なコピー {name}").format(name=result_name)]
    before, after = report.get("before") or {}, report.get("after") or {}
    for key, caption in (
        ("vertices", ("Vertices", "頂点数")),
        ("faces", ("Faces", "面数")),
        ("parts", ("Parts", "部品数")),
    ):
        line = _comparison(before, after, key, caption)
        if line:
            lines.append(line)
    if "genus_before" in report and "genus_after" in report:
        lines.append(text("Through holes  {genus_before:,} → {genus_after:,}",
                          "貫通穴  {genus_before:,} → {genus_after:,}").format(**report))
    if "voxel_used" in report:
        lines.append(text("Voxel used {value:.6g} m", "使用したボクセル幅 {value:.6g} m").format(value=report["voxel_used"]))
    if "refinements" in report:
        lines.append(text("Refinements {count}", "格子を細かくした回数 {count}").format(count=report["refinements"]))
    if "volume_change" in report:
        lines.append(text("Volume change {value:+.2%}  Limit {limit:.4g}%",
                          "体積変化 {value:+.2%}  上限 {limit:.4g}%").format(
                              value=report["volume_change"], limit=volume_limit,
                          ))
    for key, caption in (
        ("bounds_change", ("Maximum bounds shift", "外寸の最大変位")),
        ("deviation_max", ("Maximum deviation to source", "元の表面への最大距離")),
        ("coverage_max", ("Maximum deviation to result", "結果の表面への最大距離")),
    ):
        if key in report:
            lines.append(f"{text(*caption)}  {report[key]:.6g} m")
    lines.extend(_grid_lines(report.get("estimate")))

    if partial:
        lines.append(text("Shape checks did not pass. Review the copy before use.", "形状保持は未達です。採用前にコピーを確認してください。"))
        lines.append(_refine_advice())
    if report.get("lost_parts"):
        lines.append(text("Lost parts {count:,}", "消失した部品 {count:,}").format(count=len(report["lost_parts"])))
    if report.get("parts_joined"):
        lines.append(text("Merged parts {count:,}", "融合した部品 {count:,}").format(count=report["parts_joined"]))
    for code in report.get("warnings") or ():
        if code in _WARNINGS:
            lines.append(text(*_WARNINGS[code]))
        else:
            lines.append(text("Remesh warning {code}", "リメッシュの警告番号 {code}").format(code=code))
    if selection_warning:
        lines.append(selection_warning)
    lines.extend(report.get("object_warnings", ()))
    lines.extend((text(*_MATERIALS), text(*_RETRY)))
    return title, lines


class OBJECT_OT_meldor_remesh(bpy.types.Operator):
    bl_idname = "object.meldor_remesh"
    bl_label = _TITLE[0]
    bl_description = _DESCRIPTION[0]
    bl_translation_context = "Operator"
    bl_options = {'UNDO'}

    voxel: _field("voxel", FloatProperty, default=0.05, min=0.0, max=1_000_000.0,
                  soft_max=1.0, precision=6)
    keep_shape: _field("keep_shape", BoolProperty, default=True)
    volume_percent: _field("volume_percent", FloatProperty, default=2.0, min=0.0, soft_max=100.0)
    max_refine: _field("max_refine", IntProperty, default=4, min=0, max=16)
    separate_parts: _field("separate_parts", BoolProperty, default=False)
    project: _field("project", BoolProperty, default=True)
    preserve_volume: _field("preserve_volume", BoolProperty, default=True)
    keep_sharp: _field("keep_sharp", BoolProperty, default=True)
    sharp_angle: _field("sharp_angle", FloatProperty, subtype='ANGLE', default=radians(30),
                        min=radians(0.01), max=radians(180))
    max_points: _field("max_points", IntProperty, default=64_000_000, min=1, max=64_000_000)
    max_bytes: _field("max_bytes", IntProperty, default=2_000_000_000, min=1, max=2_000_000_000)
    show_limits: BoolProperty(name=_GRID_LIMITS[0], description=_GRID_HELP[0],
                              translation_context=_CONTEXT, default=False, options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        if not available("remesh_object"):
            cls.poll_message_set(text(*_UNAVAILABLE))
            return False
        if _source(context) is None:
            cls.poll_message_set(text(*_SELECT))
            return False
        return True

    def invoke(self, context, _event):
        self._source = _source(context)
        return context.window_manager.invoke_props_dialog(
            self, width=460, title=text(*_TITLE),
            confirm_text=text("Create Copy", "コピーを作成"), translate=False,
        )

    def check(self, _context):
        return True

    def draw(self, _context):
        layout = self.layout
        layout.label(text=text(*_INPUT), translate=False, icon='INFO')
        layout.label(text=text(*_MATERIALS), translate=False)
        layout.label(text=text(*_UV), translate=False)
        layout.use_property_split = True
        layout.use_property_decorate = False

        _draw_fields(layout, self, "voxel", "project", "preserve_volume", "separate_parts", "keep_sharp")
        if self.keep_sharp:
            _draw_fields(layout, self, "sharp_angle")

        layout.separator()
        _draw_fields(layout, self, "keep_shape", "volume_percent")
        if self.keep_shape:
            _draw_fields(layout, self, "max_refine")
        else:
            layout.label(text=text("A partial result may lose parts or holes.",
                                   "部分結果では部品や貫通穴が消えることがあります。"), translate=False, icon='ERROR')

        layout.separator()
        layout.prop(self, "show_limits", text=text(*_GRID_LIMITS), translate=False)
        if self.show_limits:
            _draw_fields(layout, self, "max_points", "max_bytes")

    def execute(self, context):
        source = _source(context)
        if not available("remesh_object"):
            self.report({'ERROR'}, text(*_UNAVAILABLE))
            return {'CANCELLED'}
        if source is None:
            self.report({'ERROR'}, text(*_SELECT))
            return {'CANCELLED'}
        if getattr(self, "_source", source) != source:
            self.report({'ERROR'}, text("The source changed. Reopen Remesh.",
                                         "元のメッシュが変わりました。リメッシュを開き直してください。"))
            return {'CANCELLED'}
        if not isfinite(self.voxel) or self.voxel <= 0.0:
            self.report({'ERROR'}, text("Enter a positive voxel size in meters.",
                                         "メートル単位で正のボクセル幅を入力してください。"))
            return {'CANCELLED'}

        try:
            result, report = m.remesh_object(
                source, voxel=self.voxel, context=context, project=self.project,
                preserve_volume=self.preserve_volume, keep_shape=self.keep_shape,
                separate_parts=self.separate_parts, keep_sharp=self.keep_sharp,
                sharp_angle=self.sharp_angle, max_points=self.max_points, max_bytes=self.max_bytes,
                max_refine=self.max_refine, max_volume_change=self.volume_percent / 100.0,
            )
        except ValueError as exc:
            reason, lines = _input_error(exc)
            self.report({'ERROR'}, reason)
            _popup(context, text("Remesh Was Not Created", "リメッシュを作成できませんでした"), lines, 'ERROR')
            return {'CANCELLED'}
        except RuntimeError as exc:
            title = text("Remeshing failed during calculation or copy creation.",
                         "リメッシュの計算またはコピーの作成に失敗しました。")
            detail = _localized_error(exc, ("", "元のメッシュと格子の設定を確認してください。"))
            self.report({'ERROR'}, f"{title} {detail}" if detail else title)
            return {'CANCELLED'}

        partial = report.get("status") == "partial"
        warnings = report.get("warnings") or ()
        topology_changed = partial or bool(report.get("parts_joined")) or 0 in warnings
        selection_warning = None
        if not topology_changed:
            try:
                _select_result(context, result)
            except (ValueError, RuntimeError, ReferenceError):
                selection_warning = text("The copy could not be selected in this view.",
                                         "現在のビューではコピーを選択できませんでした。")

        title, lines = _result_lines(source.name, result.name, report, self.volume_percent, selection_warning)
        warned = topology_changed or bool(warnings) or bool(selection_warning)
        message = text("Partial result created. Review the copy before use.",
                       "部分結果を作成しました。採用前にコピーを確認してください。") if partial else title
        summary = _comparison(report.get("before") or {}, report.get("after") or {}, "faces", ("Faces", "面数"))
        if summary:
            message += f"  {summary}"
        self.report({'WARNING'} if warned else {'INFO'}, message)
        _popup(context, title, lines, 'ERROR' if warned else 'INFO')
        return {'FINISHED'}

    @classmethod
    def register(cls):
        global _menu
        bpy.app.translations.register(__name__, {"ja_JP": {
            ("Operator", _TITLE[0]): _TITLE[1],
            ("Operator", _DESCRIPTION[0]): _DESCRIPTION[1],
            ("*", _DESCRIPTION[0]): _DESCRIPTION[1],
            (_CONTEXT, "Remesh"): "リメッシュ",
            **{(_CONTEXT, en): ja for en, ja in _FIELDS.values()},
            **{(_CONTEXT, en): ja for en, ja in _FIELD_HELP.values()},
            (_CONTEXT, _GRID_LIMITS[0]): _GRID_LIMITS[1],
            (_CONTEXT, _GRID_HELP[0]): _GRID_HELP[1],
        }})
        _menu = getattr(bpy.types, "VIEW3D_MT_meldor_mesh_tools", None)
        if _menu is None:
            _menu = bpy.types.VIEW3D_MT_object
        _menu.append(draw_menu)

    @classmethod
    def unregister(cls):
        global _menu
        if _menu is not None:
            _menu.remove(draw_menu)
            _menu = None
        bpy.app.translations.unregister(__name__)


def draw_menu(menu, context):
    if _source(context) is not None and available("remesh_object"):
        menu.layout.operator_context = 'INVOKE_REGION_WIN'
        menu.layout.operator(OBJECT_OT_meldor_remesh.bl_idname, text=text(*_TITLE), translate=False)


class VIEW3D_PT_meldor_remesh(bpy.types.Panel):
    bl_label = "Remesh"
    bl_translation_context = _CONTEXT
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Meldor"

    @classmethod
    def poll(cls, context):
        return _source(context) is not None and available("remesh_object")

    def draw(self, context):
        draw_menu(self, context)


classes = (OBJECT_OT_meldor_remesh, VIEW3D_PT_meldor_remesh)
