# SPDX-License-Identifier: GPL-3.0-or-later
"""Distance-level actions for the 3D View.

Load this startup operator module after the assembly operators and panels.
The startup loader registers the classes in order.
"""

import os
from pathlib import Path
from textwrap import wrap
from zipfile import BadZipFile

import bpy
from bpy.app.handlers import persistent
from bpy.props import EnumProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ExportHelper

import meldor

from .meldor_assembly import _has_selected_assembly
from .meldor_mesh_ui import _localized_error

_ERRORS = (ValueError, RuntimeError, OSError, KeyError, IndexError, TypeError,
           AttributeError, ReferenceError, ArithmeticError, BadZipFile)
_LEVEL_NAMES = {
    0: ("Near", "近距離"), 1: ("Medium", "中距離"), 2: ("Far", "遠距離"),
}
_VIEWS = {
    "front": ("Front", "正面"), "back": ("Back", "背面"),
    "left": ("Left", "左"), "right": ("Right", "右"),
    "top": ("Top", "上"), "bottom": ("Bottom", "下"),
}
_SUFFIX = {'DESIGN': ".pma", 'PROJECT': ".pmz"}
_PREVIEWS = {}

_LOD_CONTEXT = "Assembly LOD"
_RESULT = ("LOD Measurement", "LODの計測結果")
_SHOW_RESULT = ("Show LOD Result", "LODの結果を表示")
_LOD_TEXT = {
    "Near": "近距離",
    "Medium": "中距離",
    "Far": "遠距離",
    "Reference detail": "基準となる近距離版です。",
    "Up to 60% of the near triangles": "三角形数を近距離版の60％以下に抑えます。",
    "Up to 30% of the near triangles": "三角形数を近距離版の30％以下に抑えます。",
    "Design (.pma)": "設計 (.pma)",
    "Project (.pmz)": "プロジェクト (.pmz)",
    "Editable design": "後から編集できる設計を保存します。",
    "Design, editable scene and GLB": "設計、編集可能なシーン、GLBをまとめて保存します。",
    "Budget relative to Near": "近距離版に対する予算",
    "Lower the default budget as a percentage of the near triangle count. Use 0 for the default":
        "近距離版に対する割合を指定すると、既定の三角形数の上限をさらに下げられます。0で既定値を使います。",
    "Triangle Limit": "三角形数の上限",
    "Maximum triangle count. Use 0 for no additional cap":
        "三角形数に絶対上限を設けます。0で追加の上限を設けません。",
}
_REASONS = {
    "The generated design returned a different detail level": "生成した設計の詳細度が指定と一致しません。",
    "Choose detail levels 0, 1 or 2": "近距離・中距離・遠距離のいずれかを選んでください。",
    "Detail levels must be distinct": "異なる距離レベルを選んでください。",
    "Choose a .pma or .pmz destination": "書き出し先には .pma か .pmz を指定してください。",
    "Choose a local assembly in Object Mode": "オブジェクトモードでローカルの組み立てを選んでください。",
    "Choose a positive triangle limit": "三角形数の上限には正の数を指定してください。",
    "Assembly changed since measurement": "計測後に組み立てが変わりました。もう一度計測してください。",
    "Triangle limit exceeded": "三角形数が上限を超えました。",
    "The mesh exceeds its budget or changes the silhouette": "面数の予算を超えるか、輪郭が変わるため書き出せません。",
    "Incomplete file write": "ファイルへの書き込みが途中で止まりました。",
    "The assembly contains hand edits or changed mesh sharing": "手編集または原型の共有状態の変化があります",
    "The assembly contains an externally controlled part": "外部から制御されている部品があります",
    "A protected part would change": "変更から保護されている部品があります",
    "Choose a local assembly": "ローカルの組み立てを選択してください",
    "Select the near revision of a station assembly": "ステーションの近距離版を選択してください",
    "The source revision changed. Prepare the distance levels again.": "元の版が変わりました。LODを計測し直してください。",
    "The generated near design differs from the live assembly revision": "生成した近距離版が現在の組み立てと一致しません",
    "The generated design changed a field other than detail": "詳細度以外の設計値が変わりました",
    "Invalid geometry at detail level": "形状検査に失敗した詳細度",
    "Changed instances": "配置または原型の共有が変わりました",
    "Changed materials": "材質が変わりました",
    "Changed joints": "接合が変わりました",
    "Prototype set changed": "原型の構成が変わりました",
    "A prototype changed material": "原型の材質が変わりました",
    "A prototype changed its source": "原型の由来が変わりました",
    "A through opening changed": "貫通開口が変わりました",
    "A cutout or window contour changed": "切り欠きまたは窓の輪郭が変わりました",
    "A window moved": "窓の位置が変わりました",
    "A window fixture is missing its counterpart": "窓の受けまたはレンズが欠けています",
    "A radial passage is missing": "円形の通路がありません",
    "A radial passage changed topology": "円形の通路の接続状態が変わりました",
    "A radial passage moved": "円形の通路の位置が変わりました",
    "A radial clearance changed": "円形の通路の内径が変わりました",
    "The common projection would clip geometry": "共通の投影枠に形状が収まりません",
    "A reference projection has no area": "基準形状の投影面積がありません",
    "Generation and placed mesh counts disagree": "設計と配置後の集計が一致しません",
    "Return to Object Mode before checking a design": "オブジェクトモードに切り替えてください",
}


def _text(en, ja):
    return ja if bpy.app.translations.locale.startswith("ja") else en


def _label(layout, text, icon='NONE'):
    layout.label(text=text, icon=icon, translate=False)


def _failure(exc):
    if isinstance(exc, FileExistsError):
        return _text("A file already exists there. Choose a new name.",
                     "同じ名前のファイルがあります。別の名前を指定してください。")
    message = str(exc)
    if isinstance(exc, OSError) and not bpy.app.translations.locale.startswith("ja"):
        return "File access failed: " + (exc.strerror or message)
    if bpy.app.translations.locale.startswith("ja"):
        if message in _REASONS:
            return _REASONS[message]
        for prefix, translated in _REASONS.items():
            if message.startswith((prefix + ":", prefix + " ")):
                return translated + message[len(prefix):]
    return _localized_error(exc, ("The operation could not be completed.",
                                  "LODの処理を完了できませんでした。元の組み立てと設定を確認してください。"))


def _selected(context):
    obj = context.active_object
    if obj is None or not obj.select_get(view_layer=context.view_layer) or not obj.get(meldor.parts.ID):
        raise ValueError(_text("Select a part from the original assembly.",
                               "元の組み立ての部品を選択してください。"))
    group = meldor.parts.assembly(obj)
    if group not in context.scene.collection.children_recursive:
        raise ValueError(_text("Select an assembly in the current scene.",
                               "現在のシーンにある組み立てを選択してください。"))
    return group


def _window_key(context):
    return context.window.as_pointer() if context.window else 0


def _current(context):
    if not _has_selected_assembly(context):
        return None
    entry = _PREVIEWS.get(_window_key(context))
    if entry is None:
        return None
    try:
        return entry if _selected(context) == entry["group"] else None
    except _ERRORS:
        return None


@persistent
def _clear_previews(_unused):
    _PREVIEWS.clear()


def _budget(near, placed, detail, custom_percent, max_triangles):
    if not (type(near) is type(placed) is int and 0 < near and 0 < placed):
        raise ValueError(_text("No triangles were measured.", "三角形を計測できませんでした。"))
    profile = meldor.lod.LEVELS[detail][2]
    percent = min(profile, custom_percent or profile)
    cap = near * percent // 100
    if max_triangles:
        cap = min(cap, max_triangles)
    return {"near": near, "placed": placed, "percent": 100 * placed / near,
            "profile": profile, "limit": cap, "passed": placed <= cap}


def _measure(group, detail, custom_percent, max_triangles):
    result = {"group": group, "detail": detail, "errors": [], "ready": False}
    try:
        prepared = meldor.lod.prepare(group, levels=(detail,))
        reference = prepared["levels"][0]
        candidate = prepared["levels"][detail]
        stats = candidate["report"]
        near = reference["report"]["triangles"]
        result["count"] = _budget(near, stats["triangles"], detail, custom_percent, max_triangles)
        result["stats"] = {key: stats[key] for key in ("instances", "meshes", "triangles_unique")}
        if not result["count"]["passed"]:
            result["errors"].append(_text("Placed triangles exceed the budget.",
                                          "配置後の三角形数が予算を超えています。"))
        if detail:
            result["openings"] = candidate["geometry"]["openings"]
            views = meldor.lod_views.compare_views(reference, candidate)
            result["views"] = views
            if any(row["outer_max_distance_px"] > views["limit_px"] for row in views["views"].values()):
                result["errors"].append(_text("The outer contour exceeds the tolerance.",
                                              "外周のずれが許容値を超えています。"))
            if any(row["holes"][0] != row["holes"][1] or row["components"][0] != row["components"][1]
                   for row in views["views"].values()):
                result["errors"].append(_text("The projected holes or connected regions changed.",
                                              "投影した穴または連結領域の数が変わっています。"))
            if not views["passed"] and not result["errors"]:
                result["errors"].append(_text("The view comparison failed.", "六方向の比較に合格しませんでした。"))
        if not result["errors"]:
            result["prepared"] = prepared
            result["ready"] = True
    except _ERRORS as exc:
        result["errors"].append(_failure(exc))
    return result


def _draw_summary(layout, entry, *, expanded=False):
    _label(layout, _text(*_LEVEL_NAMES[entry["detail"]]), 'MOD_DECIM')
    count = entry.get("count")
    if count is not None:
        _label(layout, _text("Placed triangles: {placed:,} / {near:,} ({percent:.2f}%)",
                             "配置後の三角形 {placed:,} / {near:,}（{percent:.2f}%）").format(**count))
        _label(layout, _text("Budget: {limit:,} triangles (level limit {profile}%)",
                             "予算 {limit:,} 三角形（レベル上限 {profile}%）").format(**count),
               'CHECKMARK' if count["passed"] else 'ERROR')
        _label(layout, _text("{instances:,} parts · {meshes:,} prototypes · {triangles_unique:,} unique triangles",
                             "部品 {instances:,}、原型 {meshes:,}、原型の三角形 {triangles_unique:,}").format(**entry["stats"]))
    views = entry.get("views")
    if views:
        _label(layout, _text("Six views at {projected_height_px} px: {maximum_px:.2f} / {limit_px:g} px",
                             "六方向、高さ {projected_height_px} px：最大 {maximum_px:.2f} / 許容 {limit_px:g} px"
                             ).format(**views), 'CHECKMARK' if views["passed"] else 'ERROR')
        if expanded:
            for name, row in views["views"].items():
                label = _text(*_VIEWS[name])
                _label(layout, _text("{view}: {distance:.2f} px · holes {ha} → {hb} · regions {ca} → {cb}",
                                     "{view} {distance:.2f} px、穴 {ha} → {hb}、連結領域 {ca} → {cb}").format(
                                         view=label, distance=row["outer_max_distance_px"],
                                         ha=row["holes"][0], hb=row["holes"][1],
                                         ca=row["components"][0], cb=row["components"][1]),
                       'CHECKMARK' if row["passed"] else 'ERROR')
    elif count and entry["detail"] == 0:
        _label(layout, _text("Near level is the comparison reference.", "近距離版は比較の基準です。"))
    if expanded and entry.get("openings") is not None:
        openings = entry["openings"]
        _label(layout, _text("Preserved openings: {count}", "保持された貫通開口 {count} 件").format(count=openings["windows"]))
        for name, radius in sorted(openings["radius_m"].items()):
            _label(layout, _text("{name}: clearance radius {radius:.4f} m",
                                 "{name} の有効半径 {radius:.4f} m").format(name=name, radius=radius))
    for message in entry["errors"]:
        for i, line in enumerate(wrap(message, width=66 if expanded else 26)):
            _label(layout, line, 'ERROR' if i == 0 else 'NONE')
    if entry.get("export_error"):
        for i, line in enumerate(wrap(entry["export_error"], width=66 if expanded else 26)):
            _label(layout, line, 'ERROR' if i == 0 else 'NONE')
    if entry.get("exported"):
        _label(layout, _text("Saved: ", "保存済み ") + entry["exported"], 'CHECKMARK')

def _destination(value, file_format):
    if not value.strip() or value.startswith("//") and not bpy.data.filepath:
        raise ValueError(_text("Choose a destination file.", "書き出し先のファイルを指定してください。"))
    path = Path(bpy.path.abspath(value))
    suffix = _SUFFIX[file_format]
    if not path.suffix and path.name:
        path = path.with_suffix(suffix)
    if not path.is_absolute() or path.suffix.lower() != suffix:
        raise ValueError(_text("Choose an absolute {ext} destination.",
                               "絶対パスで {ext} の書き出し先を指定してください。").format(ext=suffix))
    if os.path.lexists(path):
        raise FileExistsError(path)
    if not path.parent.is_dir():
        raise ValueError(_text("Choose an existing destination folder.", "存在するフォルダーを指定してください。"))
    return path


class _ObjectMode:
    @classmethod
    def poll(cls, context):
        if context.mode == 'OBJECT' and context.scene and not context.scene.library:
            return True
        cls.poll_message_set(_text("Use Object Mode in a local scene.",
                                   "ローカルのシーンでオブジェクトモードに切り替えてください。"))
        return False

    @classmethod
    def description(cls, _context, _properties):
        return _text(*cls.hint)

    def _cancel(self, exc):
        self.report({'ERROR'}, _failure(exc))
        return {'CANCELLED'}


class OBJECT_OT_meldor_lod_preview(_ObjectMode, bpy.types.Operator):
    bl_idname = "object.meldor_lod_preview"
    caption = ("Measure Station LOD", "宇宙ステーションのLODを計測")
    bl_label = caption[0]
    hint = ("Measure a distance level of the original assembly before export.",
            "元の組み立ての距離別LODを計測し、書き出し前に確認します。")

    level: EnumProperty(
        items=(('NEAR', "Near", "Reference detail"),
               ('MEDIUM', "Medium", "Up to 60% of the near triangles"),
               ('FAR', "Far", "Up to 30% of the near triangles")),
        translation_context=_LOD_CONTEXT, default='MEDIUM', options={'SKIP_SAVE'},
    )
    percent: IntProperty(
        name="Budget relative to Near",
        description="Lower the default budget as a percentage of the near triangle count. Use 0 for the default",
        translation_context=_LOD_CONTEXT, default=0, min=0, max=100, subtype='PERCENTAGE', options={'SKIP_SAVE'},
    )
    triangle_limit: IntProperty(
        name="Triangle Limit", description="Maximum triangle count. Use 0 for no additional cap",
        translation_context=_LOD_CONTEXT, default=0, min=0, options={'SKIP_SAVE'},
    )

    def invoke(self, context, _event):
        try:
            if not meldor.available:
                raise RuntimeError(_text("The assembly calculation engine is unavailable.",
                                         "組み立ての計算機能を利用できません。"))
            self._source = _selected(context)
        except _ERRORS as exc:
            return self._cancel(exc)
        return context.window_manager.invoke_props_dialog(
            self, width=470, title=_text(*self.caption), confirm_text=_text("Measure", "計測"), translate=False,
        )

    def draw(self, _context):
        layout = self.layout
        source = getattr(self, "_source", None)
        if source is not None:
            _label(layout, source.name, 'OUTLINER_COLLECTION')
        _label(layout, _text("Detail level", "詳細度"))
        row = layout.row(align=True)
        for number, kind in enumerate(('NEAR', 'MEDIUM', 'FAR')):
            row.prop_enum(self, "level", kind, text=_text(*_LEVEL_NAMES[number]), translate=False)
        layout.prop(self, "percent", text=_text("Budget relative to Near", "近距離版に対する予算"), translate=False)
        layout.prop(self, "triangle_limit", text=_text("Triangle limit", "三角形数の上限"), translate=False)
        _label(layout, _text("0 uses the level budget. A custom budget can lower that limit.",
                             "0 はレベル既定値。予算は既定の上限より厳しくできます。"))

    def execute(self, context):
        key = _window_key(context)
        _PREVIEWS.pop(key, None)
        try:
            if not meldor.available:
                raise RuntimeError(_text("The assembly calculation engine is unavailable.",
                                         "組み立ての計算機能を利用できません。"))
            source = _selected(context)
            if source != getattr(self, "_source", source):
                raise ValueError(_text("The selected assembly changed. Measure again.",
                                       "選択中の組み立てが変わりました。もう一度計測してください。"))
            detail = {'NEAR': 0, 'MEDIUM': 1, 'FAR': 2}[self.level]
            entry = _measure(source, detail, self.percent, self.triangle_limit)
        except _ERRORS as exc:
            return self._cancel(exc)
        _PREVIEWS[key] = entry
        _show_result(self, context, entry)
        return {'FINISHED'}


class OBJECT_OT_meldor_lod_export(_ObjectMode, bpy.types.Operator, ExportHelper):
    bl_idname = "object.meldor_lod_export"
    caption = ("Export Measured LOD", "計測済みのLODを書き出す")
    bl_label = caption[0]
    hint = ("Save the measured design or a portable project as a new file.",
            "計測した設計またはプロジェクトを新しいファイルへ保存します。")
    filename_ext = ".pma"
    check_extension = False
    filter_glob: StringProperty(default="*.pma;*.pmz", options={'HIDDEN', 'SKIP_SAVE'})

    file_format: EnumProperty(
        items=(('DESIGN', "Design (.pma)", "Editable design"),
               ('PROJECT', "Project (.pmz)", "Design, editable scene and GLB")),
        translation_context=_LOD_CONTEXT, default='DESIGN', options={'SKIP_SAVE'},
    )

    @classmethod
    def poll(cls, context):
        if not super().poll(context):
            return False
        entry = _current(context)
        if entry is not None and entry["ready"]:
            return True
        cls.poll_message_set(_text("Measure this assembly and pass the checks first.",
                                   "この組み立てを先に計測し、検査に合格させてください。"))
        return False

    def check(self, _context):
        if self.filepath:
            path = Path(self.filepath)
            suffix = _SUFFIX[self.file_format]
            if path.name and path.suffix.lower() in ("", ".pma", ".pmz") and path.suffix.lower() != suffix:
                self.filepath = str(path.with_suffix(suffix))
                return True
        return False

    def invoke(self, context, event):
        try:
            entry = _current(context)
            if entry is None or not entry["ready"]:
                raise ValueError(_text("Measure this assembly first.", "この組み立てを先に計測してください。"))
            self._entry = entry
            if not self.filepath:
                filename = f"LOD-{entry['detail']}{_SUFFIX[self.file_format]}"
                self.filepath = (str(Path(bpy.data.filepath).with_name(filename))
                                 if bpy.data.filepath else filename)
        except _ERRORS as exc:
            return self._cancel(exc)
        return ExportHelper.invoke(self, context, event)

    def draw(self, _context):
        row = self.layout.row(align=True)
        row.prop_enum(self, "file_format", 'DESIGN', text=_text("Design (.pma)", "設計 (.pma)"), translate=False)
        row.prop_enum(self, "file_format", 'PROJECT', text=_text("Project (.pmz)", "プロジェクト (.pmz)"), translate=False)
        entry = getattr(self, "_entry", None)
        if entry:
            _draw_summary(self.layout, entry)

    def execute(self, context):
        entry = _current(context)
        if entry is None or not entry["ready"] or entry is not getattr(self, "_entry", entry):
            return self._cancel(ValueError(_text("The selected assembly or its measurement changed. Measure again.",
                                                 "選択中の組み立てまたは計測結果が変わりました。もう一度計測してください。")))
        prepared = entry["prepared"]
        try:
            meldor.lod.check_current(entry["group"], prepared)
        except _ERRORS as exc:
            entry["errors"].append(_failure(exc))
            entry["ready"] = False
            entry.pop("prepared", None)
            return self._cancel(exc)
        try:
            path = _destination(self.filepath, self.file_format)
            variant = prepared["levels"][entry["detail"]]
            if self.file_format == 'DESIGN':
                meldor.lod._save_design(path, variant)
            else:
                meldor.lod._save_project(context, path, variant)
        except _ERRORS as exc:
            entry["export_error"] = _failure(exc)
            return self._cancel(exc)
        entry.pop("export_error", None)
        entry["exported"] = str(path)
        self.report({'INFO'}, _text("LOD saved: ", "LODを保存しました。") + str(path))
        return {'FINISHED'}


def _preview_button(layout):
    layout.operator(OBJECT_OT_meldor_lod_preview.bl_idname,
                    text=_text(*OBJECT_OT_meldor_lod_preview.caption), translate=False, icon='MOD_DECIM')


def _export_button(layout):
    layout.operator_context = 'INVOKE_REGION_WIN'
    layout.operator(OBJECT_OT_meldor_lod_export.bl_idname,
                    text=_text(*OBJECT_OT_meldor_lod_export.caption), translate=False, icon='EXPORT')


def _show_result(operator, context, entry):
    if not bpy.app.background and context.area is not None and context.window is not None:
        def draw(popup, _context):
            _draw_summary(popup.layout, entry, expanded=True)
            if entry["ready"]:
                _export_button(popup.layout)

        context.window_manager.popup_menu(draw, title=_text(*_RESULT))
    elif entry["errors"]:
        operator.report({'WARNING'}, " / ".join(entry["errors"]))
    else:
        operator.report({'INFO'}, _text("LOD measurement passed.", "LODの計測に合格しました。"))


class OBJECT_OT_meldor_lod_result(_ObjectMode, bpy.types.Operator):
    bl_idname = "object.meldor_lod_result"
    bl_label = _SHOW_RESULT[0]
    hint = ("Show the last measurement for this assembly.", "この組み立ての直近の計測結果を表示します。")

    @classmethod
    def poll(cls, context):
        return super().poll(context) and _current(context) is not None

    def execute(self, context):
        entry = _current(context)
        if entry is None:
            return self._cancel(ValueError(_text("Measure this assembly first.", "この組み立てを先に計測してください。")))
        _show_result(self, context, entry)
        return {'FINISHED'}


def _result_button(layout):
    layout.operator(OBJECT_OT_meldor_lod_result.bl_idname, text=_text(*_SHOW_RESULT),
                    translate=False, icon='INFO')


def _draw_menu(menu, context):
    if not _has_selected_assembly(context):
        return
    menu.layout.separator()
    menu.layout.operator_context = 'INVOKE_REGION_WIN'
    _preview_button(menu.layout)
    if _current(context) is not None:
        _result_button(menu.layout)
    _export_button(menu.layout)


class VIEW3D_PT_meldor_lod(bpy.types.Panel):
    bl_label = "Level of Detail"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Item"
    bl_parent_id = "VIEW3D_PT_meldor_assembly"

    @classmethod
    def poll(cls, context):
        return _has_selected_assembly(context)

    def draw(self, context):
        layout = self.layout
        layout.operator_context = 'INVOKE_REGION_WIN'
        entry = _current(context)
        if entry is None:
            _preview_button(layout)
            return
        if entry.get("export_error"):
            _label(layout, _text("Export failed", "書き出しに失敗しました"), 'ERROR')
        elif entry.get("exported"):
            _label(layout, _text("LOD saved", "LODを保存しました"), 'CHECKMARK')
        elif entry["ready"]:
            _label(layout, _text("Measurement passed", "計測に合格しました"), 'CHECKMARK')
        else:
            _label(layout, _text("Measurement did not pass", "計測に合格しませんでした"), 'ERROR')
        _result_button(layout)

    @classmethod
    def register(cls):
        bpy.app.translations.register(__name__, {"ja_JP": {
            ("*", cls.bl_label): "詳細度（LOD）",
            ("Operator", _SHOW_RESULT[0]): _SHOW_RESULT[1],
            **{(_LOD_CONTEXT, en): ja for en, ja in _LOD_TEXT.items()},
            **{("Operator", op.bl_label): op.caption[1]
               for op in (OBJECT_OT_meldor_lod_preview, OBJECT_OT_meldor_lod_export)},
        }})
        bpy.types.VIEW3D_MT_meldor_assembly.append(_draw_menu)
        bpy.app.handlers.load_post.append(_clear_previews)

    @classmethod
    def unregister(cls):
        bpy.app.handlers.load_post.remove(_clear_previews)
        bpy.types.VIEW3D_MT_meldor_assembly.remove(_draw_menu)
        bpy.app.translations.unregister(__name__)
        _PREVIEWS.clear()


classes = (OBJECT_OT_meldor_lod_preview, OBJECT_OT_meldor_lod_export, OBJECT_OT_meldor_lod_result,
           VIEW3D_PT_meldor_lod)
